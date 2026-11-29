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
from lawvm.poland.amendment_ast import PLSourceClause, PLSourceSpan, PLTargetKind, PLTargetRef
from lawvm.poland.amendment_parser import (
    PLDeclaredScopeParseError,
    POLAND_DECLARED_SCOPE_AMBIGUOUS,
    POLAND_GOVERNING_CHAPEAU_UNPROVED,
    POLAND_PAIRED_PARAGRAPH_REPLACEMENT_RULE,
    POLAND_TEXT_INSERT_AFTER_WORDS_RULE,
    _scoped_target,
    _target_within_scope,
    _unproved_chapeau,
    poland_amendment_marker_start,
    poland_governing_citation,
    parse_poland_amendment_clause,
    parse_poland_amendment_program,
    parse_poland_declared_scope,
)
from lawvm.poland.amendatory import PLLoweringContext
from lawvm.poland.eli_api import (
    PLApiParseError,
    discover_official_pdf_links,
    is_official_publication_pdf_link,
    official_journal_landing_locator,
)
from lawvm.poland.pipeline import PLCompilationResult, _compile_parsed_poland_program
from lawvm.poland.sources import (
    PolandActMetadata,
    PolandMetadataParseError,
    parse_poland_act_metadata_bytes,
)
from lawvm.poland.structural_source import (
    POLAND_HTML_AMBIGUOUS_UNIT,
    PLStructureDocument,
    PLStructureParseError,
    PLStructureNode,
    PLStructuralIRResult,
    build_poland_structural_ir,
    parse_poland_structure_bytes,
)
from lawvm.substrate.canonical_json import JsonValue

POLAND_ARCHIVE_PILOT_SCHEMA = "lawvm.poland.archive_pilot.v1"
# A marked leaf outside the admitted constructions stays on the extraction account.
POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED = (
    "POLAND.EXTRACTION.AMENDMENT_LEAF_UNADMITTED"
)
_AMENDMENT_LEAF_RESIDUALS = frozenset({
    POLAND_HTML_AMBIGUOUS_UNIT,
    POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED,
    POLAND_GOVERNING_CHAPEAU_UNPROVED,
    POLAND_DECLARED_SCOPE_AMBIGUOUS,
})
_DETAIL_BASE = "https://api.sejm.gov.pl/eli/acts/"
# Leaves this lexicon already routes stay on that route.  The exported family
# prefilter names the wider set; additional leaves need a typed reading.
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
    quoted_paragraph_spans: tuple[PLSourceSpan, ...] = ()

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


def _document_introduction(node: PLStructureNode, prefix: str) -> bool:
    """Recognize the publication envelope and its introductory enactment formula."""
    title = node.title.casefold()
    if title not in {"treść ustawy", "treść rozporządzenia", "treść dekretu"}:
        return False
    printed = prefix.casefold()
    if not printed or printed == title:
        return True
    if not printed.startswith(title + " "):
        return False
    formula = printed[len(title):].strip()
    if title == "treść ustawy" and formula.startswith("na mocy art. "):
        article, _, proclamation = formula.removeprefix("na mocy art. ").partition(" ")
        return article.isdecimal() and proclamation == "konstytucji ogłaszam ustawę następującej treści:"
    return (
        title == "treść rozporządzenia"
        and formula.startswith("na podstawie ")
        and formula.endswith("zarządza się, co następuje:")
        or title != "treść rozporządzenia" and formula.endswith("stanowi się, co następuje:")
    )


def _chapeau_prefix(node: PLStructureNode, *, root: bool) -> str:
    context = node.html_context
    prefix = context.before_children if context is not None else ""
    if root and node.source_type == "part" and _document_introduction(node, prefix):
        return ""
    if node.label is not None:
        label = node.label.casefold()
        container = {"bran": "dział", "chpt": "rozdział", "schp": "oddział", "titl": "tytuł"}.get(node.source_type)
        printed_kind_label = " ".join(prefix.casefold().split()[:2])
        # The ELI caption separates its numbering and title with a dash.
        if (
            container is not None and printed_kind_label == f"{container} {label}"
            and prefix == _normalise_text(node.title.replace(" - ", " "))
        ):
            return ""
        heading = {"arti": f"art. {label}.", "para": f"§ {label}."}.get(node.source_type)
        if prefix.casefold() == heading or prefix.casefold() in {f"{label}.", f"{label})"}:
            return ""
    return prefix


def _leaf_related_targets(
    document: PLStructureDocument,
    targets: dict[str, PolandActMetadata],
    eligible_leaves: set[str],
) -> dict[str, frozenset[str] | None]:
    """Bind each leaf to its governing citation or its structural parent's chapeau."""
    by_leaf: dict[str, frozenset[str] | None] = {}

    def visit(node: PLStructureNode, inherited: frozenset[str] | None, *, root: bool = False) -> None:
        if not node.children and node.element_id not in eligible_leaves:
            return
        prefix = _chapeau_prefix(node, root=root) if node.children else node.html_text
        citation = poland_governing_citation(prefix, targets) if prefix else None
        related = inherited
        if citation is not None:
            related = citation.target_ids if inherited is None else inherited & citation.target_ids
        if not node.children:
            by_leaf[node.element_id] = related
            return
        for child in node.children:
            visit(child, related)

    for node in document.nodes:
        visit(node, None, root=True)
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
    ambiguous = {row.source_id: row for row in document.ambiguous_html_units}

    def visit(
        node: PLStructureNode,
        article_label: str,
        inherited_scope: PLTargetRef | None = None,
        inherited_source_heading: PLTargetRef | None = None,
        governing_residual: PLDeclaredScopeParseError | None = None,
        *, root: bool = False,
    ) -> None:
        current_article = node.label if node.source_type == "arti" and node.label else article_label
        own_heading: PLTargetRef | None = None
        if node.label and node.source_type == "arti":
            own_heading = PLTargetRef(
                kind=PLTargetKind.ARTICLE,
                label=node.label,
                source_text=f"Art. {node.label}",
            )
        elif node.label and node.source_type == "para":
            own_heading = PLTargetRef(
                kind=PLTargetKind.SECTION,
                label=node.label,
                source_text=f"§ {node.label}",
            )
        source_heading = own_heading or inherited_source_heading
        text = _normalise_text(node.html_text)
        current_scope = inherited_scope
        context = node.html_context
        if node.element_id in ambiguous:
            witness = ambiguous[node.element_id]
            governing_residual = PLDeclaredScopeParseError(
                source_text=witness.snippet, rule_id=witness.rule_id, reason=witness.reason,
            )
        if node.children and governing_residual is None:
            try:
                document_wrapper = root and node.source_type == "part" and not text and _document_introduction(node, "")
                missing_boundary = (
                    not document_wrapper if context is None else not context.all_children_identified
                )
                if missing_boundary:
                    raise _unproved_chapeau(
                        text or node.title or node.element_id, "the owning HTML parent and child boundaries are unproved",
                    )
                if context is not None and context.after_first_child.strip(" \t\r\n.;,"):
                    raise _unproved_chapeau(
                        context.after_first_child, "governing wording after a child is outside the supported chapeau",
                    )
                prefix = _chapeau_prefix(node, root=root)
                if prefix:
                    local = parse_poland_declared_scope(prefix, source_heading=own_heading, complete_chapeau=True)
                    joined = _scoped_target(local, inherited_scope)
                    if inherited_scope is not None and joined is not None and not _target_within_scope(joined, inherited_scope):
                        raise _unproved_chapeau(prefix, "the nested scope contradicts the enclosing chapeau")
                    current_scope = joined
            except PLDeclaredScopeParseError as exc:
                governing_residual = exc
        if node.children:
            units.append(
                PLAmendmentExtractionUnit(
                    source_id=node.source_id,
                    element_id=node.element_id,
                    source_type=node.source_type,
                    article_label=current_article,
                    text=(
                        _normalise_text(f"{context.before_children} {context.after_first_child}")
                        if context is not None else text
                    ),
                    disposition=(
                        PLExtractionUnitDisposition.RESIDUAL
                        if governing_residual is not None
                        else PLExtractionUnitDisposition.CONTEXT
                    ),
                    rule_id=(
                        governing_residual.rule_id
                        if governing_residual is not None
                        else "POLAND.EXTRACTION.STRUCTURAL_CONTEXT"
                    ),
                    reason=(
                        f"{governing_residual.reason}; source={governing_residual.source_text!r}"
                        if governing_residual is not None
                        else "internal structural node is retained as context; leaf units own clauses"
                    ),
                    scope=current_scope,
                    source_heading=source_heading,
                )
            )
            for child in node.children:
                visit(child, current_article, current_scope, source_heading, governing_residual)
            return
        if not text:
            missing_binding = governing_residual if (
                governing_residual is not None and governing_residual.rule_id == POLAND_HTML_AMBIGUOUS_UNIT
            ) else None
            units.append(
                PLAmendmentExtractionUnit(
                    source_id=node.source_id,
                    element_id=node.element_id,
                    source_type=node.source_type,
                    article_label=current_article,
                    text=missing_binding.source_text if missing_binding else "",
                    disposition=PLExtractionUnitDisposition.RESIDUAL,
                    rule_id=missing_binding.rule_id if missing_binding else "POLAND.EXTRACTION.LEAF_TEXT_MISSING",
                    reason=missing_binding.reason if missing_binding else "leaf structure unit has no corroborating HTML text",
                    scope=current_scope,
                    source_heading=source_heading,
                )
            )
            return
        marked = poland_amendment_marker_start(text) is not None
        admitted = _AMENDMENT_MARKER_RE.search(text) is not None or _exact_existing_unit_renumber(
            text, source_work_id=source_work_id, scope=current_scope, source_heading=source_heading
        )
        if marked and not admitted:
            parsed = parse_poland_amendment_clause(
                text,
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                scope=current_scope,
                source_article=current_article,
                source_heading=source_heading,
                quoted_paragraph_spans=node.quoted_paragraph_spans,
            )
            admitted = parsed.instruction is not None and parsed.instruction.rule_id in {
                POLAND_PAIRED_PARAGRAPH_REPLACEMENT_RULE,
                POLAND_TEXT_INSERT_AFTER_WORDS_RULE,
            }
        if admitted:
            units.append(
                PLAmendmentExtractionUnit(
                    source_id=node.source_id,
                    element_id=node.element_id,
                    source_type=node.source_type,
                    article_label=current_article,
                    text=text,
                    disposition=(
                        PLExtractionUnitDisposition.RESIDUAL
                        if governing_residual is not None else PLExtractionUnitDisposition.CLAUSE
                    ),
                    rule_id=(
                        governing_residual.rule_id
                        if governing_residual is not None else "POLAND.EXTRACTION.AMENDMENT_LEAF"
                    ),
                    reason=(
                        f"{governing_residual.reason}; source={governing_residual.source_text!r}"
                        if governing_residual is not None else "the amendment leaf is admitted to typed parsing"
                    ),
                    scope=current_scope,
                    source_heading=source_heading,
                    quoted_paragraph_spans=node.quoted_paragraph_spans,
                )
            )
            return
        if marked:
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
                        "the amendment marker remains outside the admitted source constructions"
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
        visit(node, "", root=True)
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
            quoted_paragraph_spans=unit.quoted_paragraph_spans,
        )
        for unit in units
        if (
            unit.disposition is PLExtractionUnitDisposition.CLAUSE
            and unit.element_id in selected_ids
        )
    )
    residuals: list[PLArchivePilotResidual] = [*scope_residuals, *official_pdf_residuals]
    for unit in units:
        if unit.rule_id not in _AMENDMENT_LEAF_RESIDUALS:
            continue
        if unit.element_id not in selected_ids:
            continue
        residuals.append(
            PLArchivePilotResidual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                locator=html_locator if unit.rule_id == POLAND_HTML_AMBIGUOUS_UNIT else document.structure_locator,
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
        target_scope_resolved=relation_confirmed and bool(selected_ids),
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
    extraction, _ = _extract_poland_amendment_clauses_from_archive(
        archive, source_work_id=source_work_id, target_work_id=target_work_id,
    )
    return extraction


def _extract_poland_amendment_clauses_from_archive(
    archive: PLArchivePilotArchive,
    *,
    source_work_id: str,
    target_work_id: str,
) -> tuple[PLAmendmentExtractionReport, PolandActMetadata | None]:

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

    candidate_units = tuple(
        unit for unit in extraction_units
        if unit.disposition is PLExtractionUnitDisposition.CLAUSE
        or unit.rule_id in _AMENDMENT_LEAF_RESIDUALS
    )
    by_leaf = _leaf_related_targets(
        document, target_detail_by_id, {unit.element_id for unit in candidate_units},
    )
    single_related = frozenset(relation_targets) if len(relation_targets) == 1 else frozenset()
    for unit in candidate_units:
        if unit.element_id not in by_leaf:
            continue
        cited = by_leaf[unit.element_id]
        possible = single_related if cited is None else cited
        if len(possible) == 1:
            owner = next(iter(possible))
            if len(relation_targets) > 1:
                article_target_pairs.add((unit.article_label, owner))
            if owner == target_work_id:
                selected_element_ids.add(unit.element_id)
        elif relation_targets and (not possible or target_work_id in possible):
            scope_residuals.append(
                PLArchivePilotResidual(
                    source_work_id=source_work_id, target_work_id=target_work_id,
                    locator=structure_locator, rule_id="POLAND.EXTRACTION.UNIT_TARGET_SCOPE_UNRESOLVED",
                    reason=(
                        "the governing date, title and original journal did not establish one related act"
                        if cited is not None else
                        "amendment leaf has no governing related-act citation among competing relations"
                    ),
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
    extraction = _build_extraction_report(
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
    return extraction, target_detail_by_id.get(target_work_id)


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
        extraction, target_metadata = _extract_poland_amendment_clauses_from_archive(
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
    ambiguous_targets = target_document.ambiguous_html_units
    residuals.extend(
        PLArchivePilotResidual(
            source_work_id=source_work_id, target_work_id=target_work_id, locator=target_html_locator,
            rule_id=row.rule_id, reason=row.reason, blocking=True, snippet=row.snippet,
        )
        for row in ambiguous_targets
    )
    source_admission_blocked = (
        not extraction.relation_target_confirmed
        or not extraction.target_scope_resolved
        or not extraction.clauses
    )
    if source_admission_blocked:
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
    if source_admission_blocked or ambiguous_targets:
        return PLArchiveReplayPilotReport(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            extraction=extraction,
            target_structure_digest=target_ir.source_digest,
            target_findings=target_findings,
            compilation=None,
            residuals=tuple(residuals),
            disposition=PLArchivePilotDisposition.BLOCKED if ambiguous_targets else PLArchivePilotDisposition.PARTIAL,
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
    program = parse_poland_amendment_program(
        extraction.clauses,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_article=extraction.clauses[0].article_label,
        target_metadata={target_work_id: target_metadata} if target_metadata is not None else {},
    )
    compilation = _compile_parsed_poland_program(
        target_ir.root,
        program,
        context=context,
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
