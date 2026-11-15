"""Diagnostic inventory for UK statutory-instrument source semantics.

The records here are evidence surfaces for SI-specific semantics. They do not
lower effects or mutate replay state.
"""

from collections import Counter
from dataclasses import dataclass, field
import re
from typing import Any

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.uk_legislation.phase_discipline import (
    UK_PHASE_AFFECTING_SOURCE_EXTRACTION,
    UK_PHASE_EFFECT_METADATA_FRONTEND,
    UK_PHASE_SOURCE_PATHOLOGY_MANUAL_FRONTIER,
)

from lxml import etree as ET

from lawvm.core.xml_parse import parse_corpus_xml

_SI_CLASSES = frozenset({"uksi", "ssi", "wsi", "nisr", "ukci", "ukmo"})
_WS_RE = compile_classifier_regex(r"\s+", classifier_id="uk_legislation.si_source_semantics.ws_re", enable_prefilter=False)
_VIRES_RE = compile_classifier_regex(
    r"\b(?:in\s+exercise\s+of|powers?\s+conferred|having\s+consulted|designated\s+for\s+the\s+purposes)\b",
    re.I,
    classifier_id="uk_legislation.si_source_semantics.vires_re",
    enable_prefilter=True,
)
_BODY_COMMENCEMENT_RE = compile_classifier_regex(
    r"\b(?:commencement|comes?\s+into\s+force|coming\s+into\s+force|shall\s+come\s+into\s+force)\b",
    re.I,
    classifier_id="uk_legislation.si_source_semantics.body_commencement_re",
    enable_prefilter=True,
)
_COMMENCEMENT_FORCE_RE = compile_classifier_regex(r"\b(?:comes?|shall\s+come)\s+into\s+force\b", re.I, classifier_id="uk_legislation.si_source_semantics.commencement_force_re", enable_prefilter=True)
_COMMENCEMENT_OPERATION_RE = compile_classifier_regex(r"\b(?:comes?|shall\s+come)\s+into\s+operation\b", re.I, classifier_id="uk_legislation.si_source_semantics.commencement_operation_re", enable_prefilter=True)
_COMMENCEMENT_CALENDAR_DATE_RE = compile_classifier_regex(
    r"\b\d{1,2}(?:st|nd|rd|th)?\s+"
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+\d{4}\b",
    re.I,
    classifier_id="uk_legislation.si_source_semantics.commencement_calendar_date_re",
    enable_prefilter=True,
)
_EXTENT_RE = compile_classifier_regex(r"\b(?:extends?\s+to|does\s+not\s+extend\s+to|extent)\b", re.I, classifier_id="uk_legislation.si_source_semantics.extent_re", enable_prefilter=True)
_REVOCATION_RE = compile_classifier_regex(r"\b(?:revokes?|revoked|revocation|ceases?\s+to\s+have\s+effect|lapses?)\b", re.I, classifier_id="uk_legislation.si_source_semantics.revocation_re", enable_prefilter=True)
_CORRECTION_RE = compile_classifier_regex(r"\b(?:correction\s+slips?|reprints?|reprinted)\b", re.I, classifier_id="uk_legislation.si_source_semantics.correction_re", enable_prefilter=True)
_TEMPORAL_EFFECT_RE = compile_classifier_regex(
    r"\b(?:appointed\s+day|days?\s+appointed|day\s+appointed|specified\s+day|day\s+specified|"
    r"on\s+or\s+after|beginning\s+on\s+the\s+day\s+immediately\s+following|"
    r"shall\s+continue\s+in\s+force|day\s+after\s+the\s+day\s+on\s+which\s+it\s+is\s+made)\b",
    re.I,
    classifier_id="uk_si_temporal_effect_clause",
)
_AMENDMENT_PAYLOAD_ANCESTORS = frozenset({"BlockAmendment", "InlineAmendment"})
_VIRES_MARKERS = (
    ("exercise_of_powers", ("in exercise of",)),
    ("powers_conferred", ("power conferred", "powers conferred")),
    ("consultation", ("having consulted", "after consultation", "consulted with")),
    ("designation", ("designated for the purposes",)),
    ("approval", ("with the approval", "approved by")),
)
_REVOCATION_LAPSE_MARKERS = (
    ("revocation", ("revoke", "revoked", "revokes", "revocation")),
    ("cessation", ("cease to have effect", "ceases to have effect")),
    ("lapse", ("lapse", "lapses")),
)
_CORRECTION_MARKERS = (
    ("correction_slip", ("correction slip", "correction slips")),
    ("reprint", ("reprint", "reprinted", "reprints")),
)
_TEMPORAL_EFFECT_MARKERS = (
    ("appointed_day", ("appointed day", "day appointed", "days appointed")),
    ("specified_day", ("specified day", "day specified")),
    ("relative_to_made_day", ("day after the day on which it is made",)),
    ("on_or_after_date", ("on or after",)),
    (
        "continuation_period",
        ("shall continue in force", "beginning on the day immediately following"),
    ),
)
_GEOGRAPHIC_TERM_MARKERS = (
    ("northern_ireland", "northern ireland"),
    ("england", "england"),
    ("wales", "wales"),
    ("scotland", "scotland"),
    ("great_britain", "great britain"),
    ("united_kingdom", "united kingdom"),
    ("channel_islands", "channel islands"),
    ("isle_of_man", "isle of man"),
)
_EXPECTED_BODY_UNIT_BY_MINOR_TYPE = {
    "order": "article",
    "regulation": "regulation",
    "rule": "rule",
}
_SI_EFFECT_METADATA_FAMILIES = frozenset(
    {
        "si_application_clause_surface",
        "si_body_commencement_clause_surface",
        "si_commencement_default_surface",
        "si_commencement_surface",
        "si_extent_clause_surface",
        "si_revocation_lapse_surface",
        "si_temporal_effect_clause_surface",
    }
)
_SI_SOURCE_EXTRACTION_FAMILIES = frozenset(
    {
        "si_correction_slip_surface",
        "si_source_parse_error",
        "si_structure_vocabulary",
        "si_vires_recital_surface",
    }
)

@dataclass(frozen=True)
class UKSISourceSemanticsRecord:
    """One diagnostic source-surface record for an SI-like document."""

    family: str
    statute_id: str
    rule_id: str
    source_path: str = ""
    source_semantics_status: str = "record"
    text_preview: str = ""
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "family": self.family,
            "statute_id": self.statute_id,
            "rule_id": self.rule_id,
            "source_semantics_status": self.source_semantics_status,
        }
        if self.source_path:
            row["source_path"] = self.source_path
        if self.text_preview:
            row["text_preview"] = self.text_preview
        row.update(self.detail)
        row.setdefault("owner_phase", _owner_phase_for_si_semantics_family(self.family))
        return row


def _owner_phase_for_si_semantics_family(family: str) -> str:
    """Return the UK compiler phase that owns an SI semantics inventory family."""
    family_text = str(family or "")
    if family_text in _SI_EFFECT_METADATA_FAMILIES:
        return UK_PHASE_EFFECT_METADATA_FRONTEND
    if family_text in _SI_SOURCE_EXTRACTION_FAMILIES:
        return UK_PHASE_AFFECTING_SOURCE_EXTRACTION
    return UK_PHASE_SOURCE_PATHOLOGY_MANUAL_FRONTIER


def is_uk_si_document_id(statute_id: str) -> bool:
    return str(statute_id or "").split("/", 1)[0] in _SI_CLASSES


def scan_si_source_semantics_bytes(
    statute_id: str,
    xml_bytes: bytes,
    *,
    source_path: str = "",
) -> tuple[UKSISourceSemanticsRecord, ...]:
    """Return diagnostic records for one SI XML source blob."""
    try:
        root = parse_corpus_xml(xml_bytes)
    except ET.ParseError as exc:
        return (
            UKSISourceSemanticsRecord(
                family="si_source_parse_error",
                statute_id=statute_id,
                rule_id="uk_si_source_xml_parse_error",
                source_path=source_path,
                source_semantics_status="blocking",
                detail={"exception_type": type(exc).__name__, "exception_message": str(exc)},
            ),
        )
    return scan_si_source_semantics_root(statute_id, root, source_path=source_path)


def scan_si_source_semantics_root(
    statute_id: str,
    root: ET._Element,
    *,
    source_path: str = "",
) -> tuple[UKSISourceSemanticsRecord, ...]:
    records: list[UKSISourceSemanticsRecord] = []
    records.append(_structure_record(statute_id, root, source_path=source_path))
    commencement = _commencement_record(statute_id, root, source_path=source_path)
    if commencement is not None:
        records.append(commencement)
    commencement_default = _commencement_default_record(
        statute_id,
        root,
        source_path=source_path,
    )
    if commencement_default is not None:
        records.append(commencement_default)
    vires = _vires_record(statute_id, root, source_path=source_path)
    if vires is not None:
        records.append(vires)
    records.extend(_body_clause_records(statute_id, root, source_path=source_path))
    correction = _correction_record(statute_id, root, source_path=source_path)
    if correction is not None:
        records.append(correction)
    return tuple(records)


def _structure_record(
    statute_id: str,
    root: ET._Element,
    *,
    source_path: str,
) -> UKSISourceSemanticsRecord:
    tag_counts = Counter(_local_name(el) for el in root.iter() if isinstance(el.tag, str))
    main_type = _first_text(root, "DocumentMainType")
    minor_type = _first_text(root, "DocumentMinorType")
    expected_body_unit = _expected_body_unit_kind(minor_type)
    category = _first_text(root, "DocumentCategory")
    number_of_provisions = str(root.get("NumberOfProvisions") or "")
    return UKSISourceSemanticsRecord(
        family="si_structure_vocabulary",
        statute_id=statute_id,
        rule_id="uk_si_structure_vocabulary_recorded",
        source_path=source_path,
        detail={
            "document_main_type": main_type,
            "document_minor_type": minor_type,
            "expected_body_unit_kind": expected_body_unit,
            "expected_body_unit_source": (
                "STATUTORY_INSTRUMENT_PRACTICE_5TH_ED_TABLE_A"
                if expected_body_unit
                else ""
            ),
            "document_category": category,
            "number_of_provisions": number_of_provisions,
            "has_secondary_prelims": tag_counts["SecondaryPrelims"] > 0,
            "has_enacting_text": tag_counts["EnactingText"] > 0,
            "has_signed_section": tag_counts["SignedSection"] > 0,
            "has_body": tag_counts["Body"] > 0,
            "has_schedules": tag_counts["Schedules"] > 0 or tag_counts["Schedule"] > 0,
            "has_explanatory_notes": tag_counts["ExplanatoryNotes"] > 0,
            "body_p1_count": tag_counts["P1"],
            "schedule_count": tag_counts["Schedule"],
        },
    )


def _commencement_record(
    statute_id: str,
    root: ET._Element,
    *,
    source_path: str,
) -> UKSISourceSemanticsRecord | None:
    coming_into_force = _elements(root, "ComingIntoForce")
    if not coming_into_force:
        return None
    dates: list[str] = []
    text_values: list[str] = []
    for el in coming_into_force:
        for date_el in el.iter():
            if not isinstance(date_el.tag, str):
                continue
            date_value = str(date_el.get("Date") or "")
            if date_value and date_value not in dates:
                dates.append(date_value)
        text = _text(el)
        if text and text not in text_values:
            text_values.append(text)
    status = "single_date" if len(dates) == 1 else "multiple_or_textual"
    if not dates:
        status = "textual_or_missing_date"
    return UKSISourceSemanticsRecord(
        family="si_commencement_surface",
        statute_id=statute_id,
        rule_id="uk_si_commencement_surface_recorded",
        source_path=source_path,
        source_semantics_status=status,
        text_preview=_preview(" | ".join(text_values)),
        detail={
            "coming_into_force_element_count": len(coming_into_force),
            "coming_into_force_dates": tuple(dates),
            "coming_into_force_text_count": len(text_values),
        },
    )


def _commencement_default_record(
    statute_id: str,
    root: ET._Element,
    *,
    source_path: str,
) -> UKSISourceSemanticsRecord | None:
    if _elements(root, "ComingIntoForce"):
        return None
    made_dates = _made_dates(root)
    commencement_clause_counts = _body_clause_counts_by_role(
        root,
        family="si_body_commencement_clause_surface",
    )
    temporal_effect_clause_counts = _body_clause_counts_by_role(
        root,
        family="si_temporal_effect_clause_surface",
    )
    body_commencement_clause_count = commencement_clause_counts["instrument_body_provision"]
    body_temporal_effect_clause_count = temporal_effect_clause_counts[
        "instrument_body_provision"
    ]
    status = "single_made_date" if len(made_dates) == 1 else "missing_made_date"
    if len(made_dates) > 1:
        status = "multiple_made_dates"
    adjudication_hint = ""
    if len(made_dates) == 1 and body_commencement_clause_count:
        adjudication_hint = "body_commencement_clause_needs_adjudication"
    elif len(made_dates) == 1 and body_temporal_effect_clause_count:
        adjudication_hint = "body_temporal_effect_clause_needs_adjudication"
    elif len(made_dates) == 1:
        adjudication_hint = "no_body_commencement_or_temporal_clause_seen"
    return UKSISourceSemanticsRecord(
        family="si_commencement_default_surface",
        statute_id=statute_id,
        rule_id="uk_si_commencement_default_surface_recorded",
        source_path=source_path,
        source_semantics_status=status,
        detail={
            "made_dates": made_dates,
            "made_date_count": len(made_dates),
            "body_commencement_clause_count": body_commencement_clause_count,
            "body_temporal_effect_clause_count": body_temporal_effect_clause_count,
            "payload_carried_commencement_clause_count": commencement_clause_counts[
                "amendment_payload_provision"
            ],
            "payload_carried_temporal_effect_clause_count": temporal_effect_clause_counts[
                "amendment_payload_provision"
            ],
            "commencement_default_candidate": len(made_dates) == 1,
            "commencement_default_adjudication_hint": adjudication_hint,
            "commencement_default_source": (
                "STATUTORY_INSTRUMENT_PRACTICE_5TH_ED_3_12"
                if len(made_dates) == 1
                else ""
            ),
        },
    )


def _vires_record(
    statute_id: str,
    root: ET._Element,
    *,
    source_path: str,
) -> UKSISourceSemanticsRecord | None:
    el = _first_element(root, "EnactingText")
    if el is None:
        return None
    text = _text(el)
    if not text:
        return None
    return UKSISourceSemanticsRecord(
        family="si_vires_recital_surface",
        statute_id=statute_id,
        rule_id="uk_si_vires_recital_surface_recorded",
        source_path=source_path,
        source_semantics_status="matched" if _VIRES_RE.search(text) else "present_unclassified",
        text_preview=_preview(text),
        detail={
            "citation_count": sum(1 for child in el.iter() if _local_name(child) == "Citation"),
            "citation_texts": _bounded_child_texts(el, "Citation"),
            "has_vires_phrase": bool(_VIRES_RE.search(text)),
            "vires_markers": _vires_markers(text),
        },
    )


def _body_clause_records(
    statute_id: str,
    root: ET._Element,
    *,
    source_path: str,
) -> tuple[UKSISourceSemanticsRecord, ...]:
    body = _first_element(root, "Body")
    if body is None:
        return ()
    records: list[UKSISourceSemanticsRecord] = []
    for p1, text, families in _body_clauses_with_families(body):
        label = _own_number(p1)
        title = _own_title(p1)
        source_role = _body_clause_source_role(p1)
        status = "payload_carried" if source_role == "amendment_payload_provision" else "record"
        family_names = frozenset(family for family, _rule_id in families)
        geographic_terms = _geographic_terms(text)
        relation = _extent_application_relation(family_names)
        revocation_lapse_kinds = _revocation_lapse_kinds(text)
        commencement_clause_kinds = _commencement_clause_kinds(text)
        temporal_effect_clause_kinds = _temporal_effect_clause_kinds(text)
        for family, rule_id in families:
            records.append(
                UKSISourceSemanticsRecord(
                    family=family,
                    statute_id=statute_id,
                    rule_id=rule_id,
                    source_path=source_path,
                    source_semantics_status=status,
                    text_preview=_preview(text),
                    detail={
                        "provision_label": label,
                        "provision_title": title,
                        "source_role": source_role,
                        "geographic_terms": geographic_terms,
                        "extent_application_relation": relation,
                        "revocation_lapse_kinds": revocation_lapse_kinds,
                        "commencement_clause_kinds": commencement_clause_kinds,
                        "temporal_effect_clause_kinds": temporal_effect_clause_kinds,
                    },
                )
            )
    return tuple(records)


def _expected_body_unit_kind(document_minor_type: str) -> str:
    return _EXPECTED_BODY_UNIT_BY_MINOR_TYPE.get(str(document_minor_type or "").lower(), "")


def _body_clauses_with_families(
    root: ET._Element,
    family_filter: set[str] | None = None,
) -> tuple[tuple[ET._Element, str, tuple[tuple[str, str], ...]], ...]:
    records: list[tuple[ET._Element, str, tuple[tuple[str, str], ...]]] = []
    for p1 in _elements(root, "P1"):
        text = _text(p1)
        if not text:
            continue
        families = _body_clause_families(text)
        if family_filter is not None:
            families = tuple(item for item in families if item[0] in family_filter)
        if not families:
            continue
        records.append((p1, text, families))
    return tuple(records)


def _body_clause_families(text: str) -> tuple[tuple[str, str], ...]:
    out: list[tuple[str, str]] = []
    if _BODY_COMMENCEMENT_RE.search(text):
        out.append(("si_body_commencement_clause_surface", "uk_si_body_commencement_clause_surface_recorded"))
    if _EXTENT_RE.search(text):
        out.append(("si_extent_clause_surface", "uk_si_extent_clause_surface_recorded"))
    if _is_application_clause(text):
        out.append(("si_application_clause_surface", "uk_si_application_clause_surface_recorded"))
    if _REVOCATION_RE.search(text):
        out.append(("si_revocation_lapse_surface", "uk_si_revocation_lapse_surface_recorded"))
    if _TEMPORAL_EFFECT_RE.search(text):
        out.append(("si_temporal_effect_clause_surface", "uk_si_temporal_effect_clause_surface_recorded"))
    return tuple(out)


def _commencement_clause_kinds(text: str) -> tuple[str, ...]:
    normalized = str(text or "").lower()
    kinds: list[str] = []
    if _COMMENCEMENT_FORCE_RE.search(text):
        kinds.append("operative_comes_into_force")
    if _COMMENCEMENT_OPERATION_RE.search(text):
        kinds.append("operative_comes_into_operation")
    if "may be cited as" in normalized and "commencement" in normalized:
        kinds.append("citation_commencement_title")
    if _COMMENCEMENT_CALENDAR_DATE_RE.search(text):
        kinds.append("calendar_date_text")
    if "day after" in normalized and "made" in normalized:
        kinds.append("relative_to_made_day")
    if "appointed day" in normalized or "days appointed" in normalized:
        kinds.append("appointed_day_text")
    if "commencement" in normalized:
        kinds.append("generic_commencement_word")
    return tuple(kinds)


def _temporal_effect_clause_kinds(text: str) -> tuple[str, ...]:
    normalized = str(text or "").lower()
    kinds = [
        label
        for label, markers in _TEMPORAL_EFFECT_MARKERS
        if any(marker in normalized for marker in markers)
    ]
    if kinds and _COMMENCEMENT_CALENDAR_DATE_RE.search(text):
        kinds.append("calendar_date_text")
    return tuple(kinds)


def _is_application_clause(text: str) -> bool:
    normalized = _WS_RE.sub(" ", str(text or "").strip().lower())
    if "appl" not in normalized:
        return False
    if "does not apply" in normalized or "do not apply" in normalized:
        return True
    subjects = (
        "these regulations",
        "this regulation",
        "this order",
        "the order",
        "these rules",
        "this rule",
        "this article",
        "the article",
    )
    for subject in subjects:
        if f"application of {subject}" in normalized:
            return True
        if f"{subject} apply" in normalized or f"{subject} applies" in normalized:
            return True
    for verb in ("apply", "applies"):
        for bridge in ("to", "only to", "in relation to", "only in relation to"):
            if f"{verb} {bridge}" in normalized:
                return True
    return False


def _body_clause_counts_by_role(root: ET._Element, *, family: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    for p1, _text_value, _families in _body_clauses_with_families(root, {family}):
        counts[_body_clause_source_role(p1)] += 1
    return counts


def _correction_record(
    statute_id: str,
    root: ET._Element,
    *,
    source_path: str,
) -> UKSISourceSemanticsRecord | None:
    matches = _correction_matches(root)
    if not matches:
        return None
    marker_kinds: list[str] = []
    for match in matches:
        for kind in match["marker_kinds"]:
            if kind not in marker_kinds:
                marker_kinds.append(kind)
    return UKSISourceSemanticsRecord(
        family="si_correction_slip_surface",
        statute_id=statute_id,
        rule_id="uk_si_correction_slip_surface_recorded",
        source_path=source_path,
        text_preview=matches[0]["text_preview"],
        detail={
            "correction_marker_kinds": tuple(marker_kinds),
            "correction_match_count": len(matches),
            "correction_contexts": tuple(matches[:12]),
        },
    )


def _elements(root: ET._Element, local_name: str) -> tuple[ET._Element, ...]:
    return tuple(el for el in root.iter() if _local_name(el) == local_name)


def _first_element(root: ET._Element, local_name: str) -> ET._Element | None:
    for el in root.iter():
        if _local_name(el) == local_name:
            return el
    return None


def _first_text(root: ET._Element, local_name: str) -> str:
    el = _first_element(root, local_name)
    if el is None:
        return ""
    text = _text(el)
    if text:
        return text
    return str(el.get("Value") or "")


def _made_dates(root: ET._Element) -> tuple[str, ...]:
    dates: list[str] = []
    for el in _elements(root, "Made"):
        date = str(el.get("Date") or "").strip()
        if date and date not in dates:
            dates.append(date)
    return tuple(dates)


def _own_number(el: ET._Element) -> str:
    for child in el:
        if _local_name(child) in {"Pnumber", "Number"}:
            return _text(child)
    return ""


def _own_title(el: ET._Element) -> str:
    for child in el:
        if _local_name(child) == "Title":
            return _text(child)
    return ""


def _body_clause_source_role(el: ET._Element) -> str:
    for ancestor in el.iterancestors():
        if _local_name(ancestor) in _AMENDMENT_PAYLOAD_ANCESTORS:
            return "amendment_payload_provision"
    return "instrument_body_provision"


def _geographic_terms(text: str) -> tuple[str, ...]:
    normalized = str(text or "").lower()
    return tuple(label for label, marker in _GEOGRAPHIC_TERM_MARKERS if marker in normalized)


def _extent_application_relation(family_names: frozenset[str]) -> str:
    has_extent = "si_extent_clause_surface" in family_names
    has_application = "si_application_clause_surface" in family_names
    if has_extent and has_application:
        return "combined_extent_and_application"
    if has_extent:
        return "extent_only"
    if has_application:
        return "application_only"
    return "not_extent_or_application"


def _revocation_lapse_kinds(text: str) -> tuple[str, ...]:
    normalized = str(text or "").lower()
    return tuple(
        label
        for label, markers in _REVOCATION_LAPSE_MARKERS
        if any(marker in normalized for marker in markers)
    )


def _vires_markers(text: str) -> tuple[str, ...]:
    normalized = str(text or "").lower()
    return tuple(
        label
        for label, markers in _VIRES_MARKERS
        if any(marker in normalized for marker in markers)
    )


def _correction_matches(root: ET._Element) -> tuple[dict[str, Any], ...]:
    matches: list[dict[str, Any]] = []
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        fields: list[tuple[str, str]] = []
        if el.text and _CORRECTION_RE.search(el.text):
            fields.append(("text", el.text))
        if el.tail and _CORRECTION_RE.search(el.tail):
            fields.append(("tail", el.tail))
        for key, value in el.attrib.items():
            if _CORRECTION_RE.search(value):
                fields.append((f"attr:{ET.QName(key).localname}", value))
        for source_field, text in fields:
            matches.append(
                {
                    "source_tag": _local_name(el),
                    "source_field": source_field,
                    "source_path_hint": _element_path_hint(el),
                    "marker_kinds": _correction_marker_kinds(text),
                    "text_preview": _preview(text),
                }
            )
    return tuple(matches)


def _correction_marker_kinds(text: str) -> tuple[str, ...]:
    normalized = str(text or "").lower()
    return tuple(
        label
        for label, markers in _CORRECTION_MARKERS
        if any(marker in normalized for marker in markers)
    )


def _element_path_hint(el: ET._Element, *, limit: int = 8) -> str:
    names: list[str] = []
    current = el
    while current is not None and len(names) < limit:
        if isinstance(current.tag, str):
            names.append(_local_name(current))
        current = current.getparent()
    return ">".join(reversed(names))


def _bounded_child_texts(el: ET._Element, local_name: str, *, limit: int = 12) -> tuple[str, ...]:
    texts: list[str] = []
    for child in el.iter():
        if _local_name(child) != local_name:
            continue
        text = _preview(_text(child), limit=160)
        if text and text not in texts:
            texts.append(text)
        if len(texts) >= limit:
            break
    return tuple(texts)


def _text(el: ET._Element) -> str:
    return _WS_RE.sub(" ", " ".join(str(part) for part in el.itertext() if part)).strip()


def _preview(text: str, *, limit: int = 240) -> str:
    normalized = _WS_RE.sub(" ", str(text or "").strip())
    if len(normalized) <= limit:
        return normalized
    return normalized[: limit - 3] + "..."


def _local_name(el: ET._Element) -> str:
    if not isinstance(el.tag, str):
        return ""
    return ET.QName(el).localname
