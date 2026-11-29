"""Archive-backed source-to-replay pilot for the Polish frontend.

The first Poland vertical intentionally stopped one seam short of a real
corpus run: callers had to manufacture :class:`PLSourceClause` values.  This
module closes that seam without making HTML text a new authority.  It loads
the archived metadata/structure/HTML/PDF manifestations, preserves every
source unit as a typed observation or residual, and only then calls the
existing parser, lowering, dry-run and shared replay stages.

The resulting report is evidence, not a replay permit.  In particular, a
missing official PDF or an unresolved target relation remains visible and
prevents the archive pilot from claiming a source-complete compile.
"""

from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
import re
from pathlib import Path
from typing import Protocol

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.poland.amendment_ast import PLSourceClause, PLTargetKind, PLTargetRef
from lawvm.poland.amendment_parser import (
    PLDeclaredScopeParseError,
    poland_amendment_marker_start,
    parse_poland_amendment_clause,
    parse_poland_declared_scope,
)
from lawvm.poland.amendatory import PLLoweringContext
from lawvm.poland.eli_api import (
    PLApiParseError,
    discover_official_pdf_links,
    is_official_publication_pdf_link,
    official_journal_landing_locator,
)
from lawvm.poland.pipeline import PLCompilationResult, compile_poland_program
from lawvm.poland.sources import (
    PolandActMetadata,
    PolandMetadataParseError,
    parse_poland_act_metadata_bytes,
)
from lawvm.poland.structural_source import (
    PLStructureDocument,
    PLStructureParseError,
    PLStructureNode,
    PLStructuralIRResult,
    build_poland_structural_ir,
    parse_poland_structure_bytes,
)
from lawvm.substrate.canonical_json import JsonValue

POLAND_ARCHIVE_PILOT_SCHEMA = "lawvm.poland.archive_pilot.v1"
# A marked leaf that is not the already-routed lexicon and not an exact
# dotychczasowy renumber.  It stays on the extraction account and is not parsed.
POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED = (
    "POLAND.EXTRACTION.AMENDMENT_LEAF_UNADMITTED"
)
_DETAIL_BASE = "https://api.sejm.gov.pl/eli/acts/"
# Leaves this lexicon already routes stay on that route.  The exported family
# prefilter names the wider set; only the checked renumber below is added.
_AMENDMENT_MARKER_RE = compile_classifier_regex(
    r"(?:otrzymuje\s+brzmienie|dodaje\s+si[eę]|uchyla\s+si[eę]|"
    r"skre[sś]la\s+si[eę]|zast[eę]puje\s+si[eę])",
    classifier_id="pl.archive_pilot.amendment_marker",
)
_RENUMBER_ENUM_RE = compile_classifier_regex(
    r"^(?:[0-9]{1,3}|[a-z])\) ",
    re.IGNORECASE,
    classifier_id="pl.archive_pilot.renumber_enumerator",
)
_RENUMBER_VERB_RE = compile_classifier_regex(
    r" oznacza się jako ",
    re.IGNORECASE,
    classifier_id="pl.archive_pilot.renumber_verb",
)
_RENUMBER_UNIT_RE = compile_classifier_regex(
    r"(ust|pkt|§)\.? ([0-9.]{1,12})",
    re.IGNORECASE,
    classifier_id="pl.archive_pilot.renumber_unit",
)
_TITLE_COMPARE_RE = re.compile(r"[^0-9a-ząćęłńóśźż]+", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(?:19|20)[0-9]{2}\b")
_NAMED_ACT_DATE_RE = compile_classifier_regex(
    r"\bz\s+dnia\s+(?P<day>[0-3]?[0-9])\s+"
    r"(?P<month>stycznia|lutego|marca|kwietnia|maja|czerwca|lipca|"
    r"sierpnia|września|października|listopada|grudnia)\s+"
    r"(?P<year>(?:19|20)[0-9]{2})\s+r\b",
    re.IGNORECASE,
    classifier_id="pl.archive_pilot.named_act_date",
)
_PUBLICATION_MARKER_RE = compile_classifier_regex(
    r"\bdz\s{0,3}u\b",
    re.IGNORECASE,
    classifier_id="pl.archive_pilot.publication_marker",
)
_PUBLICATION_ISSUE_RE = compile_classifier_regex(
    r"\bnr\s{0,3}(?P<volume>[0-9]{1,4})\b",
    re.IGNORECASE,
    classifier_id="pl.archive_pilot.publication_issue",
)
_PUBLICATION_RP_RE = compile_classifier_regex(
    r"\bdz\s{0,3}u\s+r\s+p\b",
    re.IGNORECASE,
    classifier_id="pl.archive_pilot.publication_rp_series",
)
_PUBLICATION_HISTORY_RE = compile_classifier_regex(
    r"\bi\s+z\s+(?:19|20)[0-9]{2}\s+r\b",
    re.IGNORECASE,
    classifier_id="pl.archive_pilot.publication_history",
)
_PUBLICATION_POSITION_RE = compile_classifier_regex(
    r"\bpoz\.?\s{0,8}(?P<position>[0-9]{1,6})\b",
    classifier_id="pl.archive_pilot.publication_position",
)
_OPERATIVE_TARGET_INTRO_RE = compile_classifier_regex(
    r"\b(?:przepis\s+art\.?\s{0,3}[0-9]{1,3}|"
    r"(?:w|do)\s+(?:art\.?\s{0,3}[0-9]{1,3}|"
    r"ust\.?\s{0,3}[0-9]{1,3}|ustawie|ustawy|ustępie|"
    r"kodeksie|kodeksu|dekrecie|dekretu|rozporządzeniu|"
    r"rozporządzenia|instrumencie))\b",
    re.IGNORECASE,
    classifier_id="pl.archive_pilot.operative_target_intro",
)
_INTRODUCES_CHANGES_RE = compile_classifier_regex(
    r"wprowadza\s+si[eę]", re.IGNORECASE,
    classifier_id="pl.archive_pilot.introduces_changes",
)


class PLArchivePilotDisposition(StrEnum):
    COMPILED = "compiled"
    PARTIAL = "partial"
    BLOCKED = "blocked"


class PLExtractionUnitDisposition(StrEnum):
    CLAUSE = "amendment_clause"
    BENIGN = "benign_non_amendment"
    CONTEXT = "structural_context"
    RESIDUAL = "typed_residual"


class PLArchivePilotArchive(Protocol):
    def get(self, locator: str) -> bytes | None: ...


@dataclass(frozen=True, slots=True)
class _PLTargetCitationMatch:
    """One typed source witness linking a clause to a related act."""

    target_work_id: str
    start: int
    rule_id: str
    source_text: str

    def __post_init__(self) -> None:
        if not self.target_work_id or self.start < 0 or not self.rule_id:
            raise ValueError("Polish target-citation match identity is required")
        object.__setattr__(self, "source_text", self.source_text[:400])


@dataclass(frozen=True, slots=True)
class _OfficialPdfEvidence:
    locator: str
    sha256: str
    present: bool
    correspondence_status: str
    residuals: tuple[PLArchivePilotResidual, ...]


@dataclass(frozen=True, slots=True)
class PLArchivePilotResidual:
    """One source or admission gap retained by the archive pilot."""

    source_work_id: str
    target_work_id: str
    locator: str
    rule_id: str
    reason: str
    blocking: bool = True
    snippet: str = ""

    def __post_init__(self) -> None:
        for name, value in (
            ("source_work_id", self.source_work_id),
            ("locator", self.locator),
            ("rule_id", self.rule_id),
            ("reason", self.reason),
        ):
            if not value:
                raise ValueError(f"PLArchivePilotResidual.{name} is required")
        object.__setattr__(self, "reason", self.reason[:400])
        object.__setattr__(self, "snippet", self.snippet[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.archive_pilot_residual.v1",
            "source_work_id": self.source_work_id,
            "target_work_id": self.target_work_id,
            "locator": self.locator,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "blocking": self.blocking,
            "snippet": self.snippet,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLAmendmentExtractionUnit:
    """Accounting row for one leaf source unit considered by extraction."""

    source_id: str
    element_id: str
    source_type: str
    article_label: str
    text: str
    disposition: PLExtractionUnitDisposition
    rule_id: str
    reason: str = ""
    scope: PLTargetRef | None = None
    source_heading: PLTargetRef | None = None

    def __post_init__(self) -> None:
        for name, value in (
            ("source_id", self.source_id),
            ("element_id", self.element_id),
            ("source_type", self.source_type),
            ("rule_id", self.rule_id),
        ):
            if not value:
                raise ValueError(f"PLAmendmentExtractionUnit.{name} is required")
        if self.source_heading is not None and not isinstance(
            self.source_heading, PLTargetRef
        ):
            raise TypeError(
                "PLAmendmentExtractionUnit.source_heading must be PLTargetRef or None"
            )
        object.__setattr__(self, "reason", self.reason[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.amendment_extraction_unit.v1",
            "source_id": self.source_id,
            "element_id": self.element_id,
            "source_type": self.source_type,
            "article_label": self.article_label,
            "text": self.text,
            "disposition": self.disposition.value,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "scope": self.scope.to_jsonable() if self.scope is not None else None,
            "source_heading": (
                self.source_heading.to_jsonable()
                if self.source_heading is not None
                else None
            ),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLAmendmentExtractionReport:
    """Typed source extraction account before parser/lowering authority."""

    source_work_id: str
    target_work_id: str
    structure_locator: str
    html_locator: str
    pdf_locator: str
    source_digest: str
    source_title: str
    source_publication_date: str
    source_entry_into_force: str
    relation_target_ids: tuple[str, ...]
    relation_target_confirmed: bool
    article_target_map: tuple[tuple[str, str], ...]
    target_scope_resolved: bool
    units: tuple[PLAmendmentExtractionUnit, ...]
    clauses: tuple[PLSourceClause, ...]
    residuals: tuple[PLArchivePilotResidual, ...]
    html_present: bool
    official_pdf_present: bool
    official_pdf_locator: str = ""
    official_pdf_sha256: str = ""
    pdf_correspondence_status: str = ""
    target_element_ids: tuple[str, ...] = ()
    schema: str = POLAND_ARCHIVE_PILOT_SCHEMA

    def __post_init__(self) -> None:
        if not self.source_work_id or not self.target_work_id:
            raise ValueError("archive extraction identities are required")
        if not self.structure_locator or not self.source_digest:
            raise ValueError("archive extraction source identity is required")
        object.__setattr__(self, "relation_target_ids", tuple(self.relation_target_ids))
        object.__setattr__(self, "article_target_map", tuple(self.article_target_map))
        object.__setattr__(self, "target_element_ids", tuple(self.target_element_ids))
        object.__setattr__(self, "units", tuple(self.units))
        object.__setattr__(self, "clauses", tuple(self.clauses))
        object.__setattr__(self, "residuals", tuple(self.residuals))

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "source_work_id": self.source_work_id,
            "target_work_id": self.target_work_id,
            "structure_locator": self.structure_locator,
            "html_locator": self.html_locator,
            "pdf_locator": self.pdf_locator,
            "source_digest": self.source_digest,
            "source_title": self.source_title,
            "source_publication_date": self.source_publication_date,
            "source_entry_into_force": self.source_entry_into_force,
            "relation_target_ids": list(self.relation_target_ids),
            "relation_target_confirmed": self.relation_target_confirmed,
            "article_target_map": [
                {"article_label": label, "target_work_id": target}
                for label, target in self.article_target_map
            ],
            "target_element_ids": list(self.target_element_ids),
            "target_scope_resolved": self.target_scope_resolved,
            "units": [unit.to_jsonable() for unit in self.units],
            "clauses": [clause.to_jsonable() for clause in self.clauses],
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "html_present": self.html_present,
            "official_pdf_present": self.official_pdf_present,
            "official_pdf_locator": self.official_pdf_locator,
            "official_pdf_sha256": self.official_pdf_sha256,
            "pdf_correspondence_status": self.pdf_correspondence_status,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLArchiveReplayPilotReport:
    """Complete archive-backed pilot account, including optional compilation."""

    source_work_id: str
    target_work_id: str
    extraction: PLAmendmentExtractionReport | None
    target_structure_digest: str
    target_findings: tuple[str, ...]
    compilation: PLCompilationResult | None
    residuals: tuple[PLArchivePilotResidual, ...]
    disposition: PLArchivePilotDisposition
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not self.source_work_id or not self.target_work_id:
            raise ValueError("archive pilot identities are required")
        if self.replay_authorized:
            raise ValueError("archive pilot cannot authorize replay")
        object.__setattr__(self, "target_findings", tuple(self.target_findings))
        object.__setattr__(self, "residuals", tuple(self.residuals))

    @property
    def operation_count(self) -> int:
        return 0 if self.compilation is None else len(self.compilation.lowered.operations)

    @property
    def replay_applied_count(self) -> int:
        if self.compilation is None:
            return 0
        return sum(1 for step in self.compilation.replay.steps if step.result.applied)

    def to_jsonable(self) -> dict[str, JsonValue]:
        compilation_json: JsonValue | None = None
        if self.compilation is not None:
            compilation_json = {
                "program": self.compilation.program.to_jsonable(),
                "lowered": {
                    "operation_count": len(self.compilation.lowered.operations),
                    "residual_count": len(self.compilation.lowered.residuals),
                    "operations": [
                        {
                            "op_id": operation.op_id,
                            "action": operation.action.value,
                            "target": str(operation.target),
                        }
                        for operation in self.compilation.lowered.operations
                    ],
                },
                "binding": {
                    "operation_count": len(self.compilation.binding.operations),
                    "finding_count": len(self.compilation.binding.findings),
                    "residuals": [
                        finding.to_jsonable()
                        for finding in self.compilation.binding.residuals
                    ],
                    "replay_authorized": False,
                },
                "dry_run": self.compilation.dry_run.to_jsonable(),
                "replay": {
                    "step_count": len(self.compilation.replay.steps),
                    "applied_count": self.replay_applied_count,
                    "finding_count": len(self.compilation.replay.findings),
                    "residuals": [
                        {
                            "rule_id": finding.rule_id,
                            "op_id": finding.op_id,
                            "reason": finding.reason,
                            "target": finding.target,
                            "blocking": finding.blocking,
                        }
                        for finding in self.compilation.replay.residuals
                    ],
                    "replay_authorized": False,
                },
                "temporal_events": [
                    {
                        "event_id": event.event_id,
                        "kind": event.kind,
                        "effective": event.effective,
                        "replay_authorized": False,
                    }
                    for event in self.compilation.temporal_events
                ],
                "replay_authorized": False,
            }
        return {
            "schema": POLAND_ARCHIVE_PILOT_SCHEMA,
            "source_work_id": self.source_work_id,
            "target_work_id": self.target_work_id,
            "extraction": self.extraction.to_jsonable() if self.extraction is not None else None,
            "target_structure_digest": self.target_structure_digest,
            "target_findings": list(self.target_findings),
            "compilation": compilation_json,
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "disposition": self.disposition.value,
            "operation_count": self.operation_count,
            "replay_applied_count": self.replay_applied_count,
            "replay_authorized": False,
        }


def _detail_locator(publication_id: str) -> str:
    return f"{_DETAIL_BASE}{publication_id}"


def _normalise_text(value: str) -> str:
    return " ".join(value.split())


def _normalise_title_for_match(value: str) -> str:
    return " ".join(_TITLE_COMPARE_RE.sub(" ", value.casefold()).split())


def _title_citation_signature(value: str) -> str:
    """Use the stable date/title tail, not the inflected ``ustawa`` noun."""

    normalised = _normalise_title_for_match(value)
    marker = normalised.find("z dnia ")
    return normalised[marker:] if marker >= 0 else normalised


def _publication_citation_matches(
    text: str,
    *,
    target_work_id: str,
) -> tuple[_PLTargetCitationMatch, ...]:
    """Recognize an exact ``Dz. U. ... poz. N`` witness for one target.

    Historical Polish acts often cite a related act by journal position rather
    than repeating its title. The year is bound to the nearest preceding
    position in the same ``Dz. U.`` occurrence; a year elsewhere in the
    sentence cannot be paired with this position.
    """

    parts = target_work_id.split("/")
    if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
        return ()
    target_year = int(parts[1])
    target_position = int(parts[2])
    normalised = _normalise_title_for_match(text)
    publication_starts = tuple(
        match.start() for match in _PUBLICATION_MARKER_RE.finditer(normalised)
    )
    matches: list[_PLTargetCitationMatch] = []
    for position_match in _PUBLICATION_POSITION_RE.finditer(normalised):
        raw_position = position_match.group("position")
        if raw_position is None or int(raw_position) != target_position:
            continue
        publication_start = next(
            (start for start in reversed(publication_starts) if start < position_match.start()),
            None,
        )
        if publication_start is None:
            continue
        left = normalised[publication_start : position_match.start()]
        years = tuple(_YEAR_RE.finditer(left))
        if not years:
            continue
        year_match = years[-1]
        if position_match.start() - (publication_start + year_match.end()) > 80:
            continue
        if int(year_match.group()) != target_year:
            continue
        matches.append(
            _PLTargetCitationMatch(
                target_work_id=target_work_id,
                start=position_match.start(),
                rule_id="POLAND.EXTRACTION.PUBLICATION_CITATION_TARGET",
                source_text=normalised[publication_start : position_match.end()],
            )
        )
    return tuple(matches)


def _target_citation_matches(
    text: str,
    *,
    target_work_id: str,
    target_metadata: PolandActMetadata,
) -> tuple[_PLTargetCitationMatch, ...]:
    """Return title and publication witnesses for one related act."""

    normalised = _normalise_title_for_match(text)
    matches: list[_PLTargetCitationMatch] = []
    title_signature = _title_citation_signature(target_metadata.title)
    if title_signature:
        start = normalised.find(title_signature)
        if start >= 0:
            matches.append(
                _PLTargetCitationMatch(
                    target_work_id=target_work_id,
                    start=start,
                    rule_id="POLAND.EXTRACTION.TITLE_CITATION_TARGET",
                    source_text=normalised[start : start + len(title_signature)],
                )
            )
    matches.extend(
        _publication_citation_matches(
            text,
            target_work_id=target_work_id,
        )
    )
    # The named act identifies the operand. Its later publication history may
    # contain citations to amendment acts that are also metadata relations;
    # those citations do not replace the named operand.
    title_matches = tuple(
        match for match in matches
        if match.rule_id == "POLAND.EXTRACTION.TITLE_CITATION_TARGET"
    )
    if title_matches:
        return (min(title_matches, key=lambda item: item.start),)
    publication_matches = tuple(
        match for match in matches
        if match.rule_id == "POLAND.EXTRACTION.PUBLICATION_CITATION_TARGET"
    )
    return () if not publication_matches else (min(publication_matches, key=lambda item: item.start),)


def _article_target_citation_matches(
    text: str,
    *,
    target_metadata_by_id: dict[str, PolandActMetadata],
) -> tuple[_PLTargetCitationMatch, ...]:
    matches: list[_PLTargetCitationMatch] = []
    for target_work_id, target_metadata in target_metadata_by_id.items():
        matches.extend(
            _target_citation_matches(
                text,
                target_work_id=target_work_id,
                target_metadata=target_metadata,
            )
        )
    return tuple(sorted(matches, key=lambda item: (item.start, item.target_work_id)))


def _named_act_publication_targets(
    text: str,
    *,
    targets: dict[str, PolandActMetadata],
    operative_intros: tuple[re.Match[str], ...],
) -> tuple[set[str], bool]:
    """Bind the first original journal reference to its named act date.

    Some Polish clauses name an act by its enactment date, then cite its
    original journal issue and position without repeating the year. Later
    ``i z YYYY r. Nr N, poz. M`` entries in the same parenthesis describe
    amendment history; they do not become governing targets.
    """

    normalised = _normalise_title_for_match(text)
    dates = tuple(
        date
        for date in _NAMED_ACT_DATE_RE.finditer(normalised)
        if any(intro.start() <= date.start() for intro in operative_intros)
    )
    if not dates or not operative_intros:
        return set(), False
    if len(dates) != 1:
        return set(), False
    publication_starts = tuple(
        match.start() for match in _PUBLICATION_MARKER_RE.finditer(normalised)
    )
    for date_match in dates:
        publication_start = next(
            (start for start in publication_starts if start > date_match.end()),
            None,
        )
        if publication_start is None:
            continue
        next_publication_start = next(
            (start for start in publication_starts if start > publication_start),
            len(normalised),
        )
        history_match = _PUBLICATION_HISTORY_RE.search(
            normalised,
            publication_start,
            next_publication_start,
        )
        citation_end = (
            history_match.start()
            if history_match is not None
            else next_publication_start
        )
        issue_match = _PUBLICATION_ISSUE_RE.search(
            normalised,
            publication_start,
            citation_end,
        )
        if issue_match is None:
            return set(), True
        position_match = _PUBLICATION_POSITION_RE.search(
            normalised,
            issue_match.end(),
            citation_end,
        )
        if position_match is None:
            return set(), True
        if position_match.start() - issue_match.end() > 80:
            continue

        named_date = (
            int(date_match.group("day")),
            date_match.group("month").casefold(),
            int(date_match.group("year")),
        )
        named_issue = int(issue_match.group("volume"))
        named_position = int(position_match.group("position"))
        publication_prefix = normalised[publication_start : issue_match.start()]
        publication_years = tuple(_YEAR_RE.finditer(publication_prefix))
        citation_year = (
            int(publication_years[-1].group())
            if publication_years
            else named_date[2]
        )
        publication_series = (
            "DURP"
            if _PUBLICATION_RP_RE.search(publication_prefix) is not None
            else "DU"
        )
        matching_targets: set[str] = set()
        for target_work_id, metadata in targets.items():
            parts = target_work_id.split("/")
            if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
                continue
            if (
                parts[0] != publication_series
                or int(parts[1]) != citation_year
                or metadata.volume != named_issue
                or int(parts[2]) != named_position
            ):
                continue
            title_date = _NAMED_ACT_DATE_RE.search(
                _normalise_title_for_match(metadata.title)
            )
            if title_date is None:
                continue
            target_date = (
                int(title_date.group("day")),
                title_date.group("month").casefold(),
                int(title_date.group("year")),
            )
            if target_date == named_date:
                matching_targets.add(target_work_id)
        return matching_targets, True
    return set(), False


def _governing_citations(text: str, targets: dict[str, PolandActMetadata]) -> set[str]:
    """Bind an act title or publication citation inside the operative target operand."""
    prefix = text[:poland_amendment_marker_start(text)]
    intro = _INTRODUCES_CHANGES_RE.search(prefix)
    if intro is not None:
        prefix = prefix[:intro.start()]
    for opening_quote in ("„", '"', "«"):
        prefix = prefix.partition(opening_quote)[0]
    normalised_prefix = _normalise_title_for_match(prefix)
    target_intros = tuple(_OPERATIVE_TARGET_INTRO_RE.finditer(normalised_prefix))
    if not target_intros:
        return set()
    matches = tuple(
        row
        for row in _article_target_citation_matches(prefix, target_metadata_by_id=targets)
        if any(intro.start() <= row.start for intro in target_intros)
    )
    title_targets = {
        row.target_work_id
        for row in matches
        if row.rule_id == "POLAND.EXTRACTION.TITLE_CITATION_TARGET"
    }
    if title_targets:
        return title_targets
    named_targets, named_publication_found = _named_act_publication_targets(
        prefix,
        targets=targets,
        operative_intros=target_intros,
    )
    if named_publication_found:
        return named_targets
    return {
        row.target_work_id
        for row in matches
        if row.rule_id == "POLAND.EXTRACTION.PUBLICATION_CITATION_TARGET"
    }


def _relation_targets(metadata: PolandActMetadata) -> tuple[str, ...]:
    return tuple(
        sorted(
            {
                reference.target_id
                for reference in metadata.references
                if reference.category == "Akty zmienione"
            }
        )
    )


def _official_pdf_evidence(
    archive: PLArchivePilotArchive,
    *,
    metadata: PolandActMetadata,
    source_work_id: str,
    target_work_id: str,
    api_pdf_locator: str,
) -> _OfficialPdfEvidence:
    """Account for the official-journal PDF lane without selecting silently."""

    residuals: list[PLArchivePilotResidual] = []
    api_pdf = archive.get(api_pdf_locator)
    api_digest = sha256(api_pdf).hexdigest() if api_pdf is not None else ""
    try:
        landing_locator = official_journal_landing_locator(metadata.publication_ref)
    except ValueError as exc:
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=source_work_id,
                rule_id="POLAND.EXTRACTION.OFFICIAL_LANDING_UNSUPPORTED",
                reason=str(exc),
                blocking=True,
                snippet=source_work_id,
            )
        )
        return _OfficialPdfEvidence("", "", False, "official_landing_unsupported", tuple(residuals))

    landing_payload = archive.get(landing_locator)
    if landing_payload is None:
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=landing_locator,
                rule_id="POLAND.EXTRACTION.OFFICIAL_LANDING_MISSING",
                reason="official journal landing page is absent from the archive",
                blocking=True,
                snippet=source_work_id,
            )
        )
        return _OfficialPdfEvidence("", "", False, "official_landing_missing", tuple(residuals))

    try:
        discovered = discover_official_pdf_links(landing_payload, page_locator=landing_locator)
    except PLApiParseError as exc:
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=landing_locator,
                rule_id=exc.rule_id,
                reason=exc.reason,
                blocking=True,
                snippet=exc.snippet,
            )
        )
        return _OfficialPdfEvidence("", "", False, "official_landing_parse_residual", tuple(residuals))

    official_links = tuple(
        link
        for link in discovered
        if is_official_publication_pdf_link(metadata.publication_ref, link)
    )
    if not official_links:
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=landing_locator,
                rule_id="POLAND.EXTRACTION.OFFICIAL_PDF_LINK_MISSING",
                reason="official journal landing exposes no PDF for the exact publication",
                blocking=True,
                snippet=landing_locator,
            )
        )
        return _OfficialPdfEvidence("", "", False, "official_pdf_link_missing", tuple(residuals))

    present = tuple((link, archive.get(link)) for link in official_links)
    available = tuple((link, payload) for link, payload in present if payload is not None)
    missing = tuple(link for link, payload in present if payload is None)
    if missing:
        residuals.extend(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=link,
                rule_id="POLAND.EXTRACTION.OFFICIAL_PDF_MISSING",
                reason="landing-listed official PDF is absent from the archive",
                blocking=True,
                snippet=link,
            )
            for link in missing
        )
    if missing:
        if len(available) > 1:
            residuals.append(
                PLArchivePilotResidual(
                    source_work_id=source_work_id,
                    target_work_id=target_work_id,
                    locator=landing_locator,
                    rule_id="POLAND.EXTRACTION.OFFICIAL_PDF_AMBIGUOUS",
                    reason=(
                        "multiple landing-listed official PDFs are archived while "
                        "another listed PDF is absent; no one is selected"
                    ),
                    blocking=True,
                    snippet=", ".join(link for link, _ in available),
                )
            )
        return _OfficialPdfEvidence("", "", False, "official_pdf_selection_residual", tuple(residuals))

    if len(available) > 1:
        # Some official-journal pages expose the publication body and a cover
        # or auxiliary scan as separate PDFs.  Select only when the ELI API
        # PDF proves exactly one byte-identical official link; every other
        # listed link remains visible as a typed nonblocking observation.  If
        # zero or multiple links match, ambiguity remains blocking.
        matching_api = tuple(
            (link, payload)
            for link, payload in available
            if api_digest and sha256(payload).hexdigest() == api_digest
        )
        if len(matching_api) == 1:
            selected_link = matching_api[0][0]
            for auxiliary_link, _ in available:
                if auxiliary_link == selected_link:
                    continue
                residuals.append(
                    PLArchivePilotResidual(
                        source_work_id=source_work_id,
                        target_work_id=target_work_id,
                        locator=auxiliary_link,
                        rule_id="POLAND.EXTRACTION.OFFICIAL_PDF_AUXILIARY",
                        reason=(
                            "landing-listed official PDF is retained as an auxiliary "
                            "scan because a different listed PDF is the unique ELI-byte match"
                        ),
                        blocking=False,
                        snippet=auxiliary_link,
                    )
                )
            available = matching_api
        else:
            residuals.append(
                PLArchivePilotResidual(
                    source_work_id=source_work_id,
                    target_work_id=target_work_id,
                    locator=landing_locator,
                    rule_id="POLAND.EXTRACTION.OFFICIAL_PDF_AMBIGUOUS",
                    reason=(
                        "multiple landing-listed official PDFs are archived and "
                        "the ELI PDF does not identify exactly one byte match"
                    ),
                    blocking=True,
                    snippet=", ".join(link for link, _ in available),
                )
            )
            return _OfficialPdfEvidence("", "", False, "official_pdf_selection_residual", tuple(residuals))

    official_locator, official_payload = available[0]
    if official_payload is None:
        raise AssertionError("available official PDF row lost its payload")
    official_digest = sha256(official_payload).hexdigest()
    if not api_digest:
        status = "official_pdf_present_api_pdf_missing"
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=api_pdf_locator,
                rule_id="POLAND.EXTRACTION.API_PDF_MISSING",
                reason="official PDF is present but the corroborating ELI PDF lane is absent",
                blocking=True,
                snippet=source_work_id,
            )
        )
    elif api_digest == official_digest:
        status = "api_pdf_matches_official_pdf_bytes"
    else:
        status = "api_pdf_differs_from_official_pdf_bytes"
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=official_locator,
                rule_id="POLAND.EXTRACTION.API_OFFICIAL_PDF_DISAGREEMENT",
                reason="ELI API PDF and official-journal PDF bytes differ; HTML admission is blocked",
                blocking=True,
                snippet=f"api={api_digest}; official={official_digest}",
            )
        )
    return _OfficialPdfEvidence(
        official_locator,
        official_digest,
        not any(row.blocking for row in residuals),
        status,
        tuple(residuals),
    )


def _leaf_related_targets(
    document: PLStructureDocument, targets: dict[str, PolandActMetadata],
) -> dict[str, set[str]]:
    """Bind each leaf to its governing citation or its structural parent's chapeau."""
    by_leaf: dict[str, set[str]] = {}

    def visit(node: PLStructureNode, inherited: set[str]) -> None:
        if not node.children:
            by_leaf[node.element_id] = _governing_citations(node.html_text, targets) or inherited
            return
        local = inherited
        first_child = node.children[0].html_text
        if first_child:
            prefix, found, _ = node.html_text.partition(first_child)
            if found:
                local = _governing_citations(prefix, targets) or inherited
        for child in node.children:
            visit(child, local)

    for node in document.nodes:
        visit(node, set())
    return by_leaf


def _exact_existing_unit_renumber(
    text: str, *, source_work_id: str, scope: PLTargetRef | None, source_heading: PLTargetRef | None
) -> bool:
    """Admit a single unit renumber under a separately declared target parent.

    The destination label must be the source token, not a trailing period the
    parser would otherwise keep.  Any other ``oznacza się`` leaf stays residual.
    """

    if scope is None or (
        source_heading is not None and scope.parent is None
        and (scope.kind, scope.label) == (source_heading.kind, source_heading.label)
    ):
        return False
    body = _RENUMBER_ENUM_RE.sub("", text, count=1)
    if body[-1:] in {";", ",", "."}:
        body = body[:-1]
    if body[:len("dotychczasowy ")].casefold() != "dotychczasowy ":
        return False
    # Match the complete verb between the source and destination. A title is
    # optional, but the same quoted wording must remain on the renumbered unit.
    halves = _RENUMBER_VERB_RE.split(body[len("dotychczasowy "):], maxsplit=1)
    if len(halves) != 2:
        return False
    left, left_quote, left_title = halves[0].partition(" „")
    right, right_quote, right_title = halves[1].partition(" „")
    if (left_quote, left_title) != (right_quote, right_title):
        return False
    if left_quote and (
        not 2 <= len(left_title) <= 81
        or not left_title.endswith("”")
        or "”" in left_title[:-1]
        or "„" in left_title
    ):
        return False
    source = _RENUMBER_UNIT_RE.fullmatch(left)
    destination = _RENUMBER_UNIT_RE.fullmatch(right)
    if source is None or destination is None or source[1].casefold() != destination[1].casefold():
        return False
    # A dotted annex designation needs the annex/part address and can be one
    # side of a joint permutation. A parent article alone cannot qualify it.
    if any("." in label or len(label) > 4 for label in (source[2], destination[2])):
        return False
    parsed = parse_poland_amendment_clause(
        text,
        source_work_id=source_work_id,
        target_work_id=source_work_id,
        scope=scope,
        source_heading=source_heading,
    )
    instruction = parsed.instruction
    if (
        instruction is None
        or instruction.rule_id != "POLAND.AST.RENUMBER_EXISTING_UNIT"
        or instruction.target is None
        or instruction.destination is None
    ):
        return False
    return (
        instruction.target.label == source[2]
        and instruction.destination.label == destination[2]
    )


def extract_poland_amendment_clauses(
    document: PLStructureDocument,
    *,
    source_work_id: str,
    target_work_id: str,
) -> tuple[PLAmendmentExtractionUnit, ...]:
    """Account for leaf source units and return no late raw-text authority.

    This low-level function is deliberately independent of ELI relations.  It
    only identifies candidate source units using a bounded surface prefilter;
    the canonical parser still accepts or rejects each clause.
    """

    if not source_work_id.strip() or not target_work_id.strip():
        raise ValueError("source and target work ids are required")
    units: list[PLAmendmentExtractionUnit] = []

    def visit(
        node: PLStructureNode,
        article_label: str,
        inherited_scope: PLTargetRef | None = None,
        inherited_source_heading: PLTargetRef | None = None,
    ) -> None:
        current_article = node.label if node.source_type == "arti" and node.label else article_label
        source_heading = inherited_source_heading
        if node.label and node.source_type == "arti":
            source_heading = PLTargetRef(
                kind=PLTargetKind.ARTICLE,
                label=node.label,
                source_text=f"Art. {node.label}",
            )
        elif node.label and node.source_type == "para":
            source_heading = PLTargetRef(
                kind=PLTargetKind.SECTION,
                label=node.label,
                source_text=f"§ {node.label}",
            )
        text = _normalise_text(node.html_text)
        current_scope = inherited_scope
        scope_residual: PLDeclaredScopeParseError | None = None
        if node.children and node.source_type not in {"arti", "part"} and text:
            try:
                current_scope = parse_poland_declared_scope(text) or inherited_scope
            except PLDeclaredScopeParseError as exc:
                # A structural context node can contain several nested
                # clauses.  Its surface text is not authority for choosing a
                # single scope; retain the exact ambiguity and let children
                # proceed with only their independently proved/inherited scope.
                current_scope = inherited_scope
                scope_residual = exc
        if node.children:
            units.append(
                PLAmendmentExtractionUnit(
                    source_id=node.source_id,
                    element_id=node.element_id,
                    source_type=node.source_type,
                    article_label=current_article,
                    text=text,
                    disposition=(
                        PLExtractionUnitDisposition.RESIDUAL
                        if scope_residual is not None
                        else PLExtractionUnitDisposition.CONTEXT
                    ),
                    rule_id=(
                        scope_residual.rule_id
                        if scope_residual is not None
                        else "POLAND.EXTRACTION.STRUCTURAL_CONTEXT"
                    ),
                    reason=(
                        f"{scope_residual.reason}; source={scope_residual.source_text!r}"
                        if scope_residual is not None
                        else "internal structural node is retained as context; leaf units own clauses"
                    ),
                    scope=current_scope,
                    source_heading=source_heading,
                )
            )
            for child in node.children:
                visit(child, current_article, current_scope, source_heading)
            return
        if not text:
            units.append(
                PLAmendmentExtractionUnit(
                    source_id=node.source_id,
                    element_id=node.element_id,
                    source_type=node.source_type,
                    article_label=current_article,
                    text="",
                    disposition=PLExtractionUnitDisposition.RESIDUAL,
                    rule_id="POLAND.EXTRACTION.LEAF_TEXT_MISSING",
                    reason="leaf structure unit has no corroborating HTML text",
                    scope=current_scope,
                    source_heading=source_heading,
                )
            )
            return
        if _AMENDMENT_MARKER_RE.search(text) is not None or _exact_existing_unit_renumber(
            text, source_work_id=source_work_id, scope=current_scope, source_heading=source_heading
        ):
            units.append(
                PLAmendmentExtractionUnit(
                    source_id=node.source_id,
                    element_id=node.element_id,
                    source_type=node.source_type,
                    article_label=current_article,
                    text=text,
                    disposition=PLExtractionUnitDisposition.CLAUSE,
                    rule_id="POLAND.EXTRACTION.AMENDMENT_LEAF",
                    reason="bounded family prefilter routed the unit to the typed parser",
                    scope=current_scope,
                    source_heading=source_heading,
                )
            )
            return
        if poland_amendment_marker_start(text) is not None:
            units.append(
                PLAmendmentExtractionUnit(
                    source_id=node.source_id,
                    element_id=node.element_id,
                    source_type=node.source_type,
                    article_label=current_article,
                    text=text,
                    disposition=PLExtractionUnitDisposition.RESIDUAL,
                    rule_id=POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED,
                    reason=(
                        "marked amendment leaf is withheld from the parser; "
                        "only the already-routed lexicon and an exact renumber are admitted"
                    ),
                    scope=current_scope,
                    source_heading=source_heading,
                )
            )
            return
        units.append(
            PLAmendmentExtractionUnit(
                source_id=node.source_id,
                element_id=node.element_id,
                source_type=node.source_type,
                article_label=current_article,
                text=text,
                disposition=PLExtractionUnitDisposition.BENIGN,
                rule_id="POLAND.EXTRACTION.NON_AMENDMENT_UNIT",
                reason="leaf source unit has no admitted amendment-family marker",
                scope=current_scope,
                source_heading=source_heading,
            )
        )

    for node in document.nodes:
        visit(node, "")
    return tuple(units)


def _build_extraction_report(
    *,
    document: PLStructureDocument,
    metadata: PolandActMetadata,
    source_work_id: str,
    target_work_id: str,
    html_locator: str,
    pdf_locator: str,
    official_pdf_present: bool,
    official_pdf_locator: str = "",
    official_pdf_sha256: str = "",
    pdf_correspondence_status: str = "",
    official_pdf_residuals: tuple[PLArchivePilotResidual, ...] = (),
    selected_element_ids: tuple[str, ...],
    article_target_map: tuple[tuple[str, str], ...],
    scope_residuals: tuple[PLArchivePilotResidual, ...],
    units: tuple[PLAmendmentExtractionUnit, ...],
) -> PLAmendmentExtractionReport:
    relation_targets = _relation_targets(metadata)
    relation_confirmed = target_work_id in relation_targets
    selected_ids = frozenset(selected_element_ids)
    clauses = tuple(
        PLSourceClause(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=unit.text,
            article_label=unit.article_label,
            scope=unit.scope,
            source_heading=unit.source_heading,
        )
        for unit in units
        if (
            unit.disposition is PLExtractionUnitDisposition.CLAUSE
            and unit.element_id in selected_ids
        )
    )
    residuals: list[PLArchivePilotResidual] = [*scope_residuals, *official_pdf_residuals]
    for unit in units:
        if unit.rule_id != POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED:
            continue
        if unit.element_id not in selected_ids:
            continue
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=document.structure_locator,
                rule_id=unit.rule_id,
                reason=unit.reason,
                blocking=True,
                snippet=unit.text,
            )
        )
    if not relation_confirmed:
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=_detail_locator(source_work_id),
                rule_id="POLAND.EXTRACTION.TARGET_NOT_RELATION",
                reason=(
                    "requested target is not present in the source metadata's "
                    "Akty zmienione relation; target scope remains unresolved"
                ),
                blocking=True,
                snippet=target_work_id,
            )
        )
    if not clauses:
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=document.structure_locator,
                rule_id="POLAND.EXTRACTION.NO_AMENDMENT_CLAUSES",
                reason="no leaf source unit reached the typed amendment parser",
                blocking=True,
                snippet=document.publication_id,
            )
        )
    if not official_pdf_present:
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=pdf_locator,
                rule_id="POLAND.EXTRACTION.OFFICIAL_PDF_MISSING",
                reason=(
                    "HTML/struct candidates lack the archived official PDF "
                    "corroboration required for strict source admission"
                ),
                blocking=True,
                snippet=source_work_id,
            )
        )
    return PLAmendmentExtractionReport(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        structure_locator=document.structure_locator,
        html_locator=html_locator,
        pdf_locator=pdf_locator,
        source_digest=document.source_digest,
        source_title=metadata.title,
        source_publication_date=metadata.publication_date,
        source_entry_into_force=metadata.entry_into_force,
        relation_target_ids=relation_targets,
        relation_target_confirmed=relation_confirmed,
        article_target_map=article_target_map,
        target_scope_resolved=relation_confirmed and (len(relation_targets) == 1 or bool(selected_ids)),
        units=units,
        clauses=clauses,
        residuals=tuple(residuals),
        html_present=bool(html_locator),
        official_pdf_present=official_pdf_present,
        official_pdf_locator=official_pdf_locator,
        official_pdf_sha256=official_pdf_sha256,
        pdf_correspondence_status=pdf_correspondence_status,
        target_element_ids=tuple(sorted(
            unit.element_id for unit in units
            if unit.disposition is PLExtractionUnitDisposition.CLAUSE and unit.element_id in selected_ids
        )),
    )


def extract_poland_amendment_clauses_from_archive(
    archive: PLArchivePilotArchive,
    *,
    source_work_id: str,
    target_work_id: str,
) -> PLAmendmentExtractionReport:
    """Load one source work from Farchive and produce a typed extraction account."""

    detail_locator = _detail_locator(source_work_id)
    detail_bytes = archive.get(detail_locator)
    if detail_bytes is None:
        raise ValueError(f"POLAND.EXTRACTION.SOURCE_DETAIL_MISSING: {detail_locator}")
    try:
        metadata = parse_poland_act_metadata_bytes(detail_bytes)
    except PolandMetadataParseError as exc:
        raise ValueError(f"{exc.rule_id}: {exc.reason}; source={exc.snippet!r}") from exc

    structure_locator = f"{detail_locator}/struct"
    html_locator = f"{detail_locator}/text.html"
    pdf_locator = f"{detail_locator}/text.pdf"
    structure_bytes = archive.get(structure_locator)
    if structure_bytes is None:
        raise ValueError(f"POLAND.EXTRACTION.SOURCE_STRUCTURE_MISSING: {structure_locator}")
    html_bytes = archive.get(html_locator)
    document = parse_poland_structure_bytes(
        structure_bytes,
        publication_id=source_work_id,
        structure_locator=structure_locator,
        html_bytes=html_bytes,
    )
    relation_targets = _relation_targets(metadata)
    scope_residuals: list[PLArchivePilotResidual] = []
    article_target_pairs: set[tuple[str, str]] = set()
    selected_element_ids: set[str] = set()
    target_detail_by_id: dict[str, PolandActMetadata] = {}
    for relation_target in relation_targets:
        target_detail_locator = _detail_locator(relation_target)
        target_detail_bytes = archive.get(target_detail_locator)
        if target_detail_bytes is None:
            scope_residuals.append(
                PLArchivePilotResidual(
                    source_work_id=source_work_id,
                    target_work_id=target_work_id,
                    locator=target_detail_locator,
                    rule_id="POLAND.EXTRACTION.TARGET_DETAIL_MISSING",
                    reason="relation target metadata is absent from the archive",
                    blocking=True,
                    snippet=relation_target,
                )
            )
            continue
        try:
            target_detail_by_id[relation_target] = parse_poland_act_metadata_bytes(target_detail_bytes)
        except PolandMetadataParseError as exc:
            scope_residuals.append(
                PLArchivePilotResidual(
                    source_work_id=source_work_id,
                    target_work_id=target_work_id,
                    locator=target_detail_locator,
                    rule_id=exc.rule_id,
                    reason=exc.reason,
                    blocking=True,
                    snippet=exc.snippet,
                )
            )
    extraction_units = extract_poland_amendment_clauses(
        document,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
    )

    competing = len(relation_targets) > 1
    by_leaf = _leaf_related_targets(document, target_detail_by_id) if competing else {}
    for unit in extraction_units:
        if (
            unit.disposition is not PLExtractionUnitDisposition.CLAUSE
            and unit.rule_id != POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED
        ):
            continue
        possible = by_leaf.get(unit.element_id, set()) if competing else set(relation_targets)
        if len(possible) == 1:
            owner = next(iter(possible))
            if competing:
                article_target_pairs.add((unit.article_label, owner))
            if owner == target_work_id:
                selected_element_ids.add(unit.element_id)
        elif competing and (not possible or target_work_id in possible):
            scope_residuals.append(
                PLArchivePilotResidual(
                    source_work_id=source_work_id, target_work_id=target_work_id,
                    locator=structure_locator, rule_id="POLAND.EXTRACTION.UNIT_TARGET_SCOPE_UNRESOLVED",
                    reason="amendment leaf lacks a unique governing related-act citation",
                    blocking=True, snippet=unit.text,
                )
            )
    official_pdf = _official_pdf_evidence(
        archive,
        metadata=metadata,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        api_pdf_locator=pdf_locator,
    )
    return _build_extraction_report(
        document=document,
        metadata=metadata,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        html_locator=html_locator if html_bytes is not None else "",
        pdf_locator=pdf_locator,
        official_pdf_present=official_pdf.present,
        official_pdf_locator=official_pdf.locator,
        official_pdf_sha256=official_pdf.sha256,
        pdf_correspondence_status=official_pdf.correspondence_status,
        official_pdf_residuals=official_pdf.residuals,
        selected_element_ids=tuple(sorted(selected_element_ids)),
        article_target_map=tuple(sorted(article_target_pairs)),
        scope_residuals=tuple(scope_residuals),
        units=extraction_units,
    )


def _commencement_candidate_clauses(
    extraction: PLAmendmentExtractionReport,
) -> tuple[PLSourceClause, ...]:
    """Return non-amendment leaves for the proved-commencement check.

    Amendment clauses stay on the replay path.  A benign leaf is only a
    candidate here; the programme attaches a core event when temporal evidence
    is already ``PROVED``.  Metadata dates are not candidates of this kind.
    """

    return tuple(
        PLSourceClause(
            source_work_id=extraction.source_work_id,
            target_work_id=extraction.target_work_id,
            text=unit.text,
            article_label=unit.article_label,
            scope=unit.scope,
            source_heading=unit.source_heading,
        )
        for unit in extraction.units
        if unit.disposition is PLExtractionUnitDisposition.BENIGN and unit.text
    )


def compile_poland_archive_pilot(
    archive: PLArchivePilotArchive,
    *,
    source_work_id: str,
    target_work_id: str,
    strict: bool = False,
) -> PLArchiveReplayPilotReport:
    """Run acquisition-backed extraction, lowering and shared replay once.

    The function refuses to compile when the source evidence is incomplete or
    the target structural manifestation is absent.  It never converts a
    missing source into a synthetic empty tree and never repairs a residual
    from a checkpoint/oracle.
    """

    try:
        extraction = extract_poland_amendment_clauses_from_archive(
            archive,
            source_work_id=source_work_id,
            target_work_id=target_work_id,
        )
    except PLStructureParseError as exc:
        residual = PLArchivePilotResidual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            locator=_detail_locator(source_work_id) + "/struct",
            rule_id=exc.rule_id,
            reason=f"{exc.reason}; path={exc.path}",
            blocking=True,
            snippet=exc.snippet,
        )
        return PLArchiveReplayPilotReport(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            extraction=None,
            target_structure_digest="",
            target_findings=(),
            compilation=None,
            residuals=(residual,),
            disposition=PLArchivePilotDisposition.BLOCKED,
        )
    except (ValueError, TypeError) as exc:
        residual = PLArchivePilotResidual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            locator=_detail_locator(source_work_id),
            rule_id="POLAND.PILOT.EXTRACTION_BLOCKED",
            reason=str(exc),
            blocking=True,
            snippet=str(exc),
        )
        return PLArchiveReplayPilotReport(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            extraction=None,
            target_structure_digest="",
            target_findings=(),
            compilation=None,
            residuals=(residual,),
            disposition=PLArchivePilotDisposition.BLOCKED,
        )

    residuals = list(extraction.residuals)
    target_detail = _detail_locator(target_work_id)
    target_structure_locator = f"{target_detail}/struct"
    target_html_locator = f"{target_detail}/text.html"
    target_structure = archive.get(target_structure_locator)
    if target_structure is None:
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=target_structure_locator,
                rule_id="POLAND.PILOT.TARGET_STRUCTURE_MISSING",
                reason="target work has no archived structural manifestation",
                blocking=True,
                snippet=target_work_id,
            )
        )
        return PLArchiveReplayPilotReport(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            extraction=extraction,
            target_structure_digest="",
            target_findings=(),
            compilation=None,
            residuals=tuple(residuals),
            disposition=PLArchivePilotDisposition.BLOCKED,
        )

    target_html = archive.get(target_html_locator)
    try:
        target_document = parse_poland_structure_bytes(
            target_structure,
            publication_id=target_work_id,
            structure_locator=target_structure_locator,
            html_bytes=target_html,
        )
    except PLStructureParseError as exc:
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=target_structure_locator,
                rule_id=exc.rule_id,
                reason=f"{exc.reason}; path={exc.path}",
                blocking=True,
                snippet=exc.snippet,
            )
        )
        return PLArchiveReplayPilotReport(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            extraction=extraction,
            target_structure_digest="",
            target_findings=(),
            compilation=None,
            residuals=tuple(residuals),
            disposition=PLArchivePilotDisposition.BLOCKED,
        )
    target_ir: PLStructuralIRResult = build_poland_structural_ir(
        target_document,
        flatten_presentation_wrappers=True,
    )
    target_findings = tuple(finding.rule_id for finding in target_ir.findings)
    if (
        not extraction.relation_target_confirmed
        or not extraction.target_scope_resolved
        or not extraction.clauses
    ):
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=extraction.structure_locator,
                rule_id="POLAND.PILOT.SOURCE_ADMISSION_BLOCKED",
                reason="source relation or extracted clause admission is unresolved",
                blocking=True,
                snippet=source_work_id,
            )
        )
        return PLArchiveReplayPilotReport(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            extraction=extraction,
            target_structure_digest=target_ir.source_digest,
            target_findings=target_findings,
            compilation=None,
            residuals=tuple(residuals),
            disposition=PLArchivePilotDisposition.PARTIAL,
        )
    if not extraction.official_pdf_present:
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=extraction.pdf_locator,
                rule_id="POLAND.PILOT.PDF_CORROBORATION_PENDING",
                reason="strict replay admission requires an archived official PDF",
                blocking=True,
                snippet=source_work_id,
            )
        )
        return PLArchiveReplayPilotReport(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            extraction=extraction,
            target_structure_digest=target_ir.source_digest,
            target_findings=target_findings,
            compilation=None,
            residuals=tuple(residuals),
            disposition=PLArchivePilotDisposition.PARTIAL,
        )

    source_html = archive.get(extraction.html_locator) if extraction.html_locator else b""
    if extraction.source_entry_into_force:
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=extraction.source_work_id,
                rule_id="POLAND.PILOT.METADATA_EFFECTIVE_DATE_CANDIDATE",
                reason=(
                    "ELI entryIntoForce is retained as a temporal candidate but was not "
                    "promoted to operation authority or to a commencement event"
                ),
                blocking=False,
                snippet=extraction.source_entry_into_force,
            )
        )
    context = PLLoweringContext(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        enacted_date=extraction.source_publication_date,
        effective_date="",
        source_artifact_id=extraction.html_locator,
        source_bytes=source_html or b"",
        title=extraction.source_title,
    )
    compilation = compile_poland_program(
        target_ir.root,
        extraction.clauses,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        context=context,
        source_article=extraction.clauses[0].article_label,
        strict=strict,
        publication_date=extraction.source_publication_date,
        commencement_clauses=_commencement_candidate_clauses(extraction),
    )
    if compilation.lowered.residuals:
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=extraction.structure_locator,
                rule_id="POLAND.PILOT.LOWERING_RESIDUALS",
                reason=(
                    f"{len(compilation.lowered.residuals)} typed lowering residual(s) "
                    "remain in the source-to-replay account"
                ),
                blocking=True,
                snippet=compilation.lowered.residuals[0].source_text,
            )
            )
    if compilation.binding.residuals:
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=target_structure_locator,
                rule_id="POLAND.PILOT.TARGET_BINDING_RESIDUALS",
                reason=(
                    f"{len(compilation.binding.residuals)} target-binding residual(s) "
                    "remain after exact and unique-context resolution"
                ),
                blocking=True,
                snippet=compilation.binding.residuals[0].reason,
            )
        )
    if compilation.replay.residuals:
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=target_structure_locator,
                rule_id="POLAND.PILOT.REPLAY_RESIDUALS",
                reason=(
                    f"{len(compilation.replay.residuals)} replay operation(s) were "
                    "rejected by exact target/boundary checks"
                ),
                blocking=True,
                snippet=compilation.replay.residuals[0].reason,
            )
        )
    disposition = (
        PLArchivePilotDisposition.COMPILED
        if not any(residual.blocking for residual in residuals)
        else PLArchivePilotDisposition.PARTIAL
    )
    return PLArchiveReplayPilotReport(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        extraction=extraction,
        target_structure_digest=target_ir.source_digest,
        target_findings=target_findings,
        compilation=compilation,
        residuals=tuple(residuals),
        disposition=disposition,
    )


def compile_poland_archive_pilot_farchive(
    path: Path,
    *,
    source_work_id: str,
    target_work_id: str,
    strict: bool = False,
) -> PLArchiveReplayPilotReport:
    """Run the archive pilot against a read-only ``.farchive``."""

    from farchive import Farchive

    with Farchive(path, readonly=True) as archive:
        return compile_poland_archive_pilot(
            archive,
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            strict=strict,
        )


__all__ = [
    "PLAmendmentExtractionReport",
    "PLAmendmentExtractionUnit",
    "PLArchivePilotDisposition",
    "PLArchivePilotResidual",
    "PLArchiveReplayPilotReport",
    "PLExtractionUnitDisposition",
    "POLAND_ARCHIVE_PILOT_SCHEMA",
    "POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED",
    "compile_poland_archive_pilot",
    "compile_poland_archive_pilot_farchive",
    "extract_poland_amendment_clauses",
    "extract_poland_amendment_clauses_from_archive",
]
