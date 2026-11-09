"""Finland archive-backed corpus store and finlex URL utilities.

Finland-specific locator helpers (`finlex://` URL construction, AKN path
conversion, `ArchiveCorpusStore` over the Finlex farchive corpus) live here.
The generic corpus-store ABC, protocol, path-resolver guards, and
`get_corpus_store()` factory remain in :mod:`lawvm.corpus_store`.

Backward-compat re-exports at the bottom of :mod:`lawvm.corpus_store` keep the
73 historical call sites working without import changes (AGENTS.md §4 —
frontends own their locality, generic core owns the shared waist).
"""

from typing import TYPE_CHECKING, Protocol, Unpack, runtime_checkable

from typing import override

import re
from collections.abc import Callable
from pathlib import Path

from lawvm.corpus_store import ArchiveLike, CorpusStore, OraclePathIndexKwargs
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.finland.consolidated_artifacts import (
    ConsolidatedArtifactSelector,
    build_canonical_consolidated_locator,
    build_consolidated_corrigendum_locator,
    build_consolidated_main_locator,
    build_versioned_consolidated_corrigendum_glob,
    build_versioned_consolidated_main_glob,
    parse_consolidated_corrigendum_locator,
    parse_versioned_consolidated_main_locator,
)

if TYPE_CHECKING:
    from lawvm.core.expression_account import LegalExpressionRef
    from lawvm.finland.original_enactment_source_completeness.absence import (
        CapturedOriginalPopulation,
    )
    from lawvm.finland.original_enactment_source_completeness.package import (
        CapturedOriginalPackagePopulation,
    )

# ---------------------------------------------------------------------------
# Finlex URL helpers
# ---------------------------------------------------------------------------

def statute_url(sid: str, lang: str = "fin") -> str:
    """Canonical URL for source statute XML."""
    return f"finlex://sd/{sid}/{lang}/main.xml"


def oracle_url(sid: str, lang: str = "fin", version: str = "") -> str:
    """Canonical URL for consolidated (oracle) XML.

    Consolidated ``sd-cons`` locators are versioned-only. Callers must provide
    the embedded amendment-id tag (``YYYYNNNN``).
    """
    if not version:
        raise ValueError(f"versioned consolidated locator required for {sid}")
    return build_consolidated_main_locator(
        sid=sid,
        lang=lang,
        version_tag=version,
    )


def media_url(sid: str, filename: str, lang: str = "fin") -> str:
    """Canonical URL for media blob (GIF, PDF)."""
    return f"finlex://sd/{sid}/{lang}/media/{filename}"


# ---------------------------------------------------------------------------
# Finlex AKN regex recognizers
# ---------------------------------------------------------------------------

_AKN_STATUTE_RE = compile_classifier_regex(
    r'akn/fi/act/statute/(\d{4}/[^/]+)/([^/@]+)@([^/]*)/(.+)',
    classifier_id="lawvm.finland.archive_store.akn_statute",
)
_AKN_CONSOL_RE = compile_classifier_regex(
    r'akn/fi/act/statute-consolidated/(\d{4}/[^/]+)/([^/@]+)@([^/]*)/(.+)',
    classifier_id="lawvm.finland.archive_store.akn_consolidated",
)
# Corrigenda in the consolidated ZIP live at the statute root without a
# lang@version segment: akn/fi/act/statute-consolidated/{sid}/media/corrigenda/{file}
_AKN_CONSOL_CORRIGENDUM_RE = compile_classifier_regex(
    r'akn/fi/act/statute-consolidated/(\d{4}/[^/]+)/media/corrigenda/([^/]+\.pdf)',
    classifier_id="lawvm.finland.archive_store.akn_consolidated_corrigendum",
)
_AKN_HE_RE = compile_classifier_regex(
    r'akn/fi/doc/government-proposal/(\d{4}/[^/]+)/([^/@]+)@([^/]*)/(.+)',
    classifier_id="lawvm.finland.archive_store.akn_he",
)

# Filename prefix → language code (sk = suomi/Finnish, fs = Swedish)
_CORRIGENDUM_LANG: dict[str, str] = {"sk": "fin", "fs": "swe"}


def _corrigendum_lang_from_filename(filename: str) -> str | None:
    """Infer language from Finlex corrigendum filename prefix (sk=fin, fs=swe)."""
    prefix = filename[:2].lower()
    return _CORRIGENDUM_LANG.get(prefix)


def akn_path_to_url(akn_path: str) -> str | None:
    """Convert an AKN corpus path to its canonical finlex:// URL."""
    m = _AKN_STATUTE_RE.search(akn_path)
    if m:
        sid, lang, version, rest = m.groups()
        if version:
            return f"finlex://sd/{sid}/{lang}@{version}/{rest}"
        return f"finlex://sd/{sid}/{lang}/{rest}"

    m = _AKN_CONSOL_RE.search(akn_path)
    if m:
        sid, lang, version, rest = m.groups()
        if not version:
            return None
        if rest == "main.xml":
            return build_consolidated_main_locator(
                sid=sid,
                lang=lang,
                version_tag=version,
            )
        if rest.startswith("media/corrigenda/"):
            return build_consolidated_corrigendum_locator(
                sid=sid,
                lang=lang,
                version_tag=version,
                filename=Path(rest).name,
            )
        return build_canonical_consolidated_locator(
            sid=sid,
            lang=lang,
            version_tag=version,
            rest=rest,
        )

    # Version-agnostic corrigendum path: no lang@version segment in ZIP path.
    # Handled separately because _AKN_CONSOL_RE requires lang@version.
    m = _AKN_CONSOL_CORRIGENDUM_RE.search(akn_path)
    if m:
        sid, filename = m.groups()
        lang = _corrigendum_lang_from_filename(filename)
        if lang is None:
            return None  # unknown prefix, skip
        # Caller must supply version separately; without it we can't build a
        # canonical locator here. Return None so callers use the dedicated path.
        return None

    m = _AKN_HE_RE.search(akn_path)
    if m:
        sid, lang, version, rest = m.groups()
        if version:
            return f"finlex://he/{sid}/{lang}@{version}/{rest}"
        return f"finlex://he/{sid}/{lang}/{rest}"

    return None


# Alias honoring the historical name used in some importer call sites; both
# names map to the same AKN→finlex conversion (single-source-of-truth).
akn_to_finlex_url = akn_path_to_url


def read_highest_versioned_member(
    archive: ArchiveLike,
    locators: list[str],
    version_key: Callable[[str], int | None],
) -> bytes | None:
    """Return the bytes of the highest locator version, read once.

    Version ids come from the locators. A missing higher member is skipped.
    An older member that loses is not decompressed.
    """

    ranked: list[tuple[int, int, str]] = []
    for index, locator in enumerate(locators):
        version = version_key(locator)
        if version is None:
            continue
        ranked.append((version, index, locator))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    for _version, _index, locator in ranked:
        data = archive.get(locator)
        if data is not None:
            return data
    return None


def corrigendum_media_url(sid: str, filename: str, lang: str = "fin", version: str = "") -> str:
    """Canonical URL for consolidated corrigendum PDF media."""
    if not version:
        raise ValueError(f"versioned consolidated locator required for {sid}")
    return build_consolidated_corrigendum_locator(
        sid=sid,
        lang=lang,
        version_tag=version,
        filename=filename,
    )


# ---------------------------------------------------------------------------
# Backend: ArchiveCorpusStore
# ---------------------------------------------------------------------------

@runtime_checkable
class _PackageLocatorReader(Protocol):
    """Corpus surface the replay attempt already uses for one locator."""

    def read_locator(self, locator: str) -> bytes | None: ...


def read_stored_original_package_population(
    corpus: object, work_id: str,
) -> "CapturedOriginalPackagePopulation | None":
    """Package reads already stored on the corpus this attempt opens.

    A member is a package read only at the publisher package locator and only
    when its stored bytes are a zip. Statute XML is not relabeled. No HTTP.
    """
    if not isinstance(corpus, _PackageLocatorReader):
        return None
    from lawvm.finland.original_enactment_source_completeness.package import (
        CapturedOriginalPackagePopulation,
        legacy_original_package_url,
        original_package_url,
        original_package_zip_container,
        package_capture_graph_holds,
        produced_original_package_read,
    )

    try:
        locator_pairs = tuple(
            (
                original_package_url(work_id, language),
                legacy_original_package_url(work_id, language),
            )
            for language in ("fin", "swe")
        )
    except ValueError:
        return None
    reads = []
    for canonical, legacy in locator_pairs:
        data = corpus.read_locator(canonical)
        if type(data) is not bytes or not original_package_zip_container(data):
            data = corpus.read_locator(legacy)
        if type(data) is not bytes or not original_package_zip_container(data):
            continue
        # The publisher locator is the canonical expression form. Older
        # archives stored the percent-encoded alias; the captured read is
        # normalized to the canonical locator so downstream exact-locator
        # joins do not split one artifact into two identities.
        reads.append(produced_original_package_read(canonical, data))
    if not reads:
        return None
    population = CapturedOriginalPackagePopulation(work_id, tuple(reads))
    if not package_capture_graph_holds(population):
        raise TypeError("stored package population is not a closed package-read graph")
    return population


def capture_original_source_population(archive: ArchiveLike, work_id: str) -> CapturedOriginalPopulation:
    """Capture original fin/swe locator reads in one backend read snapshot.

    This backend owns Farchive interoperability; semantic consumers receive
    owned bytes, not its connection. A caller transaction remains owned by
    that caller. No archive is opened/created here and cache inventory is
    not a source-regime completeness certificate.
    """
    from farchive import Farchive

    from lawvm.finland.original_enactment_source_completeness.absence import (
        CapturedOriginalPopulation,
        CapturedOriginalQuery,
        CapturedOriginalRead,
        required_absence_patterns,
    )

    patterns = required_absence_patterns(work_id)
    if type(archive) is not Farchive:
        raise TypeError("original source capture requires the Farchive snapshot backend")
    connection = archive._conn
    inherited_transaction = connection.in_transaction
    try:
        if not inherited_transaction:
            connection.execute("BEGIN")
        queries = tuple(
            CapturedOriginalQuery(
                query_id, pattern,
                tuple(CapturedOriginalRead(locator, archive.get(locator))
                      for locator in archive.locators(pattern)),
            )
            for query_id, pattern in patterns
        )
        return CapturedOriginalPopulation(work_id, queries)
    finally:
        if not inherited_transaction and connection.in_transaction:
            connection.rollback()


class ArchiveCorpusStore(CorpusStore):
    """Read-only corpus store backed by Farchive (SQLite + zstd).

    Thread-safe for reads (Farchive uses WAL mode and check_same_thread=False).
    """

    def __init__(self, archive: ArchiveLike) -> None:
        self._archive = archive

    def capture_original_source_population(self, work_id: str) -> CapturedOriginalPopulation:
        return capture_original_source_population(self._archive, work_id)

    # ------------------------------------------------------------------
    # CorpusStore interface
    # ------------------------------------------------------------------

    @override
    def read_source(self, sid: str) -> bytes | None:
        url = statute_url(sid)
        return self._archive.get(url)

    def read_source_expression(self, ref: "LegalExpressionRef") -> bytes | None:
        """Read one exact Finland source expression from the archive.

        The bilingual replay lane uses this explicit expression boundary; it
        never falls back from Swedish to Finnish when the requested expression
        is absent.
        """
        from lawvm.core.expression_account import LegalExpressionRef
        from lawvm.finland.language import expression_ref_to_finlex_locator_key

        if not isinstance(ref, LegalExpressionRef):
            raise TypeError("expression source read requires LegalExpressionRef")
        sid, language = expression_ref_to_finlex_locator_key(ref)
        return self._archive.get(statute_url(sid, language))

    def read_oracle_expression(
        self,
        ref: "LegalExpressionRef",
        selector: ConsolidatedArtifactSelector | None = None,
    ) -> bytes | None:
        """Read one language-isolated consolidated artifact from the archive.

        This mirrors the transparent store's expression surface for callers
        that deliberately use the lower-level archive adapter.  Selection is
        performed by embedded artifact identity and the requested Finlex
        language; a missing Swedish artifact never crosses to ``fin``.
        """
        from lawvm.core.expression_account import LegalExpressionRef
        from lawvm.finland.consolidated_store import select_cached_consolidated_artifact
        from lawvm.finland.language import expression_ref_to_finlex_locator_key

        if not isinstance(ref, LegalExpressionRef):
            raise TypeError("oracle expression read requires LegalExpressionRef")
        sid, language = expression_ref_to_finlex_locator_key(ref)
        chosen = select_cached_consolidated_artifact(
            self._archive,
            sid,
            selector=selector or ConsolidatedArtifactSelector.latest_cached_editorial(),
            lang=language,
        )
        return chosen.xml if chosen is not None else None

    @override
    def read_locator(self, locator: str) -> bytes | None:
        return self._archive.get(locator)

    @override
    def read_oracle(self, sid: str) -> bytes | None:
        # Versioned-only canonical consolidated namespace: pick the highest
        # numeric PIT key present in sd-cons for this SID.
        pattern = build_versioned_consolidated_main_glob(sid=sid)
        versioned = self._archive.locators(pattern)

        def version_key(url: str) -> int | None:
            parts = parse_versioned_consolidated_main_locator(url)
            if parts is None:
                return None
            return int(parts.version)

        return read_highest_versioned_member(self._archive, versioned, version_key)

    @override
    def read_media(self, sid: str, filename: str) -> bytes | None:
        url = media_url(sid, filename)
        return self._archive.get(url)

    @override
    def read_corrigendum_media(self, sid: str, filename: str) -> bytes | None:
        pattern = build_versioned_consolidated_corrigendum_glob(
            sid=sid,
            filename=filename,
        )
        urls = self._archive.locators(pattern)

        def version_key(url: str) -> int | None:
            parts = parse_consolidated_corrigendum_locator(url, filename=filename)
            if parts is None:
                return None
            return int(parts.version)

        return read_highest_versioned_member(self._archive, urls, version_key)

    @override
    def read_attachment_media(self, sid: str, filename: str) -> bytes | None:
        """Read attachment PDF — tries sd-cons (versioned) then sd/ (original)."""
        pattern = f"finlex://sd-cons/{sid}/fin@%/media/{filename}"
        urls = self._archive.locators(pattern)

        def version_key(url: str) -> int | None:
            matched = re.search(r"/fin@(\d+)/", url)
            if matched is None:
                return None
            return int(matched.group(1))

        best_data = read_highest_versioned_member(self._archive, urls, version_key)
        if best_data is not None:
            return best_data
        url = f"finlex://sd/{sid}/fin/media/{filename}"
        return self._archive.get(url)

    @override
    def list_statute_ids(self) -> list[str]:
        urls = self._archive.locators("finlex://sd/%/fin/main.xml")
        sids: list[str] = []
        for url in urls:
            # finlex://sd/{year}/{num}/fin/main.xml
            m = re.match(r'finlex://sd/(\d{4}/[^/]+)/fin/main\.xml$', url)
            if m:
                sids.append(m.group(1))
        return sids

    def list_expression_statute_ids(self, language: str = "fi") -> list[str]:
        """List source works for one authentic Finlex expression lane.

        ``list_statute_ids`` predates expression-aware access and intentionally
        enumerates only the Finnish ``fin`` lane.  Corpus exporters that need
        Swedish must ask for this explicit lane; absence of a ``swe`` member is
        then preserved as a source gap instead of being mistaken for a missing
        work or silently replaced with Finnish bytes.
        """
        from lawvm.finland.language import canonical_finlex_language_code

        code = canonical_finlex_language_code(language)
        urls = self._archive.locators(f"finlex://sd/%/{code}/main.xml")
        sids: list[str] = []
        for locator in urls:
            match = re.match(rf"finlex://sd/(\d{{4}}/[^/]+)/{re.escape(code)}/main\.xml$", locator)
            if match:
                sids.append(match.group(1))
        return sids

    @override
    def oracle_path_index(
        self, **kwargs: Unpack[OraclePathIndexKwargs]
    ) -> dict[str, str]:
        """Return {sid -> best versioned oracle URL} for ArchiveCorpusStore."""
        urls = self._archive.locators(build_versioned_consolidated_main_glob())
        candidates: dict[str, tuple[int, str]] = {}
        for url in urls:
            parts = parse_versioned_consolidated_main_locator(url)
            if parts is None:
                continue
            pit_key = int(parts.version)
            prev = candidates.get(parts.sid)
            if prev is None or pit_key > prev[0]:
                candidates[parts.sid] = (pit_key, url)
        return {sid: v[1] for sid, v in candidates.items()}

    @override
    def close(self) -> None:
        self._archive.close()
