"""Hardened lxml parser config for untrusted corpus XML.

Purpose:
    Corpus XML parsing shares one hardened configuration for complete trees and
    application-owned event targets. The defaults lxml ships with are partially
    safe:

      * ``no_network=True``  — already safe (no external DTD fetch).
      * ``huge_tree=False``  — already safe (retains the default libxml limits).
      * ``resolve_entities=True``  — UNSAFE for untrusted input.  Internal-entity
        expansion (the billion-laughs family) is only partially mitigated by
        lxml's 10 MB expansion cap; turning off entity resolution closes the
        class entirely rather than relying on the cap.  DOCTYPE / external-entity
        vectors collapse to ``load_dtd=False`` + ``dtd_validation=False``.

    The hardened config therefore sets:

      * ``resolve_entities=False``
      * ``no_network=True``
      * ``huge_tree=False``
      * ``load_dtd=False``
      * ``dtd_validation=False``
      * ``recover`` — caller-opted; default False so malformed XML fails loud
        (AGENTS.md §1.10).  ``recover=True`` is only for known-broken sources.

Reference: AGENTS.md §1.10 (no broad exception swallowing; fail loud),
§2.6 (rule of three — the same hardened-config shape landed at 30 sites).
Used by: every frontend corpus / oracle / amendment / HE / finlex / norway
source-XML parse site (see ``tests/test_corpus_xml_parser_ratchet.py`` for the
monotone ratchet that forbids new raw ``etree.fromstring`` calls without a
``parser=`` keyword in frontend modules).
"""
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, cast, final

from lxml import etree

__all__ = [
    "CorpusXmlRecoveryMode",
    "RecoveredCorpusMarkup",
    "parse_corpus_xml",
    "parse_corpus_xml_target",
    "parse_recovering_lovdata_markup",
]


class CorpusXmlRecoveryMode(StrEnum):
    """How permissive parsing recovered Norway Lovdata markup."""

    RECOVERING_XML = "recovering_xml"
    """Hardened ``parse_corpus_xml(recover=True)`` best-effort XML tree."""
    RECOVERING_HTML = "recovering_html"
    """``HTMLParser(recover=True)`` fallback after XML recovery failed."""


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RecoveredCorpusMarkup:
    """Boundary result for known-broken Lovdata HTML/XML ingestion.

    Nonclaims: ``recovery_mode`` records permissive parsing; it does not
    certify well-formedness or admit clean replay authority.
    """

    root: etree._Element
    recovery_mode: CorpusXmlRecoveryMode

    def admits_clean_semantic_input(self) -> bool:
        """Permissive recovery never mints clean semantic input."""
        return False


class _CorpusXmlTarget[Result](Protocol):
    def start(self, tag: str | bytes, attrib: dict[str | bytes, str | bytes]) -> None: ...
    def end(self, tag: str | bytes) -> None: ...
    def data(self, data: str | bytes) -> None: ...
    def comment(self, text: str | bytes) -> None: ...
    def close(self) -> Result: ...


def _hardened_xml_parser(
    *, recover: bool, target: _CorpusXmlTarget[object] | None = None,
) -> etree.XMLParser:
    """One hardened parser per call.

    lxml parser objects keep mutable parse state and are not safe to share
    across overlapping ``LocalService`` requests.  A fresh parser keeps the
    same flags a single-threaded well-formed document already saw.
    """

    return etree.XMLParser(
        recover=recover,
        resolve_entities=False,
        no_network=True,
        huge_tree=False,
        load_dtd=False,
        dtd_validation=False,
        target=target,
    )


def _recovering_html_parser() -> etree.HTMLParser:
    """One recovering HTML parser per Lovdata fallback call."""

    return etree.HTMLParser(recover=True)


def parse_corpus_xml(xml_bytes: bytes, *, recover: bool = False) -> etree._Element:
    """Parse untrusted corpus XML with the hardened lxml config.

    Use this for every corpus / oracle / amendment / HE / finlex / norway
    source-XML parse.  ``recover=True`` is reserved for known-broken sources
    (Norway Lovdata HTML, corrigendum-fragment recovery) where strict parsing
    has historically failed — every other site should keep the default
    ``recover=False`` so malformed input fails loud with ``XMLSyntaxError``
    instead of silently producing a partial tree (AGENTS.md §1.10).

    Args:
        xml_bytes: Untrusted XML bytes (corpus source, oracle, amendment, HE,
            finlex collection page, Norway Lovdata document, ...).
        recover: If True, parse in recovery mode — lxml will tolerate
            well-formedness errors and return a best-effort tree.  Use only
            when the source is known to be broken and strict parsing is not
            an option.

    Returns:
        The parsed root ``etree._Element``.

    Raises:
        lxml.etree.XMLSyntaxError: On malformed XML in non-recover mode
            (the desired fail-loud behaviour).
    """
    return etree.fromstring(
        xml_bytes,
        parser=_hardened_xml_parser(recover=recover),
    )


def parse_corpus_xml_target[Result](xml_bytes: bytes, target: _CorpusXmlTarget[Result]) -> Result:
    """Validate all corpus bytes, retaining only what the XML event target owns."""
    parser = _hardened_xml_parser(recover=False, target=target)
    chunk_size = 64 * 1024
    for offset in range(0, len(xml_bytes), chunk_size):
        parser.feed(xml_bytes[offset:offset + chunk_size])
    # lxml returns the custom target's close() value. Its stub describes the
    # default tree-building parser irrespective of the selected target.
    return cast(Result, parser.close())


def parse_recovering_lovdata_markup(markup_bytes: bytes) -> RecoveredCorpusMarkup:
    """Parse Norway Lovdata HTML/XML with explicit recovery accounting.

    Subject:
        Tolerate known-broken Lovdata markup at the corpus boundary.

    Inputs:
        ``markup_bytes`` — untrusted Lovdata document bytes (HTML or XML).

    Returns:
        ``RecoveredCorpusMarkup`` with the parsed root and the recovery lane
        used.  ``admits_clean_semantic_input`` is always False.

    Raises:
        ValueError: When neither recovering XML nor HTML parsing yields a tree.

    Nonclaims:
        Recovery output is best-effort surface structure only; downstream
        semantic stages must not treat it as strict or authoritative markup.
    """
    try:
        root = parse_corpus_xml(markup_bytes, recover=True)
        if root is not None:
            return RecoveredCorpusMarkup(
                root=root,
                recovery_mode=CorpusXmlRecoveryMode.RECOVERING_XML,
            )
    except etree.XMLSyntaxError:
        pass

    root = etree.fromstring(markup_bytes, parser=_recovering_html_parser())
    if root is None:
        raise ValueError("unable to parse Lovdata document")
    return RecoveredCorpusMarkup(
        root=root,
        recovery_mode=CorpusXmlRecoveryMode.RECOVERING_HTML,
    )
