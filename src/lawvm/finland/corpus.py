"""Finnish statute corpus access — oracle path, ground-truth text, and metadata.

Pure data-access functions.  No grafter replay logic, no XMLStatute dependency.
Depends on CorpusStore/Farchive and metadata helpers only.
"""

import importlib
import hashlib
import re
import weakref
from functools import lru_cache
import datetime as dt
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast, runtime_checkable

import lxml.etree as etree

from lawvm.core.ir import LegalOperation
from lawvm.core.named_swallow import log_emitter, swallow_call
from lawvm.core.phase_result import Finding
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.corpus_store import get_corpus_store, CorpusStore, oracle_url, statute_url
from lawvm.finland.consolidated_artifacts import (
    build_consolidated_family_glob,
    ConsolidatedArtifactSelector,
    ConsolidatedSelectionMode,
)
from lawvm.finland.consolidated_store import SelectionProvenance, _resolve_as_of
from lawvm.finland.consolidated_store import (
    ConsolidatedArchiveLike,
    select_cached_consolidated_path_index,
)
from lawvm.finland.consolidated_store import select_cached_consolidated_artifact_with_info
from lawvm.finland.helpers import _parse_iso_date
from lawvm.finland.language import canonical_finlex_language_code
from lawvm.finland.oracle_comparison import normalize_finlex_oracle_comparison_text
from lawvm.finland.oracle_versioned_children import strip_prior_wording_sibling

if TYPE_CHECKING:
    from lawvm.core.expression_account import LegalExpressionRef

importlib.import_module("lawvm.finland.inline_repeal_stub")
from lawvm.finland.metadata import (
    _amendment_effective_date,
    _amendment_expiry_date,
    _statute_id_sort_key,
)

_FingerprintToken = tuple[str, str, str]
_SelectorMemoIdentity = tuple[str, str, str, str, _FingerprintToken]
_SELECTED_CONSOLIDATED_LOCATOR_CACHE: "weakref.WeakKeyDictionary[CorpusStore, dict[tuple[str, str, str, str, str, _FingerprintToken], tuple[str, SelectionProvenance]]]" = weakref.WeakKeyDictionary()
_CONSOLIDATED_ORACLE_CONTEXT_CACHE: "weakref.WeakKeyDictionary[CorpusStore, dict[tuple[str, str, str, str, str, str, _FingerprintToken], ConsolidatedOracleContext]]" = weakref.WeakKeyDictionary()
_SELECTED_CONSOLIDATED_PATH_INDEX_CACHE: "weakref.WeakKeyDictionary[CorpusStore, dict[_SelectorMemoIdentity, dict[str, str]]]" = weakref.WeakKeyDictionary()

def _clear_selected_consolidated_locator_cache_for_tests() -> None:
    _clear_consolidated_selection_memos(None)


def _clear_consolidated_selection_memos(corpus: object | None) -> None:
    """Drop locator, context, and path-index memos for one store, or all stores."""
    if corpus is None:
        _SELECTED_CONSOLIDATED_LOCATOR_CACHE.clear()
        _CONSOLIDATED_ORACLE_CONTEXT_CACHE.clear()
        _SELECTED_CONSOLIDATED_PATH_INDEX_CACHE.clear()
        return
    _SELECTED_CONSOLIDATED_LOCATOR_CACHE.pop(cast(CorpusStore, corpus), None)
    _CONSOLIDATED_ORACLE_CONTEXT_CACHE.pop(cast(CorpusStore, corpus), None)
    _SELECTED_CONSOLIDATED_PATH_INDEX_CACHE.pop(cast(CorpusStore, corpus), None)


def _archive_fingerprint_token(source: object) -> _FingerprintToken:
    """Return the farchive path, size, and mtime used by the amendment index."""
    from lawvm.finland.amendment_index import _corpus_source_fingerprint

    fingerprint = _corpus_source_fingerprint(cast(CorpusStore, source))
    if not fingerprint:
        return ("", "", "")
    return (
        str(fingerprint.get("path", "")),
        str(fingerprint.get("size", "")),
        str(fingerprint.get("mtime_ns", "")),
    )


def _consolidated_memo_identity(
    selector: ConsolidatedArtifactSelector | None,
    source: object,
) -> _SelectorMemoIdentity:
    mode, version_tag, date_value, as_of_value = _consolidated_selector_cache_key(selector)
    return mode, version_tag, date_value, as_of_value, _archive_fingerprint_token(source)


def _consolidated_selector_cache_key(
    selector: ConsolidatedArtifactSelector | None,
) -> tuple[str, str, str, str]:
    """Selector identity plus the commencement ``as_of`` bench selection uses.

    ``BENCH_COMPARABLE`` reads the run pin (or today's date when unpinned)
    inside artifact selection and does not store that date on the selector.
    Other modes do not consult it, so their token stays empty.
    """

    effective = selector or ConsolidatedArtifactSelector.latest_cached_editorial()
    mode = effective.mode.value if hasattr(effective.mode, "value") else str(effective.mode)
    date_consolidated = getattr(effective, "date_consolidated", None)
    date_value = date_consolidated.isoformat() if date_consolidated is not None else ""
    as_of_value = ""
    if mode == ConsolidatedSelectionMode.BENCH_COMPARABLE.value:
        as_of_value = _resolve_as_of(None).isoformat()
    return mode, str(getattr(effective, "version_tag", "") or ""), date_value, as_of_value


def _get_amendment_children_map() -> dict[str, list[str]]:
    """Return cached amendment children mapping.

    Kept as a tiny boundary so cache-only oracle commensurability checks remain
    testable without reaching through an inner import site.
    """
    from lawvm.finland.amendment_index import get_amendment_children

    return get_amendment_children()


def _get_amendment_child_edges_map() -> dict[str, list[tuple[str, str]]]:
    """Return cached amendment-child edges with edge-kind metadata."""
    from lawvm.finland.amendment_index import get_amendment_child_edges

    return get_amendment_child_edges()


# ---------------------------------------------------------------------------
# Corpus store singleton
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1)
def _get_corpus_store() -> CorpusStore:
    """Singleton corpus store for the process."""
    return get_corpus_store()


@lru_cache(maxsize=1)
def _get_corpus_store_readonly() -> CorpusStore:
    """Readonly singleton corpus store for cache-only/reporting paths."""
    return get_corpus_store(readonly=True)


def get_corpus() -> CorpusStore:
    """Get the singleton corpus store."""
    return _get_corpus_store()


# ---------------------------------------------------------------------------
# Consolidated locator access
# ---------------------------------------------------------------------------


class _LocatorSource(Protocol):
    """Archive-shaped source accepted by the cached-locator adapters."""

    def locators(self, pattern: str) -> list[str]: ...


@runtime_checkable
class _ExpressionOracleReader(Protocol):
    """Typed oracle seam for language-isolated consolidated artifacts."""

    def read_oracle_expression(
        self,
        ref: "LegalExpressionRef",
        selector: ConsolidatedArtifactSelector | None = None,
    ) -> bytes | None: ...


@runtime_checkable
class _ExpressionSourceReader(Protocol):
    """Typed source-expression seam used by language-specific oracle checks."""

    def read_source_expression(self, ref: "LegalExpressionRef") -> bytes | None: ...


def _archive_from_source(
    source: object,
    *,
    allow_direct_source: bool = True,
) -> object | None:
    """Return the archive-like object behind a source adapter.

    ``list_cached_*`` accepts either an archive itself or a store wrapping one,
    so its historical direct-source fallback remains explicit.  Consolidated
    oracle selection has a narrower contract: it must only take the wrapped
    archive branch when the store actually owns one, otherwise it must retain
    the existing ``CorpusStore.oracle_path_index`` path.  Keeping that choice
    here gives the optional attribute probe one named acquisition owner rather
    than repeating dynamic shape checks in public semantic functions.
    """
    archive = getattr(source, "_archive", None)
    if archive is not None:
        return archive
    return source if allow_direct_source else None


def list_cached_consolidated_locators(
    source: CorpusStore | _LocatorSource,
    sid: str | None = None,
    *,
    findings_out: list[Finding] | None = None,
) -> list[str]:
    """Return cached consolidated artifact/media locators from a store or archive.

    The underlying ``archive.locators(pattern)`` call may raise across archive
    backends (Farchive, hdsearch, FileNotFoundError-lived caching). Previously
    the swallow returned ``[]`` silently (AGENTS.md §1.10 silent-fallback). Now
    routed through ``lawvm.core.named_swallow.swallow_call`` so a typed
    ``Finding(kind=UNEXPECTED_PHASE_FAILURE)`` is constructed with the offending
    ``pattern`` as ``clause_text`` and the ``sid`` as ``source_artifact``, then
    either appended to ``findings_out`` (when the caller plumbs a sink) or
    raised via ``NamedSwallowNonEmittingSinkError`` — never silently swallowed.
    """
    archive = _archive_from_source(source)
    if archive is None or not hasattr(archive, "locators"):
        return []
    archive_with_locators = cast(_LocatorSource, archive)
    pattern = build_consolidated_family_glob(sid=sid)
    # When the caller plumbs a findings_out sink, the typed Finding is appended
    # there (audit-trail path). When not, fall back to log_emitter so the
    # swallow is still VISIBLE (stderr WARNING) — never silent (§1.10).
    emit = None if findings_out is not None else log_emitter()
    locators = swallow_call(
        lambda: archive_with_locators.locators(pattern),
        rule_id="fi_corpus_list_cached_consolidated_locators",
        default=[],
        jurisdiction="fi",
        source_artifact=sid or "",
        clause_text=f"glob pattern={pattern}",
        emit=emit,
        findings_out=findings_out,
    )
    return sorted({locator for locator in locators if locator.endswith("/main.xml") or "/media/" in locator})


def list_cached_consolidated_pit_locators(
    source: CorpusStore | _LocatorSource,
    sid: str,
) -> list[str]:
    """Return cached versioned consolidated main.xml locators for *sid*."""
    return [
        locator
        for locator in list_cached_consolidated_locators(source, sid)
        if locator.endswith("/main.xml") and "/fin@" in locator
    ]


def list_cached_corrigendum_locators(
    source: CorpusStore | _LocatorSource,
    sid: str | None = None,
    filename: str | None = None,
) -> list[str]:
    """Return cached consolidated corrigendum PDF locators."""
    locators = [
        locator
        for locator in list_cached_consolidated_locators(source, sid)
        if "/media/corrigenda/" in locator and locator.endswith(".pdf")
    ]
    if filename:
        locators = [locator for locator in locators if Path(locator).name == filename]
    return locators


# ---------------------------------------------------------------------------
# Oracle path index
# ---------------------------------------------------------------------------


def _latest_consolidated_path_by_statute(corpus: CorpusStore | None = None) -> dict[str, str]:
    """Build {statute_id -> best oracle path} index from the consolidated corpus.

    Delegates to CorpusStore.oracle_path_index(), which owns canonical
    consolidated-artifact selection for the active backend.
    """
    if corpus is None:
        corpus = _get_corpus_store()
    return corpus.oracle_path_index()


def _is_default_latest_selector(
    selector: ConsolidatedArtifactSelector | None,
) -> bool:
    return selector is None or selector == ConsolidatedArtifactSelector.latest_cached_editorial()


def _selected_consolidated_path_by_statute(
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
) -> dict[str, str]:
    """Build {statute_id -> selected oracle path} using an explicit selector."""
    if corpus is None:
        corpus = _get_corpus_store()
    if _is_default_latest_selector(selector):
        if not hasattr(corpus, "oracle_path_index"):
            return {}
        cache_key = _consolidated_memo_identity(selector, corpus)
        corpus_cache = _SELECTED_CONSOLIDATED_PATH_INDEX_CACHE.setdefault(corpus, {})
        cached = corpus_cache.get(cache_key)
        if cached is not None:
            return cached
        result = dict(corpus.oracle_path_index())
        corpus_cache[cache_key] = result
        return result
    if selector is None:
        raise AssertionError("invariant violated: selector is not None")
    archive = getattr(corpus, "_archive", None)
    if archive is not None and hasattr(archive, "locators"):
        return select_cached_consolidated_path_index(archive, selector=selector)
    if not hasattr(corpus, "oracle_path_index"):
        return {}
    return corpus.oracle_path_index(selector=selector)


def _selected_consolidated_locator_and_provenance_for_statute(
    statute_id: str,
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
) -> tuple[str, SelectionProvenance | None]:
    """Return the selected consolidated locator/provenance without a global rescan."""
    if corpus is None:
        corpus = _get_corpus_store()
    archive = getattr(corpus, "_archive", None)
    if archive is not None and hasattr(archive, "locators"):
        cache_key = (statute_id, *_consolidated_memo_identity(selector, corpus))
        corpus_cache = _SELECTED_CONSOLIDATED_LOCATOR_CACHE.setdefault(corpus, {})
        cached = corpus_cache.get(cache_key)
        if cached is not None:
            return cached
        artifact, provenance = select_cached_consolidated_artifact_with_info(
            archive,
            statute_id,
            selector=selector,
        )
        locator = artifact.canonical_locator if artifact is not None else ""
        selected = (locator, provenance)
        corpus_cache[cache_key] = selected
        return selected
    return (
        _selected_consolidated_path_by_statute(corpus, selector).get(statute_id, ""),
        None,
    )


def _selected_consolidated_locator_for_statute(
    statute_id: str,
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
) -> str:
    """Return one selected consolidated locator without forcing a global rescan."""
    if corpus is None:
        corpus = _get_corpus_store()
    archive = getattr(corpus, "_archive", None)
    if archive is not None and hasattr(archive, "locators"):
        locator, _provenance = _selected_consolidated_locator_and_provenance_for_statute(
            statute_id,
            corpus,
            selector,
        )
        return locator
    if _is_default_latest_selector(selector):
        return _selected_consolidated_path_by_statute(corpus, selector).get(statute_id, "")
    locator, _provenance = _selected_consolidated_locator_and_provenance_for_statute(
        statute_id,
        corpus,
        selector,
    )
    return locator


def get_oracle_selection_provenance(
    statute_id: str,
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
) -> SelectionProvenance | None:
    """Return the :class:`SelectionProvenance` for *statute_id*'s selected oracle.

    Reuses the same per-statute selection (and its cache) that the oracle-path
    accessors use, so callers can surface tolerance/rejection qualifiers without
    re-running selection or affecting which oracle is chosen.  Returns ``None``
    when no provenance is available (e.g. the non-archive corpus path).
    """
    _locator, provenance = _selected_consolidated_locator_and_provenance_for_statute(
        statute_id,
        corpus,
        selector,
    )
    return provenance


def get_oracle_path(
    statute_id: str,
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
) -> str | None:
    """Return a selected oracle path for *statute_id* within the consolidated corpus.

    Returns None if the statute has no versioned consolidated XML at all.

    If *selector* is omitted, the store's default latest-cached/editorial
    selector is used. Explicit selectors make bench/comparison runs honest:
    callers can ask for one embedded version or one date-consolidated cutoff
    without guessing from the raw path suffix.
    """
    locator = _selected_consolidated_locator_for_statute(statute_id, corpus, selector)
    return locator or None


# ---------------------------------------------------------------------------
# Consolidated version helpers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ConsolidatedOracleContext:
    """Selected consolidated-oracle context for one statute.

    This packages the three values that most comparison/reporting surfaces need:
    - the selected canonical oracle locator
    - the oracle cutoff/editorial date
    - the embedded oracle amendment/version id
    """

    locator: str = ""
    cutoff_date: dt.date | None = None
    oracle_version_amendment_id: str = ""
    version_tag: str = ""
    language: str = "fin"
    manifestation_digest: str = ""


@dataclass(frozen=True)
class ConsolidatedOracleInspection:
    """Selected consolidated-oracle context plus selector metadata."""

    locator: str = ""
    cutoff_date: dt.date | None = None
    oracle_version_amendment_id: str = ""
    selector_mode: str = ""
    version_tag: str = ""
    language: str = "fin"
    manifestation_digest: str = ""


def _consolidated_oracle_version_amendment_id(path: str) -> str | None:
    """Extract the amendment statute ID (YYYY/NNN) embedded in a fin@ path."""
    m = re.search(r"/(?:fin|swe|sv)@(\d{4})(\d+)/main\.xml$", path)
    if not m:
        return None
    return f"{m.group(1)}/{int(m.group(2))}"


def get_consolidated_oracle_context(
    statute_id: str,
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
    *,
    lang: str = "fin",
) -> ConsolidatedOracleContext:
    """Return the selected language-specific consolidated-oracle context."""
    if corpus is None:
        corpus = _get_corpus_store()
    cache_key = (statute_id, lang, *_consolidated_memo_identity(selector, corpus))
    corpus_cache = _CONSOLIDATED_ORACLE_CONTEXT_CACHE.setdefault(corpus, {})
    cached = corpus_cache.get(cache_key)
    if cached is not None:
        return cached
    selected_artifact = None
    # Artifact locators use Finlex's ``fin``/``swe`` codes, while the
    # expression lane carries LawVM's canonical ``fi``/``sv`` tags.  Adapt at
    # this one archive boundary; never let an ISO-639-1 tag become a storage
    # glob and silently turn a present Swedish oracle into an empty identity.
    selection_lang = canonical_finlex_language_code(lang)
    archive = _archive_from_source(corpus, allow_direct_source=False)
    if archive is not None and hasattr(archive, "locators"):
        selected_artifact, _provenance = select_cached_consolidated_artifact_with_info(
            cast(ConsolidatedArchiveLike, archive),
            statute_id,
            selector=selector,
            lang=selection_lang,
        )
        locator = selected_artifact.canonical_locator if selected_artifact is not None else ""
    elif lang in {"fin", "fi"}:
        locator = _selected_consolidated_locator_for_statute(statute_id, corpus, selector)
    else:
        # Expression-aware stores may expose bytes without a public locator.
        # Keep the manifestation identity from the embedded XML below and do
        # not fabricate a locator or a version tag.
        locator = ""
    oracle_version_amendment_id = _consolidated_oracle_version_amendment_id(locator) if locator else None
    selected_version_tag = selected_artifact.version_tag if selected_artifact is not None else ""
    selected_date_consolidated = (
        selected_artifact.date_consolidated if selected_artifact is not None else None
    )
    oracle_bytes = None
    if not locator and lang not in {"fin", "fi"}:
        oracle_bytes = _read_oracle_bytes_for_language(
            statute_id,
            corpus,
            pit_version="",
            selector=selector,
            lang=lang,
        )
    if not locator and oracle_bytes is None:
        ctx = ConsolidatedOracleContext(
            locator=locator,
            cutoff_date=None,
            oracle_version_amendment_id=oracle_version_amendment_id or "",
            version_tag=selected_version_tag,
            language=lang,
            manifestation_digest="",
        )
        corpus_cache[cache_key] = ctx
        return ctx
    if oracle_bytes is None:
        oracle_bytes = (
            selected_artifact.xml
            if selected_artifact is not None
            else corpus.read_locator(locator)
        )
    if oracle_bytes is None:
        ctx = ConsolidatedOracleContext(
            locator=locator,
            cutoff_date=selected_date_consolidated,
            oracle_version_amendment_id=oracle_version_amendment_id or "",
            version_tag=selected_version_tag,
            language=lang,
            manifestation_digest="",
        )
        corpus_cache[cache_key] = ctx
        return ctx
    tree = parse_corpus_xml(oracle_bytes)
    if oracle_version_amendment_id is None:
        for el in tree.findall(".//{*}FRBRthis"):
            val = el.get("value", "")
            m = re.search(r"/(?:fin|swe|sv)@(\d{4})(\d+)/", val)
            if m:
                oracle_version_amendment_id = f"{m.group(1)}/{int(m.group(2))}"
                break
    if not selected_version_tag:
        identity = re.search(rb"/fin@(?P<version>\d{8})/", oracle_bytes)
        if identity is None:
            identity = re.search(rb"/(?:swe|sv)@(?P<version>\d{8})/", oracle_bytes)
        selected_version_tag = identity.group("version").decode() if identity else ""
    cutoff_date = selected_date_consolidated
    for el in tree.findall(".//{*}FRBRdate"):
        if el.get("name") == "dateConsolidated":
            cutoff_date = _parse_iso_date(el.get("date"))
            break
    ctx = ConsolidatedOracleContext(
        locator=locator,
        cutoff_date=cutoff_date,
        oracle_version_amendment_id=oracle_version_amendment_id or "",
        version_tag=selected_version_tag,
        language=lang,
        manifestation_digest=hashlib.sha256(oracle_bytes).hexdigest(),
    )
    corpus_cache[cache_key] = ctx
    return ctx


def get_consolidated_oracle_inspection(
    statute_id: str,
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
    *,
    lang: str = "fin",
) -> ConsolidatedOracleInspection:
    """Return selected language-specific oracle context plus selector mode."""
    effective_selector = selector or ConsolidatedArtifactSelector.latest_cached_editorial()
    ctx = get_consolidated_oracle_context(
        statute_id,
        corpus,
        effective_selector,
        lang=lang,
    )
    return ConsolidatedOracleInspection(
        locator=ctx.locator,
        cutoff_date=ctx.cutoff_date,
        oracle_version_amendment_id=ctx.oracle_version_amendment_id,
        selector_mode=effective_selector.mode.value,
        version_tag=ctx.version_tag,
        language=ctx.language,
        manifestation_digest=ctx.manifestation_digest,
    )


def get_consolidated_meta(
    statute_id: str,
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
    *,
    lang: str = "fin",
) -> tuple[dt.date | None, str | None]:
    """Return (cutoff_date, oracle_version_amendment_id) for the consolidated oracle of *statute_id*.

    ``cutoff_date`` is the ``dateConsolidated`` value from the oracle XML, or
    ``None`` if absent.  ``oracle_version_amendment_id`` is the fin@ amendment statute ID
    (e.g. ``'2021/680'``), or ``None`` if no versioned oracle is available.
    """
    ctx = get_consolidated_oracle_context(statute_id, corpus, selector, lang=lang)
    return ctx.cutoff_date, ctx.oracle_version_amendment_id or None


def get_ground_truth_bytes(
    statute_id: str,
    corpus: CorpusStore | None = None,
    pit_version: str = "",
    selector: ConsolidatedArtifactSelector | None = None,
    lang: str = "fin",
) -> bytes | None:
    """Return the selected consolidated oracle bytes for *statute_id*.

    ``lang`` selects the expression lane: ``"fin"`` (default) preserves the
    existing Finnish oracle path exactly; a non-Finland expression code (e.g.
    ``"sv"``) reads the Swedish consolidated oracle through the expression-aware
    store surface (``read_oracle_expression``) when the store provides it,
    otherwise returns None (honest absence, never a silent Finnish fallback).
    """
    if corpus is None:
        corpus = _get_corpus_store()
    # Accept the frontend's canonical ``fi`` spelling as an alias for the
    # legacy Finlex ``fin`` route; only a non-Finnish expression selects the
    # language-aware oracle surface.
    if lang not in {"fin", "fi"}:
        return _read_oracle_bytes_for_language(
            statute_id, corpus, pit_version=pit_version, selector=selector, lang=lang
        )
    if pit_version:
        return _read_oracle_at_pit(statute_id, pit_version, corpus)
    oracle_path = get_oracle_path(statute_id, corpus=corpus, selector=selector)
    return corpus.read_locator(oracle_path) if oracle_path else None


def _read_oracle_bytes_for_language(
    statute_id: str,
    corpus: CorpusStore,
    *,
    pit_version: str,
    selector: ConsolidatedArtifactSelector | None,
    lang: str,
) -> bytes | None:
    """Read the consolidated oracle for a non-Finnish expression lane.

    Uses the D1 expression-aware store surface (``read_oracle_expression``) when
    the store provides it. When an exact ``pit_version`` tag is requested the
    tag-specific locator is read directly; otherwise the payload-identity
    selector (latest cached editorial by default) resolves the SV artifact.
    """
    from lawvm.core.expression_account import LanguageTag, LegalExpressionRef
    from lawvm.finland.language import (
        expression_ref_to_finlex_locator_key,
        finlex_language_to_tag,
        canonical_finlex_language_code,
        finland_sid_to_work_ref,
    )

    finlex_lang = canonical_finlex_language_code(lang)
    expression_lang = finlex_language_to_tag(finlex_lang).value
    ref = LegalExpressionRef(
        work=finland_sid_to_work_ref(statute_id),
        language=LanguageTag(value=expression_lang),
    )
    if pit_version:
        sid, finlex_lang = expression_ref_to_finlex_locator_key(ref)
        locator = f"finlex://sd-cons/{sid}/{finlex_lang}@{pit_version}/main.xml"
        return corpus.read_locator(locator)
    if not isinstance(corpus, _ExpressionOracleReader):
        return None
    return corpus.read_oracle_expression(ref, selector)


def _read_source_bytes_for_language(
    statute_id: str,
    corpus: CorpusStore,
    *,
    lang: str,
) -> bytes | None:
    """Read an exact enacted source expression for a language-specific witness.

    The Finnish ``read_source`` route is retained only for the Finnish lane.
    A Swedish commensurability check must never inspect the Finnish amendment
    bytes merely because the Swedish source is absent; absence is an explicit
    source residual and the caller leaves the witness unclassified.
    """

    if lang in {"fin", "fi"}:
        return corpus.read_source(statute_id)
    if not isinstance(corpus, _ExpressionSourceReader):
        return None
    from lawvm.core.expression_account import LanguageTag, LegalExpressionRef
    from lawvm.finland.language import finland_sid_to_work_ref

    ref = LegalExpressionRef(
        work=finland_sid_to_work_ref(statute_id),
        language=LanguageTag(value=lang),
    )
    return corpus.read_source_expression(ref)


def get_consolidated_oracle_reflected_source_vts_children(
    statute_id: str,
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
) -> set[str]:
    """Return late source-VTS amendments explicitly cited by the selected oracle bytes.

    Finlex occasionally serves consolidated bytes whose embedded ``fin@`` version pin
    is stale even though the body/preface already reflects a later cross-statute
    entry-into-force amendment. When that later amendment is already known in the
    amendment index as ``source_vts_explicit`` and the selected oracle bytes cite
    it directly, replay planning may treat it as part of the effective oracle
    surface instead of silently obeying the stale embedded version pin.
    """
    if corpus is None:
        corpus = _get_corpus_store()
    child_edges_map = _get_amendment_child_edges_map()
    child_edges = (child_edges_map[statute_id] if statute_id in child_edges_map else [])
    source_vts_children = {
        amendment_id for amendment_id, edge_kind in child_edges if edge_kind == "source_vts_explicit"
    }
    if not source_vts_children:
        return set()

    oracle_bytes = get_ground_truth_bytes(statute_id, corpus=corpus, selector=selector)
    if oracle_bytes is None:
        return set()
    try:
        tree = parse_corpus_xml(oracle_bytes)
    except etree.XMLSyntaxError:
        return set()

    cited_ids: set[str] = set()
    for ref_el in tree.findall(".//{*}ref"):
        if not _oracle_ref_is_body_surface(ref_el):
            continue
        href = str(ref_el.get("href", "") or "")
        m = re.search(r"/akn/fi/act/statute/(\d{4})/(\d+(?:-\d+)?)$", href)
        if m is not None:
            cited_ids.add(f"{m.group(1)}/{int(m.group(2))}" if "-" not in m.group(2) else f"{m.group(1)}/{m.group(2)}")
        ref_text = " ".join("".join(str(_t) for _t in ref_el.itertext()).split())
        m = re.fullmatch(r"(\d{1,4})/(\d{4})", ref_text)
        if m is not None:
            cited_ids.add(f"{m.group(2)}/{int(m.group(1))}")
    return source_vts_children & cited_ids


_FINLEX_ORIGINAL_VERSION_ATTR = "{http://data.finlex.fi/schema/finlex}originalVersion"
_FINLEX_VERSIONED_EID_SUFFIX_RE = re.compile(r"v(?P<version>\d{8})$")
_FINLEX_CHAPTER_EID_RE = re.compile(r"(?:^|__)chp_(?P<label>[^_]+)")
_FINLEX_SECTION_EID_RE = re.compile(r"(?:^|__)sec_(?P<label>\d{1,6}[a-z]?)$")
_FINLEX_VERSIONED_SECTION_EID_RE = re.compile(r"(?:^|__)sec_(?P<label>\d{1,6}[a-z]?)v\d{8}$")
_FINLEX_CHAPTER_NUM_RE = re.compile(r"^\s*(?P<label>\d+[a-z]?)\s*luku\b", re.IGNORECASE)
_FINLEX_SECTION_NUM_RE = re.compile(r"^\s*(?P<label>\d+[a-z]?)\s*§", re.IGNORECASE)


def _oracle_text_mentions_future_commencement(text: str) -> bool:
    tokens = text.casefold().split()
    return any(left == "tulee" and right == "voimaan" for left, right in zip(tokens, tokens[1:], strict=False))


def _oracle_text_is_historical_temporary_validity_notice(text: str) -> bool:
    """Return True for a past-tense ``oli väliaikaisesti voimassa`` tombstone.

    Finlex keeps an editorial shell for a provision that WAS temporarily in force
    over a now-closed window, e.g. ``43 b § oli väliaikaisesti voimassa
    1.1.2013-31.12.2016 L:lla 991/2012.``  Such a section carries a versioned eId /
    ``finlex:originalVersion`` (the temporary amendment) but is NOT a live
    reflection of that version — the provision has lapsed and must materialize as
    absent.  This is the past-tense analogue of
    ``_oracle_text_mentions_future_commencement`` and must be excluded from the
    per-section reflection map so the historical shell does not pin an expired
    temporary version alive.
    """
    tokens = text.casefold().split()
    return any(
        left == "oli" and mid == "väliaikaisesti" and right == "voimassa"
        for left, mid, right in zip(tokens, tokens[1:], tokens[2:], strict=False)
    )


def _oracle_text_has_full_section_repeal_notice(text: str) -> bool:
    tokens = text.casefold().replace("§", " § ").split()
    for idx, token in enumerate(tokens):
        if token != "§" or idx + 2 >= len(tokens):
            continue
        if tokens[idx + 1] != "on" or tokens[idx + 2] != "kumottu":
            continue
        if idx >= 1 and tokens[idx - 1].isdigit():
            return True
        if idx >= 2 and tokens[idx - 2].isdigit() and tokens[idx - 1].isalpha() and len(tokens[idx - 1]) == 1:
            return True
    return False


def _oracle_text_has_full_chapter_repeal_notice(text: str) -> bool:
    tokens = text.casefold().split()
    for idx, token in enumerate(tokens):
        if token != "luku" or idx + 2 >= len(tokens):
            continue
        if tokens[idx + 1] != "on" or tokens[idx + 2] != "kumottu":
            continue
        if idx >= 1 and tokens[idx - 1].isdigit():
            return True
    return False


def _oracle_text_has_full_subsection_repeal_notice(text: str) -> bool:
    tokens = text.casefold().split()
    for idx, token in enumerate(tokens):
        if token != "momentti" or idx + 2 >= len(tokens):
            continue
        if tokens[idx + 1] != "on" or tokens[idx + 2] != "kumottu":
            continue
        if idx >= 1 and tokens[idx - 1].isdigit():
            return True
    return False


def _finlex_original_version_to_statute_id(value: str) -> str:
    token = value.strip().lstrip("@")
    if len(token) < 5 or not token.isdigit():
        return ""
    return f"{token[:4]}/{int(token[4:])}"


def _finlex_section_eid_base(section_el: etree._Element) -> str:
    eid = str(section_el.get("eId") or "").strip()
    if not eid:
        return ""
    return _FINLEX_VERSIONED_EID_SUFFIX_RE.sub("", eid)


def _finlex_eid_version_to_statute_id(el: etree._Element) -> str:
    eid = str(el.get("eId") or "").strip()
    if not eid:
        return ""
    match = _FINLEX_VERSIONED_EID_SUFFIX_RE.search(eid)
    if match is None:
        return ""
    return _finlex_original_version_to_statute_id(match.group("version"))


def _finlex_el_has_versioned_eid(el: etree._Element) -> bool:
    eid = str(el.get("eId") or "").strip()
    return bool(eid and _FINLEX_VERSIONED_EID_SUFFIX_RE.search(eid))


def _finlex_num_text(el: etree._Element) -> str:
    for child in el:
        if etree.QName(child).localname == "num":
            return " ".join("".join(str(part) for part in child.itertext()).split())
    return ""


def _finlex_chapter_label(el: etree._Element) -> str:
    num_match = _FINLEX_CHAPTER_NUM_RE.match(_finlex_num_text(el))
    if num_match is not None:
        return num_match.group("label")
    eid_match = _FINLEX_CHAPTER_EID_RE.search(str(el.get("eId") or ""))
    return eid_match.group("label") if eid_match is not None else ""


def _finlex_section_label(el: etree._Element) -> str:
    num_match = _FINLEX_SECTION_NUM_RE.match(_finlex_num_text(el))
    if num_match is not None:
        return num_match.group("label")
    eid = str(el.get("eId") or "")
    eid_match = _FINLEX_VERSIONED_SECTION_EID_RE.search(eid) or _FINLEX_SECTION_EID_RE.search(eid)
    return eid_match.group("label") if eid_match is not None else ""


def _is_repeal_like_legal_operation(lo: LegalOperation) -> bool:
    return lo.action is StructuralAction.REPEAL or (
        lo.action is StructuralAction.REPLACE
        and lo.payload is not None
        and lo.payload.attrs.get("lawvm_repeal_placeholder") == "1"
    )


def get_consolidated_oracle_absent_repeal_target_versions(
    statute_id: str,
    legal_operations: tuple[LegalOperation, ...],
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
) -> set[str]:
    """Return source ids whose replay repeal target is absent from the oracle body."""
    if corpus is None:
        corpus = _get_corpus_store()
    oracle_bytes = get_ground_truth_bytes(statute_id, corpus=corpus, selector=selector)
    if oracle_bytes is None:
        return set()
    try:
        tree = parse_corpus_xml(oracle_bytes)
    except etree.XMLSyntaxError:
        return set()

    present_chapters: set[str] = set()
    chapter_repeal_shell_sources: set[tuple[str, str]] = set()
    present_sections: set[tuple[str, str]] = set()
    section_repeal_shell_sources: set[tuple[str, str, str]] = set()
    for chapter_el in tree.findall(".//{*}chapter"):
        chapter_label = _finlex_chapter_label(chapter_el)
        if chapter_label:
            present_chapters.add(chapter_label)
        chapter_text = " ".join("".join(str(part) for part in chapter_el.itertext()).split())
        if (
            chapter_label
            and not chapter_el.findall(".//{*}section")
            and _oracle_text_has_full_chapter_repeal_notice(chapter_text)
        ):
            source_id = _finlex_eid_version_to_statute_id(chapter_el)
            if not source_id:
                original_version = str(chapter_el.get(_FINLEX_ORIGINAL_VERSION_ATTR) or "")
                source_id = _finlex_original_version_to_statute_id(original_version)
            if source_id:
                chapter_repeal_shell_sources.add((chapter_label, source_id))
    for section_el in tree.findall(".//{*}section"):
        section_label = _finlex_section_label(section_el)
        if not section_label:
            continue
        chapter_label = ""
        for ancestor in section_el.iterancestors():
            if etree.QName(ancestor).localname != "chapter":
                continue
            chapter_label = _finlex_chapter_label(ancestor)
            break
        present_sections.add((chapter_label, section_label))
        section_text = " ".join("".join(str(part) for part in section_el.itertext()).split())
        if _oracle_text_has_full_section_repeal_notice(section_text):
            source_id = _finlex_eid_version_to_statute_id(section_el)
            if not source_id:
                original_version = str(section_el.get(_FINLEX_ORIGINAL_VERSION_ATTR) or "")
                source_id = _finlex_original_version_to_statute_id(original_version)
            if source_id:
                section_repeal_shell_sources.add((chapter_label, section_label, source_id))

    absent_versions: set[str] = set()
    for lo in legal_operations:
        if lo.source is None or not lo.source.statute_id or not _is_repeal_like_legal_operation(lo):
            continue
        if not lo.target.path:
            continue
        target_kind, target_label = lo.target.path[-1]
        if target_kind == "chapter":
            if target_label not in present_chapters or (
                target_label,
                lo.source.statute_id,
            ) in chapter_repeal_shell_sources:
                absent_versions.add(lo.source.statute_id)
            continue
        if target_kind == "section":
            chapter_label = next((label for kind, label in lo.target.path if kind == "chapter"), "")
            if (chapter_label, target_label, lo.source.statute_id) in section_repeal_shell_sources:
                absent_versions.add(lo.source.statute_id)
                continue
            if chapter_label:
                if (chapter_label, target_label) not in present_sections:
                    absent_versions.add(lo.source.statute_id)
            elif not any(label == target_label for _chapter, label in present_sections):
                absent_versions.add(lo.source.statute_id)
    return absent_versions


def get_consolidated_oracle_reflected_section_original_versions(
    statute_id: str,
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
) -> set[str]:
    """Return source ids reflected by section/provision version markers.

    This is a narrow oracle-surface witness for consolidated bodies whose
    ``dateConsolidated`` lags behind the provision text actually present in the
    selected artifact.  We use section-level ``finlex:originalVersion`` and the
    equivalent Finlex versioned ``eId`` suffix on subsections inside an already
    versioned section.  The subsection case is needed for mixed-section bodies
    such as one subsection from a delayed amendment while the surrounding
    section remains otherwise sourced to an older version.  Future-repeal
    overlay sections ("tulee voimaan") are ignored because those are editorial
    notices for a future state rather than current body materialization.
    """
    if corpus is None:
        corpus = _get_corpus_store()
    oracle_bytes = get_ground_truth_bytes(statute_id, corpus=corpus, selector=selector)
    if oracle_bytes is None:
        return set()
    try:
        tree = parse_corpus_xml(oracle_bytes)
    except etree.XMLSyntaxError:
        return set()

    sections = tuple(tree.findall(".//{*}section"))
    current_section_eid_bases = {
        base
        for section_el in sections
        if not str(section_el.get(_FINLEX_ORIGINAL_VERSION_ATTR) or "")
        for base in (_finlex_section_eid_base(section_el),)
        if base
    }

    reflected: set[str] = set()
    for section_el in sections:
        original_version = str(section_el.get(_FINLEX_ORIGINAL_VERSION_ATTR) or "")
        section_eid_base = _finlex_section_eid_base(section_el)
        section_text = " ".join("".join(str(part) for part in section_el.itertext()).split())
        if _oracle_text_mentions_future_commencement(section_text):
            continue
        if original_version:
            if section_eid_base and section_eid_base in current_section_eid_bases:
                continue
            statute_id_from_version = _finlex_original_version_to_statute_id(original_version)
            if statute_id_from_version:
                reflected.add(statute_id_from_version)
        for provision_el in section_el.findall(".//{*}subsection"):
            statute_id_from_eid = _finlex_eid_version_to_statute_id(provision_el)
            if not statute_id_from_eid:
                continue
            provision_text = " ".join("".join(str(part) for part in provision_el.itertext()).split())
            if _finlex_el_has_versioned_eid(section_el) or _oracle_text_has_full_subsection_repeal_notice(
                provision_text
            ):
                reflected.add(statute_id_from_eid)
    return reflected


def get_consolidated_oracle_reflected_section_versions(
    statute_id: str,
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
) -> dict[tuple[str, str], set[str]]:
    """Return a per-section map of the source ids the oracle reflects each section to.

    Companion to :func:`get_consolidated_oracle_reflected_section_original_versions`
    but keyed by ``(chapter_label, section_label)`` instead of flattened into a
    statute-wide set.  The flat set answers "does the selected body reflect this
    source anywhere?"; the per-section map answers "which source version does the
    selected body reflect THIS section to?".

    The distinction is load-bearing for temporary-version expiry reconciliation:
    several temporary versions of different sections can share an identical sunset
    date, yet the oracle keeps only the ones whose section it reflects to that
    version (Finlex ``sec_<n>v<YYYYMMDD>`` eId / ``finlex:originalVersion``).
    A statute-wide set cannot tell those apart; this map can. Witness: 2002/1126,
    where §2 is reflected to ``2004/466`` (kept) while §14/§17a-c temporaries share
    the same 2006-01-01 sunset but are NOT section-reflected (correctly dropped).
    """
    if corpus is None:
        corpus = _get_corpus_store()
    oracle_bytes = get_ground_truth_bytes(statute_id, corpus=corpus, selector=selector)
    if oracle_bytes is None:
        return {}
    try:
        tree = parse_corpus_xml(oracle_bytes)
    except etree.XMLSyntaxError:
        return {}

    sections = tuple(tree.findall(".//{*}section"))
    current_section_eid_bases = {
        base
        for section_el in sections
        if not str(section_el.get(_FINLEX_ORIGINAL_VERSION_ATTR) or "")
        for base in (_finlex_section_eid_base(section_el),)
        if base
    }

    reflected: dict[tuple[str, str], set[str]] = {}
    for section_el in sections:
        section_label = _finlex_section_label(section_el)
        if not section_label:
            continue
        chapter_label = ""
        for ancestor in section_el.iterancestors():
            if etree.QName(ancestor).localname != "chapter":
                continue
            chapter_label = _finlex_chapter_label(ancestor)
            break
        section_text = " ".join("".join(str(part) for part in section_el.itertext()).split())
        if _oracle_text_mentions_future_commencement(section_text):
            continue
        if _oracle_text_is_historical_temporary_validity_notice(section_text):
            # A past-tense "oli väliaikaisesti voimassa" shell is a tombstone for a
            # lapsed temporary provision, not a live reflection; it must NOT keep
            # the expired temporary version alive. Witness: 1996/931 §43b/§43c.
            continue
        original_version = str(section_el.get(_FINLEX_ORIGINAL_VERSION_ATTR) or "")
        section_eid_base = _finlex_section_eid_base(section_el)
        if original_version and not (
            section_eid_base and section_eid_base in current_section_eid_bases
        ):
            statute_id_from_version = _finlex_original_version_to_statute_id(original_version)
            if statute_id_from_version:
                reflected.setdefault((chapter_label, section_label), set()).add(
                    statute_id_from_version
                )
        statute_id_from_eid = _finlex_eid_version_to_statute_id(section_el)
        if statute_id_from_eid:
            reflected.setdefault((chapter_label, section_label), set()).add(statute_id_from_eid)
    return reflected


def get_consolidated_oracle_single_future_repeal_overlay_versions(
    statute_id: str,
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
) -> set[str]:
    """Return source ids witnessed by exactly one Finlex future-repeal overlay section."""
    if corpus is None:
        corpus = _get_corpus_store()
    oracle_bytes = get_ground_truth_bytes(statute_id, corpus=corpus, selector=selector)
    if oracle_bytes is None:
        return set()
    try:
        tree = parse_corpus_xml(oracle_bytes)
    except etree.XMLSyntaxError:
        return set()

    overlay_counts: dict[str, int] = {}
    for section_el in tree.findall(".//{*}section"):
        section_text = " ".join("".join(str(part) for part in section_el.itertext()).split())
        if not _oracle_text_has_full_section_repeal_notice(section_text):
            continue
        if not _oracle_text_mentions_future_commencement(section_text):
            continue
        if "Aiempi sanamuoto kuuluu" not in section_text:
            continue
        section_sources: set[str] = set()
        statute_id_from_version = _finlex_eid_version_to_statute_id(section_el)
        if statute_id_from_version:
            section_sources.add(statute_id_from_version)
        original_version = str(section_el.get(_FINLEX_ORIGINAL_VERSION_ATTR) or "")
        statute_id_from_original_version = _finlex_original_version_to_statute_id(original_version)
        if statute_id_from_original_version:
            section_sources.add(statute_id_from_original_version)
        for source_id in section_sources:
            overlay_counts[source_id] = overlay_counts.get(source_id, 0) + 1
    return {source_id for source_id, count in overlay_counts.items() if count == 1}


_ORACLE_REF_METADATA_ANCESTOR_TAGS = frozenset(
    {
        "meta",
        "proprietary",
        "amendedBy",
        "corrigenda",
        "corrigendum",
    }
)


def _oracle_ref_is_body_surface(ref_el: etree._Element) -> bool:
    """Return True when an oracle source ref is body/preface evidence.

    ``source_vts_explicit`` readmission exists for stale embedded version pins
    where the selected consolidated text already reflects a later VTS amendment.
    A ref under AKN metadata only proves amendment-history/corrigendum citation,
    not that the body has been materialized at that later effective date.
    """
    current: etree._Element | None = ref_el
    while current is not None:
        tag = str(current.tag).split("}")[-1]
        if tag in _ORACLE_REF_METADATA_ANCESTOR_TAGS:
            return False
        current = current.getparent()
    return True


def _oracle_pending_amendment_suspect(
    oracle_tree: etree._Element,
    cutoff_date: dt.date,
) -> str | None:
    """Return a suspect string if the oracle has an amendedBy entry whose inForce
    date is strictly after the oracle's cutoff_date.

    The backend no longer treats unversioned consolidated locators as
    authoritative, so a missing version pin now means the oracle is absent
    rather than a special case.
    """
    for inforce_el in oracle_tree.findall(".//{*}dateEntryIntoForce"):
        date_str = inforce_el.get("date", "")
        if not date_str:
            continue
        entry_date = _parse_iso_date(date_str)
        if entry_date is not None and entry_date > cutoff_date:
            # Suppress small gaps — Finlex often publishes metadata before
            # the amendment's effective date (see heuristic 1 comment).
            gap_days = (entry_date - cutoff_date).days
            if gap_days <= 180:
                continue
            # Walk up to the statuteReference element to find the sibling ref element.
            # Structure: amendedBy > statuteReference > [ref, inForce > dateEntryIntoForce]
            ref_el = inforce_el.find("../../{*}ref")
            ref_text = ""
            if ref_el is not None:
                href = ref_el.get("href", "")
                m = re.search(r"/statute/(\d{4})/(\d+)", href)
                if m:
                    ref_text = f"{m.group(1)}/{int(m.group(2))}"
                else:
                    ref_text = ref_el.text or href
            return f"pending: {ref_text} eff {entry_date.isoformat()} > cutoff {cutoff_date.isoformat()}"
    return None


def get_consolidated_oracle_suspect(
    statute_id: str,
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
    *,
    lang: str = "fin",
    effective_date_language: str | None = None,
) -> str | None:
    """Flag likely Finlex-oracle PIT inconsistencies.

    Heuristic 1 (versioned oracle): read the consolidated artifact version id
    (`fin@YYYYNNN`) and compare that amendment statute's own effective date against
    the consolidated file's `dateConsolidated`. If the referenced amendment enters
    into force later than the stated cutoff, then Finlex is likely using a different
    editorial convention from strict PIT replay, or the upstream data is inconsistent.
    `2011/171` is the recurring motivating example for keeping this as explicit
    metadata instead of silently baking the mismatch into replay semantics.

    ``lang`` selects the consolidated manifestation.  ``effective_date_language``
    selects the source expression that owns the amendment's effective/expiry
    metadata and defaults to ``lang`` for the native FI lane.  Paired Finland
    expression lanes must pass their operation language explicitly: the FI
    johtolause source owns commencement timing while the selected SV
    manifestation contributes only body text.  This is an explicit source
    pairing, never an implicit Swedish-to-Finnish fallback.

    If the selected oracle artifact has no readable amendment-id pin, the
    consolidated metadata is insufficient for a commensurability judgment and
    this helper returns ``None`` instead of fabricating a base-oracle mode.
    """
    if corpus is None:
        corpus = _get_corpus_store()
    effective_selector = selector or ConsolidatedArtifactSelector.latest_cached_editorial()
    cutoff_date, oracle_version_amendment_id = get_consolidated_meta(
        statute_id,
        corpus,
        effective_selector,
        lang=lang,
    )
    if cutoff_date is None:
        return None
    if not oracle_version_amendment_id:
        return None
    try:
        source_language = (
            lang if effective_date_language is None else effective_date_language
        )
        xml_bytes = _read_source_bytes_for_language(
            oracle_version_amendment_id,
            corpus,
            lang=source_language,
        )
        if xml_bytes is None:
            return None
        tree = parse_corpus_xml(xml_bytes)
    except (KeyError, FileNotFoundError):
        return None
    eff_date = _amendment_effective_date(tree)
    if eff_date is not None and eff_date > cutoff_date:
        if effective_selector.mode == ConsolidatedSelectionMode.BENCH_COMPARABLE:
            # ``bench_comparable`` has already made the typed selection
            # decision, including its Finlex-ahead/commencement policy.  Do
            # not turn the legacy free-text suspect heuristic into a second
            # non-score gate after that proof-bearing selector has admitted the
            # artifact.  The explicit source-language timing remains available
            # to latest-editorial/exact-version adjudication and is still
            # carried in the source/account evidence when applicable.
            return None
        return f"{oracle_version_amendment_id} eff {eff_date.isoformat()} > cutoff {cutoff_date.isoformat()}"
    expiry_date = _amendment_expiry_date(tree)
    if expiry_date is not None and expiry_date < cutoff_date:
        return f"{oracle_version_amendment_id} expires {expiry_date.isoformat()} < cutoff {cutoff_date.isoformat()}"
    return None


def get_consolidated_oracle_suspect_cache_only(
    statute_id: str,
    corpus: CorpusStore | None = None,
) -> tuple[str, str]:
    """Return (suspect_detail, pending_detail) using cached artifacts only.

    This is the cache-only commensurability gate used by tooling such as
    `bench-curate` and `frontier`: it should not trigger new network fetches.
    """
    if corpus is None:
        try:
            corpus = _get_corpus_store_readonly()
        except (OSError, RuntimeError):
            return "", ""

    archive = _archive_from_source(corpus, allow_direct_source=False)
    if archive is not None and hasattr(archive, "locators"):
        path = _selected_consolidated_locator_for_statute(
            statute_id,
            corpus,
            ConsolidatedArtifactSelector.latest_cached_editorial(),
        )
    else:
        oracle_index = corpus.oracle_path_index(
            selector=ConsolidatedArtifactSelector.latest_cached_editorial(),
        )
        path = oracle_index.get(statute_id, "")
    if not path:
        return "", ""

    oracle_bytes = corpus.read_locator(path)
    if oracle_bytes is None:
        return "", ""
    try:
        tree = parse_corpus_xml(oracle_bytes)
    except etree.XMLSyntaxError:
        return "", ""

    oracle_version_amendment_id = _consolidated_oracle_version_amendment_id(path)
    if oracle_version_amendment_id is None:
        for el in tree.findall(".//{*}FRBRthis"):
            val = el.get("value", "")
            m = re.search(r"/fin@(\d{4})(\d+)/", val)
            if m:
                oracle_version_amendment_id = f"{m.group(1)}/{int(m.group(2))}"
                break

    cutoff_date = None
    for el in tree.findall(".//{*}FRBRdate"):
        if el.get("name") == "dateConsolidated":
            cutoff_date = _parse_iso_date(el.get("date"))
            break

    if cutoff_date is None or not oracle_version_amendment_id:
        if cutoff_date is None:
            return "", ""

        amendment_children = _get_amendment_children_map()
        children = sorted(
            (amendment_children[statute_id] if statute_id in amendment_children else ()),
            key=_statute_id_sort_key,
        )
        if not children:
            return "", ""

        first_pending_detail = ""
        for mid in children:
            source_url = statute_url(mid)
            xml_bytes = corpus.read_locator(source_url)
            if xml_bytes is None:
                if not first_pending_detail:
                    first_pending_detail = f"oracle_missing_version_pin_amendment_uncached:{mid}"
                continue
            try:
                source_tree = parse_corpus_xml(xml_bytes)
            except etree.XMLSyntaxError:
                if not first_pending_detail:
                    first_pending_detail = f"oracle_missing_version_pin_amendment_unparseable:{mid}"
                continue
            eff_date = _amendment_effective_date(source_tree)
            if eff_date is not None and eff_date <= cutoff_date:
                return (
                    f"oracle_missing_version_pin despite amendment {mid} eff "
                    f"{eff_date.isoformat()} <= cutoff {cutoff_date.isoformat()}",
                    "",
                )
        if first_pending_detail:
            return "", first_pending_detail
        return "", ""

    source_url = statute_url(oracle_version_amendment_id)
    xml_bytes = corpus.read_locator(source_url)
    if xml_bytes is None:
        return "", f"oracle_version_amendment_id_source_uncached:{oracle_version_amendment_id}"

    try:
        source_tree = parse_corpus_xml(xml_bytes)
    except etree.XMLSyntaxError:
        return "", f"oracle_version_amendment_id_source_unparseable:{oracle_version_amendment_id}"

    eff_date = _amendment_effective_date(source_tree)
    if eff_date is not None and eff_date > cutoff_date:
        return f"{oracle_version_amendment_id} eff {eff_date.isoformat()} > cutoff {cutoff_date.isoformat()}", ""
    expiry_date = _amendment_expiry_date(source_tree)
    if expiry_date is not None and expiry_date < cutoff_date:
        return f"{oracle_version_amendment_id} expires {expiry_date.isoformat()} < cutoff {cutoff_date.isoformat()}", ""
    return "", ""


def _oracle_mode_sort_key(statute_id: str) -> tuple[int, int, str]:
    """Sort key for oracle-mode ordering (delegates to _statute_id_sort_key)."""
    return _statute_id_sort_key(statute_id)


# ---------------------------------------------------------------------------
# Oracle version label
# ---------------------------------------------------------------------------


def _oracle_version_label(path: str) -> str:
    """Return a human-readable label for the oracle version embedded in *path*.

    Examples:
        'akn/.../fin@20210680/main.xml'  -> 'fin@20210680 (PIT: 680/2021)'
        'akn/.../fin@YYYYNNNN/main.xml'  -> 'fin@YYYYNNNN (PIT: NNNN/YYYY)'
    """
    m = re.search(r"/fin@(\d{4})(\d+)/main\.xml$", path)
    if m:
        year, num = m.group(1), int(m.group(2))
        return f"fin@{m.group(1)}{m.group(2)} (PIT: {num}/{year})"
    return "fin@ (unknown)"


# ---------------------------------------------------------------------------
# Ground-truth text and tree
# ---------------------------------------------------------------------------


def _read_oracle_at_pit(
    statute_id: str,
    pit_version: str,
    corpus: CorpusStore,
) -> bytes | None:
    """Read a specific PIT version from the archive."""
    locator = oracle_url(statute_id, version=pit_version)
    data = corpus.read_locator(locator)
    return data


def _strip_editorial_note_containers(root: etree._Element) -> None:
    """Strip authorial/editorial note containers and elements from an oracle tree.

    Removes hcontainer/block/container with name in the usual set (noteAuthorial,
    signatures, ...) and any <authorialNote> elements. This is the canonical
    "strip first" for oracle XML/HTML markup that defines authorial notes etc.,
    so comparison paths (lev, structural, semantic diff) never see the note text
    as if it were provision content.

    Called from get_ground_truth, get_ground_truth_tree, and mirrored in
    section_keys._normalize_oracle_section for per-section clones.
    """
    from typing import cast

    _STRIP_NAMES = (
        "amendmentEntryIntoForceAndApplianceProvisions",
        "noteAuthorial",
        "signatures",
        "conclusions",
        "attachments",
    )
    for name in _STRIP_NAMES:
        for tag in ("hcontainer", "block", "container"):
            for el in cast(list["etree._Element"], root.xpath(f'//*[local-name()="{tag}" and @name="{name}"]')):
                strip_prior_wording_sibling(el)
                parent = el.getparent()
                if parent is not None:
                    parent.remove(el)
    for note in cast(list["etree._Element"], root.xpath(".//*[local-name()='authorialNote']")):
        parent = note.getparent()
        if parent is not None:
            parent.remove(note)


def get_ground_truth(
    statute_id: str,
    corpus: CorpusStore | None = None,
    pit_version: str = "",
    selector: ConsolidatedArtifactSelector | None = None,
    lang: str = "fin",
) -> str:
    """Return serialized body text of consolidated law, stripping voimaantulo footer.

    The consolidated AKN XML appends <hcontainer name="amendmentEntryIntoForceAndApplianceProvisions">
    to the body — this synthesizes all amendments' entry-into-force provisions and is NOT produced
    by our replay engine. Strip it so similarity metrics focus on actual law content.

    If *pit_version* is given (e.g. "20251018"), reads that exact PIT from the
    archive.  Otherwise uses the explicit consolidated selector (or the current
    default latest-cached/editorial selector when no selector is provided).

    ``lang`` selects the expression lane (``"fin"`` default = existing
    behaviour; non-Finland codes read the Swedish-expression oracle).
    """
    oracle_bytes = get_ground_truth_bytes(
        statute_id,
        corpus=corpus,
        pit_version=pit_version,
        selector=selector,
        lang=lang,
    )
    if oracle_bytes is None:
        return ""
    tree = parse_corpus_xml(oracle_bytes)
    body = tree.find(".//{*}body")
    root = body if body is not None else tree
    _strip_editorial_note_containers(root)
    # Strip historical duplicates that Finlex keeps for version history.
    # Sections: deduplicate by <num> text. Subsections/paragraphs use the
    # shared versioned-child helper, which preserves genuinely distinct same-slot
    # siblings such as 2012/316 sec_1/subsec_1v20150795 + subsec_1v20240859.
    from lawvm.finland.oracle_versioned_children import dedup_versioned_children

    def _norm_num(t: str | None) -> str:
        return re.sub(r"\s+", " ", (t or "").replace("\xa0", " ")).strip()

    def _dedup_children(parent, child_tag: str, key_fn):
        """Remove duplicate children of `child_tag`, keeping first by key_fn."""
        seen: set[object] = set()
        for el in list(parent):
            if el.tag.split("}")[-1] != child_tag:
                continue
            key = key_fn(el)
            if key is None:
                continue
            if key in seen:
                parent.remove(el)
            else:
                seen.add(key)

    for parent in cast(
        list[etree._Element],
        root.xpath(
            './/*[local-name()="hcontainer"]'
            ' | .//*[local-name()="body"]'
            ' | .//*[local-name()="chapter"]'
            ' | .//*[local-name()="part"]'
            ' | .//*[local-name()="title"]'
        ),
    ):
        _dedup_children(
            parent,
            "section",
            lambda el: _norm_num(el.find("{*}num").text if el.find("{*}num") is not None else "") or None,
        )
    for sec in root.findall(".//{*}section"):
        dedup_versioned_children(sec, "subsection")
        for sub in sec.findall("{*}subsection"):
            dedup_versioned_children(sub, "paragraph")
    text = etree.tostring(root, method="text", encoding="unicode").strip()
    # Strip consolidated-only annotations before scoring.
    return normalize_finlex_oracle_comparison_text(text)


def get_ground_truth_tree(
    statute_id: str,
    corpus: CorpusStore | None = None,
    selector: ConsolidatedArtifactSelector | None = None,
    lang: str = "fin",
) -> etree._Element | None:
    """Return the oracle body element for *statute_id*, or None if absent.

    Uses the explicit consolidated selector (or the current default latest-
    cached/editorial selector when no selector is provided).

    Editorial containers (noteAuthorial/huomautus blocks, signatures, etc.) and
    <authorialNote> elements are stripped first so that downstream structural
    comparison, semantic projection, and section extraction never see authorial
    notes or other non-law markup as content.

    ``lang`` selects the expression lane (``"fin"`` default = existing
    behaviour; non-Finland codes read the Swedish-expression oracle).
    """
    oracle_bytes = get_ground_truth_bytes(
        statute_id, corpus=corpus, selector=selector, lang=lang
    )
    if oracle_bytes is None:
        return None
    tree = parse_corpus_xml(oracle_bytes)
    body = tree.find(".//{*}body")
    root = body if body is not None else tree
    _strip_editorial_note_containers(root)
    return body if body is not None else tree


def enumerate_statute_ids(*, readonly: bool = True) -> list[str]:
    """Enumerate every statute id in the Finlex corpus archive."""
    store = get_corpus_store(readonly=readonly)
    return list(store.list_statute_ids())
