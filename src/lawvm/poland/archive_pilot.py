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
    has_poland_amendment_family_marker,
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
    r"^(?:[0-9]{1,3}|[a-z])\)\s+",
    re.IGNORECASE,
    classifier_id="pl.archive_pilot.renumber_enumerator",
)
_RENUMBER_SOURCE_RE = compile_classifier_regex(
    r"dotychczasow\w{0,8}",
    re.IGNORECASE,
    classifier_id="pl.archive_pilot.renumber_source_word",
)
_RENUMBER_VERB_RE = compile_classifier_regex(
    r"oznacza\s+się\s+jako",
    re.IGNORECASE,
    classifier_id="pl.archive_pilot.renumber_verb",
)
_RENUMBER_NOUNS = ("ust.", "ust", "pkt", "§")
_TITLE_COMPARE_RE = re.compile(r"[^0-9a-ząćęłńóśźż]+", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(?:19|20)[0-9]{2}\b")
_PUBLICATION_POSITION_RE = compile_classifier_regex(
    r"\bpoz\.?\s{0,8}(?P<position>[0-9]{1,6})\b",
    classifier_id="pl.archive_pilot.publication_position",
)
_SCOPE_ACTION_MARKER_RE = compile_classifier_regex(
    r"(?:otrzym(?:uje|ują)\s+brzmienie|dodaje\s+si[eę]|"
    r"uchyla\s+si[eę]|skre[sś]la\s+si[eę]|zast[eę]puje\s+si[eę]|"
    r"wprowadza\s+si[eę]\s+zmiany|wprowadza\s+si[eę])",
    classifier_id="pl.archive_pilot.scope_action_marker",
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
    than repeating its title.  This is deliberately a source-link recognizer,
    not an amendment parser: it emits a typed candidate and the caller still
    has to resolve one target per leaf or retain an ambiguity.  The year must
    occur in the bounded publication context, which prevents a bare ``poz.``
    in an operative payload from becoming target authority.
    """

    parts = target_work_id.split("/")
    if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
        return ()
    target_year = int(parts[1])
    target_position = int(parts[2])
    normalised = _normalise_title_for_match(text)
    matches: list[_PLTargetCitationMatch] = []
    for position_match in _PUBLICATION_POSITION_RE.finditer(normalised):
        raw_position = position_match.group("position")
        if raw_position is None or int(raw_position) != target_position:
            continue
        window_start = max(0, position_match.start() - 240)
        left = normalised[window_start : position_match.start()]
        if not re.search(r"\bdz\b", left):
            continue
        if target_year not in (int(value) for value in _YEAR_RE.findall(left)):
            continue
        matches.append(
            _PLTargetCitationMatch(
                target_work_id=target_work_id,
                start=position_match.start(),
                rule_id="POLAND.EXTRACTION.PUBLICATION_CITATION_TARGET",
                source_text=normalised[window_start : position_match.end()],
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
    # A title citation and its journal citation can describe the same source;
    # retain the earliest witness only so one source unit cannot look
    # ambiguous merely because it carries both forms.
    earliest: _PLTargetCitationMatch | None = None
    for match in matches:
        if earliest is None or match.start < earliest.start:
            earliest = match
    return () if earliest is None else (earliest,)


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


def _select_unique_scope_witness(
    text: str,
    candidates: tuple[_PLTargetCitationMatch, ...],
) -> _PLTargetCitationMatch | None:
    """Select only an exact one-target witness, retaining real ambiguity.

    When a leaf names more than one related act, a candidate before the first
    operative marker owns the drafting chapeau while later citations are
    contextual.  This is a named, source-drafting precedence rule; ties and
    all-post-marker candidates remain unresolved rather than becoming
    ``last one wins``.
    """

    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        return None
    normalised = _normalise_title_for_match(text)
    action_starts = tuple(
        match.start() for match in _SCOPE_ACTION_MARKER_RE.finditer(normalised)
    )
    action_boundary = min(action_starts, default=len(normalised))
    before_action = tuple(
        candidate for candidate in candidates if candidate.start < action_boundary
    )
    return before_action[0] if len(before_action) == 1 else None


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


def _article_nodes(document: PLStructureDocument) -> tuple[PLStructureNode, ...]:
    nodes: list[PLStructureNode] = []

    def visit(node: PLStructureNode) -> None:
        if node.source_type == "arti":
            nodes.append(node)
        for child in node.children:
            visit(child)

    for node in document.nodes:
        visit(node)
    return tuple(nodes)


def _renumber_label(text: str, start: int) -> tuple[str, int] | None:
    """Read one dotted numeric label, rejecting a label glued to a period."""

    end = start
    groups = 0
    while end < len(text) and text[end].isdigit() and end - start < 4:
        end += 1
    if end == start:
        return None
    while groups < 3 and end + 1 < len(text) and text[end] == "." and text[end + 1].isdigit():
        end += 1
        group_start = end
        while end < len(text) and text[end].isdigit() and end - group_start < 4:
            end += 1
        if end == group_start:
            return None
        groups += 1
    return text[start:end], end


def _skip_renumber_quote(text: str, start: int) -> int | None:
    if start >= len(text) or text[start] != "„":
        return start
    close = text.find("”", start + 1, start + 82)
    if close < 0:
        return None
    return close + 1


def _skip_space_and_optional_quote(text: str, start: int) -> int | None:
    cursor = start
    if cursor < len(text) and text[cursor].isspace():
        while cursor < len(text) and text[cursor].isspace():
            cursor += 1
        quoted = _skip_renumber_quote(text, cursor)
        if quoted is None:
            return None
        cursor = quoted
        while cursor < len(text) and text[cursor].isspace():
            cursor += 1
    return cursor


def _renumber_noun_and_label(text: str, start: int) -> tuple[str, str, int] | None:
    for noun in _RENUMBER_NOUNS:
        if text.startswith(noun, start):
            cursor = start + len(noun)
            if cursor < len(text) and text[cursor] == "." and noun != "ust.":
                cursor += 1
            if cursor >= len(text) or not text[cursor].isspace():
                continue
            cursor += 1
            while cursor < len(text) and text[cursor].isspace():
                cursor += 1
            label = _renumber_label(text, cursor)
            if label is None:
                return None
            return noun.rstrip(".").casefold(), label[0], label[1]
    return None


def _surface_existing_unit_renumber(text: str) -> tuple[str, str] | None:
    """Return source and destination labels of one whole-leaf renumber."""

    body = text
    enum = _RENUMBER_ENUM_RE.match(body)
    if enum is not None:
        body = body[enum.end() :]
    source_word = _RENUMBER_SOURCE_RE.match(body)
    if source_word is None:
        return None
    cursor = source_word.end()
    if cursor >= len(body) or not body[cursor].isspace():
        return None
    while cursor < len(body) and body[cursor].isspace():
        cursor += 1
    source = _renumber_noun_and_label(body, cursor)
    if source is None:
        return None
    cursor = _skip_space_and_optional_quote(body, source[2])
    if cursor is None:
        return None
    verb = _RENUMBER_VERB_RE.match(body, cursor)
    if verb is None:
        return None
    cursor = verb.end()
    if cursor >= len(body) or not body[cursor].isspace():
        return None
    while cursor < len(body) and body[cursor].isspace():
        cursor += 1
    destination = _renumber_noun_and_label(body, cursor)
    if destination is None or destination[0] != source[0]:
        return None
    cursor = _skip_space_and_optional_quote(body, destination[2])
    if cursor is None:
        return None
    while cursor < len(body) and body[cursor].isspace():
        cursor += 1
    if cursor < len(body) and body[cursor] in ";,.":
        cursor += 1
    while cursor < len(body) and body[cursor].isspace():
        cursor += 1
    if cursor != len(body):
        return None
    return source[1], destination[1]


def _exact_existing_unit_renumber(text: str, *, source_work_id: str) -> bool:
    """Admit one dotychczasowy renumber whose labels match the parser's.

    The destination label must be the source token, not a trailing period the
    parser would otherwise keep.  Any other ``oznacza się`` leaf stays residual.
    """

    labels = _surface_existing_unit_renumber(text)
    if labels is None:
        return False
    source_label, destination_label = labels
    parsed = parse_poland_amendment_clause(
        text,
        source_work_id=source_work_id,
        target_work_id=source_work_id,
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
        instruction.target.label == source_label
        and instruction.destination.label == destination_label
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
            text, source_work_id=source_work_id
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
        if has_poland_amendment_family_marker(text):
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
    article_label: str | None = None,
    selected_element_ids: tuple[str, ...] = (),
    article_target_map: tuple[tuple[str, str], ...] = (),
    scope_residuals: tuple[PLArchivePilotResidual, ...] = (),
    extraction_units: tuple[PLAmendmentExtractionUnit, ...] | None = None,
) -> PLAmendmentExtractionReport:
    relation_targets = _relation_targets(metadata)
    relation_confirmed = target_work_id in relation_targets
    units = (
        extraction_units
        if extraction_units is not None
        else extract_poland_amendment_clauses(
            document,
            source_work_id=source_work_id,
            target_work_id=target_work_id,
        )
    )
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
            and (
                (
                    bool(selected_ids)
                    and unit.element_id in selected_ids
                )
                or (
                    not selected_ids
                    and (article_label is None or unit.article_label == article_label)
                )
            )
        )
    )
    residuals: list[PLArchivePilotResidual] = [*scope_residuals, *official_pdf_residuals]
    for unit in units:
        if unit.rule_id != POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED:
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
        target_scope_resolved=(
            relation_confirmed
            and (
                (
                    len(relation_targets) == 1
                    and relation_targets[0] == target_work_id
                )
                or bool(selected_element_ids)
                or any(
                    label == article_label and target == target_work_id
                    for label, target in article_target_map
                )
            )
        ),
        units=units,
        clauses=clauses,
        residuals=tuple(residuals),
        html_present=bool(html_locator),
        official_pdf_present=official_pdf_present,
        official_pdf_locator=official_pdf_locator,
        official_pdf_sha256=official_pdf_sha256,
        pdf_correspondence_status=pdf_correspondence_status,
        target_element_ids=tuple(sorted(selected_element_ids)),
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
    selected_article_label: str | None = None
    selected_element_ids: set[str] = set()
    ambiguous_unit_target = False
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

    # A structural leaf is the smallest source-owned unit that can carry a
    # target citation.  Prefer it over an article-wide filter so a compound
    # article can amend two related acts without replaying both operations
    # against each target.
    for unit in extraction_units:
        if unit.disposition is not PLExtractionUnitDisposition.CLAUSE:
            continue
        candidates = _article_target_citation_matches(
            unit.text,
            target_metadata_by_id=target_detail_by_id,
        )
        witness = _select_unique_scope_witness(unit.text, candidates)
        if witness is not None:
            article_target_pairs.add((unit.article_label, witness.target_work_id))
            if witness.target_work_id == target_work_id:
                selected_element_ids.add(unit.element_id)
        elif any(
            candidate.target_work_id == target_work_id for candidate in candidates
        ):
            ambiguous_unit_target = True

    for article in _article_nodes(document):
        # The target chapeau is at the front of the article; later footnotes
        # can cite unrelated Acts and must not widen the article's target.
        article_text = _normalise_title_for_match(article.html_text[:600])
        candidates = tuple(
            _PLTargetCitationMatch(
                target_work_id=relation_target,
                start=article_text.find(_title_citation_signature(target_metadata.title)),
                rule_id="POLAND.EXTRACTION.TITLE_CITATION_TARGET",
                source_text=_title_citation_signature(target_metadata.title),
            )
            for relation_target, target_metadata in target_detail_by_id.items()
            if _title_citation_signature(target_metadata.title) in article_text
        )
        witness = _select_unique_scope_witness(article_text, candidates)
        if witness is not None:
            article_target_pairs.add((article.label or article.element_id, witness.target_work_id))
    selected_labels = tuple(
        label
        for label, mapped_target in sorted(article_target_pairs)
        if mapped_target == target_work_id
    )
    if selected_element_ids:
        selected_article_label = None
    elif len(selected_labels) == 1:
        selected_article_label = selected_labels[0]
    elif len(relation_targets) > 1:
        scope_residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=structure_locator,
                rule_id=(
                    "POLAND.EXTRACTION.UNIT_TARGET_SCOPE_UNRESOLVED"
                    if ambiguous_unit_target
                    else "POLAND.EXTRACTION.ARTICLE_TARGET_SCOPE_UNRESOLVED"
                ),
                reason=(
                    "source work has multiple Akty zmienione targets and no unique "
                    "leaf target witness was found"
                    if ambiguous_unit_target
                    else "source work has multiple Akty zmienione targets and no unique "
                    "article-to-target title witness was found"
                ),
                blocking=True,
                snippet=source_work_id,
            )
        )
    # A single exact ``Akty zmienione`` relation is already a unique target
    # witness.  Article-title matching is required only when several relation
    # targets compete; otherwise demanding a redundant title citation turns a
    # source-complete single-target act into a false blocking residual.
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
        article_label=selected_article_label,
        selected_element_ids=tuple(sorted(selected_element_ids)),
        article_target_map=tuple(sorted(article_target_pairs)),
        scope_residuals=tuple(scope_residuals),
        extraction_units=extraction_units,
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
