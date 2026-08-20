"""Shared transition-graph export profile carriers for viewer exports."""
from collections.abc import Callable
from dataclasses import dataclass

SourceReferenceExtractor = Callable[[object, str], str]
StatuteIdCodec = Callable[[str], str]
SourceUrlBuilder = Callable[[str, str], str]
CorpusFactory = Callable[[], object | None]
CommencementDateResolver = Callable[[object], str]


@dataclass(frozen=True, slots=True, match_args=False)
class ExportTitleMetadata:
    """Projection metadata for one expression's display title.

    ``title`` is deliberately separate from the replay bundle's title.  A
    jurisdiction may have a language-specific structured source heading (for
    example Finlex AKN ``docTitle``) even when replay was seeded from another
    expression.  ``status`` keeps an unavailable/malformed source heading
    visible instead of silently presenting the fallback as authoritative.
    """

    title: str | None
    source: str
    status: str
    locator: str = ""

    def __post_init__(self) -> None:
        if not self.source.strip():
            raise ValueError("ExportTitleMetadata.source must be non-empty")
        if not self.status.strip():
            raise ValueError("ExportTitleMetadata.status must be non-empty")
        if self.title is not None and not self.title.strip():
            raise ValueError("ExportTitleMetadata.title must be non-empty when present")


TitleMetadataResolver = Callable[[str, str], ExportTitleMetadata]


def no_source_reference(_corpus: object, _engine_source_id: str) -> str:
    return ""


def no_source_url(_canonical_id: str, _engine_id: str) -> str:
    return ""


def no_corpus() -> object | None:
    return None


def no_commencement_date(_timelines: object) -> str:
    return ""


@dataclass(frozen=True, slots=True, match_args=False)
class TransitionGraphExportProfile:
    """Jurisdiction-owned metadata and source-link hooks for viewer exports."""

    jurisdiction: str
    lang: str
    canonical_statute_id: StatuteIdCodec
    engine_statute_id: StatuteIdCodec
    statute_url: SourceUrlBuilder = no_source_url
    amendment_url: SourceUrlBuilder = no_source_url
    source_reference: SourceReferenceExtractor = no_source_reference
    corpus: CorpusFactory = no_corpus
    commencement_date: CommencementDateResolver = no_commencement_date

    def __post_init__(self) -> None:
        if not self.jurisdiction:
            raise ValueError("TransitionGraphExportProfile.jurisdiction must be non-empty")
        if not self.lang:
            raise ValueError("TransitionGraphExportProfile.lang must be non-empty")
