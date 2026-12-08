"""Pure Riigi Teataja XML metadata extraction and typed carriers.

Semantic-owned helpers for parsing RT act XML bytes. HTTP/archive I/O lives in
:mod:`lawvm.estonia.fetch`; semantic modules import this module instead.
"""
import re
from dataclasses import dataclass, field
from xml.etree.ElementTree import Element

from lxml import etree

from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.frozen_values import FrozenDiagnosticValue, require_frozen_diagnostic_mapping
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence
from lawvm.core.xml_parse import parse_corpus_xml

_NS_BASE = "tyviseadus_1_10.02.2010"
_NS_AMEND = "muutmisseadus_1_10.02.2010"
RT_API_ACT_NAMESPACE = "Juurakt"


@dataclass(frozen=True, slots=True)
class RTExternalAttachment:
    """An RT file reference; the XML does not include its contents."""

    attachment_id: str
    filename: str
    format: str


class RTExternalAttachmentsUnavailable(ValueError):
    """The XML does not establish a complete source for replay or comparison."""

    def __init__(self, source: str, attachments: tuple[RTExternalAttachment, ...]) -> None:
        self.attachments = attachments
        files = ", ".join(f"{a.filename or '(unnamed)'} [id={a.attachment_id or 'unknown'}]" for a in attachments)
        super().__init__(f"ee_rt_external_attachments_unverified: {source}: {files}")


def require_rt_embedded_attachments(root: etree._Element | Element[str], source: str) -> None:
    """Withhold replay when the observed API XML points to unverified external files."""
    if root.tag != f"{{{RT_API_ACT_NAMESPACE}}}oigusakt":
        return
    attachments = tuple(
        RTExternalAttachment(
            node.get("id", ""), node.get("failNimi", ""), node.get("failVorming", ""),
        )
        for node in root.iter(f"{{{RT_API_ACT_NAMESPACE}}}fail")
        if not (node.text or "").strip()
    )
    if attachments:
        raise RTExternalAttachmentsUnavailable(source, attachments)

_RIIGIKOGU_TERM_START_DATES = {
    "XIII": "2015-03-24",
}


@dataclass
class AmendmentRef:
    """One muutmismarge entry: an act that amended the base statute."""

    aktViide: str
    passed: str
    joustumine: str


@dataclass
class RedactionInfo:
    """One consolidated redaction from /akti_redaktsioonid.xml?grupiId=N."""

    aktViide: str
    title: str
    effective: str


@dataclass(frozen=True)
class RedactionsFeedDiagnostic:
    """Typed acquisition diagnostic for the RT consolidated-redactions feed."""

    rule_id: str
    family: str
    phase: str
    reason: str
    grupi_id: str
    url: str
    exception_type: str
    blocking: bool = True
    strict_disposition: str = "block"
    quirks_disposition: QuirksDisposition = QuirksDisposition.RECORD

    def source_lane_selection_evidence(self) -> SourceLaneSelectionEvidence:
        """Build redactions-feed source-lane selection as the typed carrier.

        Projection to diagnostic/JSON detail is the caller's job at the
        ``as_detail`` nest — this method does not flatten the typed evidence.
        """

        return SourceLaneSelectionEvidence(
            rule_id=self.rule_id,
            phase=self.phase,
            reason=self.reason,
            selected_lane="no_source_lane_selected_fetch_failed",
            selected_locator="",
            attempts=(
                SourceLaneAttempt(
                    lane="riigi_teataja_redactions_feed",
                    locator=self.url,
                    lane_attempt_status="fetch_failed",
                ),
            ),
            blocking=self.blocking,
            strict_disposition=self.strict_disposition,
            quirks_disposition=self.quirks_disposition,
        )

    def as_detail(self) -> dict[str, FrozenDiagnosticValue]:
        return diagnostic_detail(
            rule_id=self.rule_id,
            family=self.family,
            phase=self.phase,
            reason=self.reason,
            blocking=self.blocking,
            strict_disposition=self.strict_disposition,
            quirks_disposition=self.quirks_disposition,
            grupi_id=self.grupi_id,
            url=self.url,
            exception_type=self.exception_type,
            source_lane_selection=(
                self.source_lane_selection_evidence().to_diagnostic_detail()
            ),
        )


@dataclass(frozen=True)
class RTXmlMetadataDiagnostic:
    """Typed acquisition/extraction diagnostic for RT act XML metadata."""

    rule_id: str
    family: str
    phase: str
    reason: str
    extractor: str
    exception_type: str = ""
    element_name: str = ""
    detail: dict[str, object] = field(default_factory=dict)
    blocking: bool = True
    strict_disposition: str = "block"
    quirks_disposition: QuirksDisposition = QuirksDisposition.RECORD

    def as_detail(self) -> dict[str, FrozenDiagnosticValue]:
        payload = dict(
            diagnostic_detail(
                rule_id=self.rule_id,
                family=self.family,
                phase=self.phase,
                reason=self.reason,
                blocking=self.blocking,
                strict_disposition=self.strict_disposition,
                quirks_disposition=self.quirks_disposition,
                extractor=self.extractor,
                exception_type=self.exception_type,
                element_name=self.element_name,
            )
        )
        payload["detail"] = require_frozen_diagnostic_mapping(
            self.detail, path="RTXmlMetadataDiagnostic.detail"
        )
        return payload


def rt_group_id(value: str) -> str:
    """Validate the numeric identifier used by the Riigi Teataja redactions feed."""
    if not value.isascii() or not value.isdecimal():
        raise ValueError("expected a Riigi Teataja group ID containing only digits")
    return value


def normalize_aktviide(raw: str) -> str:
    """Normalize aktViide to a plain numeric ID."""
    raw = raw.strip()
    if "riigiteataja.ee/akt/" in raw:
        return raw.split("/akt/")[-1].strip("/").strip()
    return raw


def _parse_date(s: str | None) -> str:
    if not s:
        return ""
    s = re.sub(r"[+\-]\d{2}:\d{2}$", "", s.strip())
    return s[:10]


def _dd_mm_yyyy_to_iso(s: str) -> str:
    m = re.match(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s.strip())
    if m:
        return f"{m.group(3)}-{m.group(2).zfill(2)}-{m.group(1).zfill(2)}"
    return ""


def _record_rt_xml_metadata_diagnostic(
    diagnostics_out: list[RTXmlMetadataDiagnostic] | None,
    *,
    rule_id: str,
    reason: str,
    extractor: str,
    exception_type: str = "",
    element_name: str = "",
    phase: str = "extraction",
    detail: dict[str, object] | None = None,
) -> None:
    if diagnostics_out is None:
        return
    diagnostics_out.append(
        RTXmlMetadataDiagnostic(
            rule_id=rule_id,
            family="source_pathology",
            phase=phase,
            reason=reason,
            extractor=extractor,
            exception_type=exception_type,
            element_name=element_name,
            detail=detail or {},
        )
    )


def _partial_commencement_dates(muutm: etree._Element) -> list[str]:
    """Extract explicit delayed partial-effect slices from muutmismarge metadata."""
    note_text = "".join(str(text) for text in muutm.itertext()).replace("\xa0", " ")
    note_text = re.sub(r"\s+", " ", note_text).strip()
    dates: list[str] = []
    # The two alternatives start ``osaliselt <digit>`` and ``osaliselt Riigikogu``
    # and neither match text contains the other's start, so one pass finds
    # exactly the matches two passes would. ``dates`` is consumed order-
    # insensitively (``extract_amendment_refs`` sorts by effective date).
    for match in re.finditer(
        r"\bosaliselt\s+(?:"
        r"(?P<dates>(?:\d{1,2}\.\d{1,2}\.\d{4})(?:\s*(?:,|ja)\s*\d{1,2}\.\d{1,2}\.\d{4})*)"
        r"|Riigikogu\s+(?P<term>[IVXLCDM]+)\s+koosseisu\s+volituste\s+algusest"
        r")\b",
        note_text,
        flags=re.IGNORECASE,
    ):
        if match.group("dates") is not None:
            for raw_date in re.findall(r"\d{1,2}\.\d{1,2}\.\d{4}", match.group("dates")):
                iso_date = _dd_mm_yyyy_to_iso(raw_date)
                if iso_date and iso_date not in dates:
                    dates.append(iso_date)
        else:
            iso_date = _RIIGIKOGU_TERM_START_DATES.get(match.group("term").upper(), "")
            if iso_date and iso_date not in dates:
                dates.append(iso_date)
    return dates


def extract_grupi_id(
    xml_bytes: bytes,
    diagnostics_out: list[RTXmlMetadataDiagnostic] | None = None,
) -> str | None:
    """Extract terviktekstiGrupiID from act XML."""
    try:
        root = parse_corpus_xml(xml_bytes)
    except etree.XMLSyntaxError:
        _record_rt_xml_metadata_diagnostic(
            diagnostics_out,
            rule_id="ee_rt_xml_metadata_parse_failed",
            reason="RT act XML could not be parsed while extracting terviktekstiGrupiID",
            extractor="extract_grupi_id",
            exception_type="ParseError",
        )
        return None
    for el in root.iter():
        tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag
        if tag == "terviktekstiGrupiID" and el.text:
            return el.text.strip()
    return None


def extract_effective_date(
    xml_bytes: bytes,
    diagnostics_out: list[RTXmlMetadataDiagnostic] | None = None,
) -> str:
    """Extract the effective date (kehtivuseAlgus) from act XML."""
    try:
        root = parse_corpus_xml(xml_bytes)
    except etree.XMLSyntaxError:
        _record_rt_xml_metadata_diagnostic(
            diagnostics_out,
            rule_id="ee_rt_xml_metadata_parse_failed",
            reason="RT act XML could not be parsed while extracting kehtivuseAlgus",
            extractor="extract_effective_date",
            exception_type="ParseError",
        )
        return ""
    for el in root.iter():
        tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag
        if tag == "kehtivuseAlgus" and el.text:
            return _parse_date(el.text)
    return ""


def extract_tekstiliik(
    xml_bytes: bytes,
    diagnostics_out: list[RTXmlMetadataDiagnostic] | None = None,
) -> str:
    """Return tekstiliik value: 'terviktekst', 'algtekst', etc."""
    try:
        root = parse_corpus_xml(xml_bytes)
    except etree.XMLSyntaxError:
        _record_rt_xml_metadata_diagnostic(
            diagnostics_out,
            rule_id="ee_rt_xml_metadata_parse_failed",
            reason="RT act XML could not be parsed while extracting tekstiliik",
            extractor="extract_tekstiliik",
            exception_type="ParseError",
        )
        return ""
    for el in root.iter():
        tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag
        if tag == "tekstiliik" and el.text:
            return el.text.strip()
    return ""


def extract_rt_pub_ref(
    xml_bytes: bytes,
    diagnostics_out: list[RTXmlMetadataDiagnostic] | None = None,
) -> str:
    """Extract the RT publication reference string from act XML metadata."""
    try:
        root = parse_corpus_xml(xml_bytes)
    except etree.XMLSyntaxError:
        _record_rt_xml_metadata_diagnostic(
            diagnostics_out,
            rule_id="ee_rt_xml_metadata_parse_failed",
            reason="RT act XML could not be parsed while extracting RT publication reference",
            extractor="extract_rt_pub_ref",
            exception_type="ParseError",
        )
        return ""
    osa = aasta = nr = art = ""
    for el in root.iter():
        tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag
        if tag == "RTosa" and not osa:
            osa = (el.text or "").strip()
        elif tag == "RTaasta" and not aasta:
            aasta = (el.text or "").strip()
        elif tag == "RTnr" and not nr:
            nr = (el.text or "").strip()
        elif tag == "RTartikkel" and not art:
            art = (el.text or "").strip()
    if aasta and nr and art:
        prefix = f"RT {osa}" if osa else "RT"
        return f"{prefix} {aasta}, {nr}, {art}"
    return ""


def extract_amendment_refs(
    xml_bytes: bytes,
    diagnostics_out: list[RTXmlMetadataDiagnostic] | None = None,
) -> list[AmendmentRef]:
    """Extract all muutmismarge entries from an RT act XML."""
    try:
        root = parse_corpus_xml(xml_bytes)
    except etree.XMLSyntaxError:
        _record_rt_xml_metadata_diagnostic(
            diagnostics_out,
            rule_id="ee_rt_xml_metadata_parse_failed",
            reason="RT act XML could not be parsed while extracting muutmismarge amendment references",
            extractor="extract_amendment_refs",
            exception_type="ParseError",
        )
        return []

    ns = root.tag.split("}")[0].strip("{") if root.tag.startswith("{") else _NS_BASE

    refs: list[AmendmentRef] = []
    for muutm in root.findall(f"{{{ns}}}muutmismarge"):
        kuup_el = muutm.find(f"{{{ns}}}aktikuupaev")
        passed = _parse_date(kuup_el.text) if kuup_el is not None else ""

        joust_el = muutm.find(f"{{{ns}}}joustumine")
        joust = _parse_date(joust_el.text) if joust_el is not None else ""

        avmark = muutm.find(f"{{{ns}}}avaldamismarge")
        if avmark is None:
            _record_rt_xml_metadata_diagnostic(
                diagnostics_out,
                rule_id="ee_rt_xml_muutmismarge_missing_avaldamismarge",
                reason="RT muutmismarge entry was skipped because avaldamismarge was missing",
                extractor="extract_amendment_refs",
                element_name="avaldamismarge",
            )
            continue
        avi_el = avmark.find(f"{{{ns}}}aktViide")
        if avi_el is None or not avi_el.text:
            _record_rt_xml_metadata_diagnostic(
                diagnostics_out,
                rule_id="ee_rt_xml_muutmismarge_missing_aktviide",
                reason="RT muutmismarge entry was skipped because aktViide was missing or empty",
                extractor="extract_amendment_refs",
                element_name="aktViide",
            )
            continue

        aid = normalize_aktviide(avi_el.text.strip())
        if not aid:
            _record_rt_xml_metadata_diagnostic(
                diagnostics_out,
                rule_id="ee_rt_xml_muutmismarge_empty_normalized_aktviide",
                reason="RT muutmismarge entry was skipped because normalized aktViide was empty",
                extractor="extract_amendment_refs",
                element_name="aktViide",
            )
            continue

        effective_dates = [joust or passed]
        for extra_date in _partial_commencement_dates(muutm):
            if extra_date not in effective_dates:
                effective_dates.append(extra_date)

        for effective_date in effective_dates:
            refs.append(
                AmendmentRef(
                    aktViide=aid,
                    passed=passed,
                    joustumine=effective_date,
                )
            )

    refs.sort(key=lambda r: r.joustumine)
    return refs
