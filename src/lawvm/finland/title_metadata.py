"""Source-owned display-title metadata for Finnish viewer exports.

The transition-graph replay bundle has one title field, while Finlex publishes
authentic Finnish and Swedish expressions as separate source XML artifacts.  A
viewer manifest may therefore need a localized ``docTitle`` without changing
the replay/certificate payload.  This module reads exactly the requested
expression and records an explicit fallback status when that source artifact
is absent or malformed.
"""

from __future__ import annotations

import sqlite3
from typing import Protocol, runtime_checkable

from lxml.etree import XMLSyntaxError

from lawvm.core.expression_account import LanguageTag, LegalExpressionRef
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.corpus_store import CorpusArchiveMissingError
from lawvm.finland.corpus import get_corpus
from lawvm.finland.language import (
    canonical_finlex_language_code,
    finland_sid_to_work_ref,
)
from lawvm.finland.statute_id import engine_statute_id
from lawvm.finland.archive_store import statute_url
from lawvm.tools.transition_graph_profile import ExportTitleMetadata


@runtime_checkable
class _ExpressionSourceReader(Protocol):
    def read_source_expression(self, ref: LegalExpressionRef) -> bytes | None: ...


def _normalized_doc_title(source: bytes) -> str | None:
    try:
        root = parse_corpus_xml(source)
    except XMLSyntaxError:
        return None
    title = root.find(".//{*}docTitle")
    if title is None:
        return None
    value = " ".join("".join(str(part) for part in title.itertext()).split())
    return value or None


def finlex_title_metadata(work_id: str, language: str) -> ExportTitleMetadata:
    """Return the requested Finlex expression's structured ``docTitle``.

    ``work_id`` is the canonical number/year form used by the viewer; the
    corpus adapter performs the single explicit conversion to Finlex's
    year/number locator.  Missing source/title bytes remain a manifest-visible
    residual and fall back to the replay bundle title, never to another
    language's source.
    """

    engine_id = engine_statute_id(work_id)
    archive_language = canonical_finlex_language_code(language)
    locator = statute_url(engine_id, archive_language)
    try:
        ref = LegalExpressionRef(
            work=finland_sid_to_work_ref(engine_id),
            language=LanguageTag(value=language),
        )
        corpus = get_corpus()
        if not isinstance(corpus, _ExpressionSourceReader):
            return ExportTitleMetadata(
                title=None,
                source="replay_bundle",
                status="finlex_source_expression_reader_unavailable",
                locator=locator,
            )
        source = corpus.read_source_expression(ref)
    except (CorpusArchiveMissingError, OSError, sqlite3.Error) as exc:
        return ExportTitleMetadata(
            title=None,
            source="replay_bundle",
            status=f"finlex_source_expression_read_failed:{type(exc).__name__}",
            locator=locator,
        )
    if source is None:
        return ExportTitleMetadata(
            title=None,
            source="replay_bundle",
            status="finlex_source_expression_unavailable",
            locator=locator,
        )
    title = _normalized_doc_title(source)
    if title is None:
        return ExportTitleMetadata(
            title=None,
            source="replay_bundle",
            status="finlex_source_expression_title_unavailable",
            locator=locator,
        )
    return ExportTitleMetadata(
        title=title,
        source="finlex_source_expression",
        status="available",
        locator=locator,
    )
