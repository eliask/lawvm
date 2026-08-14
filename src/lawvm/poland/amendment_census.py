"""Read-only amendment-formula, target-shape and temporal census."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from lxml import etree, html as lxml_html

from lawvm.poland.amendment_parser import parse_poland_amendment_clause
from lawvm.poland.amendment_ast import PLAmendmentParseResult, PLParserDisposition
from lawvm.poland.commencement import parse_poland_commencement_clause
from lawvm.poland.temporal_effects import parse_poland_temporal_effect
from lawvm.poland.sources import PolandActMetadata, PolandMetadataParseError, parse_poland_act_metadata_bytes


POLAND_AMENDMENT_CENSUS_SCHEMA = "lawvm.poland.amendment_census.v1"
_DETAIL_RE = re.compile(r"^https://api\.sejm\.gov\.pl/eli/acts/[A-Z][A-Z0-9_-]*/[0-9]{4}/[0-9]+$")
_UNIT_CLASS_RE = re.compile(r"\bunit_(?:arti|para|pass|pint|lett|slet|none)\b")


class PLFormulaFamily(StrEnum):
    REPLACE_UNIT = "replace_unit"
    INSERT_UNIT = "insert_unit"
    REPEAL_UNIT = "repeal_unit"
    REPLACE_TEXT = "replace_text"
    INSERT_TEXT = "insert_text"
    DELETE_TEXT = "delete_text"
    RENUMBER_UNIT = "renumber_unit"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True, slots=True)
class PLAmendmentFormulaObservation:
    publication_id: str
    source_locator: str
    source_unit_id: str
    source_text: str
    family: PLFormulaFamily
    parser_disposition: PLParserDisposition
    rule_id: str
    target_shape: str
    temporal_shape: str
    advanced_temporal_shape: str = "unparsed"

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": "lawvm.poland.amendment_formula_observation.v1",
            "publication_id": self.publication_id,
            "source_locator": self.source_locator,
            "source_unit_id": self.source_unit_id,
            "source_text": self.source_text[:400],
            "family": self.family.value,
            "parser_disposition": self.parser_disposition.value,
            "rule_id": self.rule_id,
            "target_shape": self.target_shape,
            "temporal_shape": self.temporal_shape,
            "advanced_temporal_shape": self.advanced_temporal_shape,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLAmendmentCensusResidual:
    publication_id: str
    source_locator: str
    source_unit_id: str
    source_text: str
    rule_id: str
    reason: str

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": "lawvm.poland.amendment_census_residual.v1",
            "publication_id": self.publication_id,
            "source_locator": self.source_locator,
            "source_unit_id": self.source_unit_id,
            "source_text": self.source_text[:400],
            "rule_id": self.rule_id,
            "reason": self.reason,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLAmendmentCensusReport:
    archive_path: str
    publications_scanned: int
    html_units_scanned: int
    observations: tuple[PLAmendmentFormulaObservation, ...]
    residuals: tuple[PLAmendmentCensusResidual, ...]
    formula_counts: tuple[tuple[str, int], ...]
    target_shape_counts: tuple[tuple[str, int], ...]
    temporal_shape_counts: tuple[tuple[str, int], ...]
    advanced_temporal_shape_counts: tuple[tuple[str, int], ...] = ()

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": POLAND_AMENDMENT_CENSUS_SCHEMA,
            "archive_path": self.archive_path,
            "publications_scanned": self.publications_scanned,
            "html_units_scanned": self.html_units_scanned,
            "observations": [row.to_jsonable() for row in self.observations],
            "residuals": [row.to_jsonable() for row in self.residuals],
            "formula_counts": [{"family": key, "count": count} for key, count in self.formula_counts],
            "target_shape_counts": [{"shape": key, "count": count} for key, count in self.target_shape_counts],
            "temporal_shape_counts": [{"shape": key, "count": count} for key, count in self.temporal_shape_counts],
            "advanced_temporal_shape_counts": [
                {"shape": key, "count": count} for key, count in self.advanced_temporal_shape_counts
            ],
            "replay_authorized": False,
        }


class PLAmendmentCensusArchive(Protocol):
    def locators(self, pattern: str = "%") -> list[str]: ...

    def get(self, locator: str) -> bytes | None: ...


def _family(result: PLAmendmentParseResult) -> PLFormulaFamily:
    instruction = result.instruction
    if instruction is None:
        return PLFormulaFamily.UNSUPPORTED
    value = instruction.kind.value
    try:
        return PLFormulaFamily(value)
    except ValueError:
        return PLFormulaFamily.UNSUPPORTED


def _target_shape(result: PLAmendmentParseResult) -> str:
    instruction = result.instruction
    target = None if instruction is None else instruction.target
    if target is None:
        return "none"
    return "/".join(component.kind.value for component in target.chain())


def census_poland_amendment_html(
    html_bytes: bytes,
    *,
    publication_id: str,
    source_locator: str,
) -> tuple[tuple[PLAmendmentFormulaObservation, ...], tuple[PLAmendmentCensusResidual, ...]]:
    """Scan each structural source unit once and classify it terminally."""

    if not isinstance(html_bytes, bytes):
        raise TypeError("census_poland_amendment_html expects bytes")
    try:
        # The ELI HTML responses are UTF-8.  Passing raw bytes to lxml lets
        # its legacy HTML sniffing override the explicit response charset and
        # produces mojibake (for example ``SposÃ³b``).  Decode at the source
        # boundary so every downstream witness is canonical text.
        root = lxml_html.fromstring(html_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, etree.ParserError) as exc:
        residual = PLAmendmentCensusResidual(
            publication_id=publication_id,
            source_locator=source_locator,
            source_unit_id="<document>",
            source_text=html_bytes[:400].decode("utf-8", errors="replace"),
            rule_id="POLAND.AMENDMENT_CENSUS.HTML_PARSE",
            reason=str(exc),
        )
        return (), (residual,)
    observations: list[PLAmendmentFormulaObservation] = []
    residuals: list[PLAmendmentCensusResidual] = []
    units = root.iter()
    for unit in units:
        class_value = unit.get("class") or ""
        if not _UNIT_CLASS_RE.search(class_value):
            continue
        unit_id = unit.get("id") or "<unit>"
        text = " ".join(str(part) for part in unit.itertext()).strip()
        text = " ".join(text.split())
        if not text:
            residuals.append(
                PLAmendmentCensusResidual(
                    publication_id=publication_id,
                    source_locator=source_locator,
                    source_unit_id=unit_id,
                    source_text="",
                    rule_id="POLAND.AMENDMENT_CENSUS.EMPTY_UNIT",
                    reason="structural unit has no text witness",
                )
            )
            continue
        parsed = parse_poland_amendment_clause(
            text,
            source_work_id=publication_id,
            target_work_id="census-target",
        )
        instruction = parsed.instruction
        rule_id = (
            instruction.rule_id
            if instruction is not None
            else parsed.residual.rule_id
            if parsed.residual is not None
            else "POLAND.AMENDMENT_CENSUS.RESULT_MISSING"
        )
        temporal = parse_poland_commencement_clause(text)
        temporal_shape = temporal.rule.kind.value if temporal.rule is not None else "unparsed"
        advanced_temporal = parse_poland_temporal_effect(text)
        advanced_temporal_shape = (
            advanced_temporal.effect.kind.value
            if advanced_temporal.effect is not None
            else "typed_residual"
            if advanced_temporal.residual is not None
            and advanced_temporal.residual.rule_id != "POLAND.TEMPORAL_EFFECT.UNPARSED"
            else "unparsed"
        )
        if parsed.disposition is PLParserDisposition.PARSED:
            observations.append(
                PLAmendmentFormulaObservation(
                    publication_id=publication_id,
                    source_locator=source_locator,
                    source_unit_id=unit_id,
                    source_text=text,
                    family=_family(parsed),
                    parser_disposition=parsed.disposition,
                    rule_id=rule_id,
                    target_shape=_target_shape(parsed),
                    temporal_shape=temporal_shape,
                    advanced_temporal_shape=advanced_temporal_shape,
                )
            )
        else:
            residuals.append(
                PLAmendmentCensusResidual(
                    publication_id=publication_id,
                    source_locator=source_locator,
                    source_unit_id=unit_id,
                    source_text=text,
                    rule_id=rule_id,
                    reason=(parsed.residual.reason if parsed.residual is not None else "parser result missing"),
                )
            )
    return tuple(observations), tuple(residuals)


def census_poland_amendments(
    archive: PLAmendmentCensusArchive,
    *,
    archive_path: str = "",
    max_publications: int | None = 1000,
) -> PLAmendmentCensusReport:
    locators = tuple(sorted(locator for locator in archive.locators("https://api.sejm.gov.pl/eli/acts/%/%") if _DETAIL_RE.fullmatch(locator)))
    metadata: list[tuple[str, PolandActMetadata]] = []
    for locator in locators:
        payload = archive.get(locator)
        if payload is None:
            continue
        try:
            metadata.append((locator, parse_poland_act_metadata_bytes(payload)))
        except PolandMetadataParseError:
            continue
    amenders = [
        item
        for item in metadata
        if any(reference.category == "Akty zmienione" for reference in item[1].references)
    ]
    # The blueprint census is about amendment formulae, not every consolidated
    # attachment.  Keep a deterministic all-metadata fallback for tiny fixtures
    # that contain no relation rows, so the account remains useful in tests.
    candidates = amenders or metadata
    selected = candidates if max_publications is None else candidates[:max_publications]
    observations: list[PLAmendmentFormulaObservation] = []
    residuals: list[PLAmendmentCensusResidual] = []
    for locator, row in selected:
        html_locator = f"{locator}/text.html"
        payload = archive.get(html_locator)
        if payload is None:
            residuals.append(
                PLAmendmentCensusResidual(
                    publication_id=row.act_id.canonical,
                    source_locator=html_locator,
                    source_unit_id="<html>",
                    source_text="",
                    rule_id="POLAND.AMENDMENT_CENSUS.HTML_MISSING",
                    reason="HTML manifestation is absent from archive",
                )
            )
            continue
        rows, missing = census_poland_amendment_html(
            payload,
            publication_id=row.act_id.canonical,
            source_locator=html_locator,
        )
        observations.extend(rows)
        residuals.extend(missing)
    formula_counts = Counter(row.family.value for row in observations)
    target_counts = Counter(row.target_shape for row in observations)
    temporal_counts = Counter(row.temporal_shape for row in observations)
    advanced_temporal_counts = Counter(row.advanced_temporal_shape for row in observations)
    return PLAmendmentCensusReport(
        archive_path=archive_path,
        publications_scanned=len(selected),
        html_units_scanned=len(observations) + len(residuals),
        observations=tuple(observations),
        residuals=tuple(residuals),
        formula_counts=tuple(sorted(formula_counts.items())),
        target_shape_counts=tuple(sorted(target_counts.items())),
        temporal_shape_counts=tuple(sorted(temporal_counts.items())),
        advanced_temporal_shape_counts=tuple(sorted(advanced_temporal_counts.items())),
    )


def census_poland_amendments_farchive(path: Path, *, max_publications: int | None = 1000) -> PLAmendmentCensusReport:
    from farchive import Farchive

    with Farchive(path, readonly=True) as archive:
        return census_poland_amendments(archive, archive_path=str(path), max_publications=max_publications)


__all__ = [
    "PLAmendmentCensusReport",
    "PLAmendmentCensusResidual",
    "PLAmendmentFormulaObservation",
    "PLFormulaFamily",
    "POLAND_AMENDMENT_CENSUS_SCHEMA",
    "census_poland_amendment_html",
    "census_poland_amendments",
    "census_poland_amendments_farchive",
]
