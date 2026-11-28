"""transparent_store.py — Multi-source oracle CorpusStore for Finnish statutes.

Implements the refresh cascade described in:
  docs/TRANSPARENT_CORPUS_STORE_SPEC_2026-03-26.md

Source priority:
  1. Cached PIT-versioned XML from Finlex Open Data API (fin@YYYYNNNN)
  2. Legacy unversioned consolidated XML may still exist in old archives,
     but this backend no longer treats it as authoritative.

The HTML oracle (finlex_html.py) is used as a FRESHNESS CHECK only:
  - Compare section counts: HTML vs cached PIT XML
  - If HTML count > PIT count → PIT is stale, trigger refresh
  - HTML itself is never used as the content oracle (wrong format for replay)

Default read policy:
  - ordinary read_oracle/read_source/read_amendment calls are archive-only
  - live refresh is reserved for explicit refresh methods

Rate limiting:
  - API calls: 1 req/sec (finlex_api.py rate-limits by sleep between calls)
  - HTML calls: 1 req/sec (finlex_html.py module-level throttle)

Thread safety: Farchive uses POSIX fcntl locking for multi-process access.
All methods here are synchronous (no asyncio).

Usage:
    from lawvm.finland.transparent_store import TransparentCorpusStore
    from farchive import Farchive

    archive = Farchive("data/finlex.farchive", readonly=True)
    store = TransparentCorpusStore(archive)
    xml = store.read_oracle("2002/738")

Or via factory:
    LAWVM_CORPUS_STORE=transparent uv run lawvm diff 2002/738
"""

from typing import override

import hashlib
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, UTC
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, Unpack, cast, runtime_checkable
from collections.abc import Iterator

if TYPE_CHECKING:
    from lawvm.finland.original_enactment_source_completeness.absence import (
        CapturedOriginalPopulation,
    )

from lxml import etree

from lawvm.corpus_store import (
    CorpusStore,
    OraclePathIndexKwargs,
    oracle_url,
    statute_url,
)
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.core.source_acquisition import (
    SourceAcquisitionAssertion,
    SourceBundleAdmission,
    SourceBundlePolicy,
)
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.source_witness import DigestWitness
from lawvm.core.source_witness import SourceWitness
from lawvm.core.source_read_result import (
    SourceReadAccount,
    SourceReadClaim,
    SourceReadDisposition,
    SourceReadProducer,
    SourceReadProduced,
    SourceReadResult,
    SourceReadUnavailable,
)
from lawvm.core.stage_result import (
    NOT_ASSERTED_COVERAGE,
    AuthoritySurface,
    CoverageCertificate,
    EvidenceBundle,
    StageResult,
)
from lawvm.core.expression_account import LegalExpressionRef
from lawvm.finland.language import expression_ref_to_finlex_locator_key
from lawvm.finland.source_model import content_digest_witness
from lawvm.finland.archive_store import read_highest_versioned_member
from lawvm.finland.corpus import (
    _archive_fingerprint_token,
    _clear_consolidated_selection_memos,
    _consolidated_memo_identity,
    list_cached_consolidated_locators,
    list_cached_consolidated_pit_locators,
    list_cached_corrigendum_locators,
)
from lawvm.finland.consolidated_artifacts import (
    build_consolidated_listing_locator,
    build_missing_consolidated_locator,
    build_versioned_consolidated_main_glob,
    ConsolidatedArtifactSelector,
    parse_versioned_consolidated_main_locator,
)
from lawvm.finland.consolidated_store import (
    CachedConsolidatedArtifact,
    _reread_committed_payload,
    _xml_content_commitment,
    best_cached_consolidated_path_index,
    select_cached_consolidated_artifact,
    select_cached_consolidated_path_index,
)
from lawvm.finland.finlex_api import (
    list_consolidated_pit_versions,
    fetch_latest_consolidated,
    store_consolidated_xml,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Farchive locator scheme for the transparent store.
# PIT listings use a Finland-owned cache key; PIT XML uses the canonical
# versioned consolidated locator family from corpus_store/oracle_url().

# API base for PIT discovery (NOT the v1 list endpoint — this is the v2 REST endpoint)
_API_BASE = "https://opendata.finlex.fi/finlex/avoindata/v1/akn/fi/act/statute-consolidated"

# Max age for the PIT version listing cache (it grows monotonically, so 7 days is safe)
_PIT_LISTING_MAX_AGE_DAYS: float = 7.0

# Max age for PIT XML itself (immutable by definition — could be infinite, but
# we use 30 days to allow for rare re-publications)
_PIT_XML_MAX_AGE_DAYS: float = 30.0

# How many seconds between API requests when batch-refreshing
_API_RATE_LIMIT_SECS: float = 1.0

# User-agent for the PIT listing request (not html, so urllib is fine)
_USER_AGENT = "LawVM/0.1 (+https://lawvm.org)"

# Pattern for PIT suffix in directory listing response.
# The API returns HTML-like directory listing with entries like:
#   <a href="fin@20210680/">fin@20210680/</a>
# or plain text lines like:
#   fin@20210680/
_PIT_DIR_ENTRY_RE = re.compile(r'\bfin@(\d{8})\b')

# The unversioned Finnish source locator is used by corpus enumeration and
# missing-source validation.  Compile it once: both paths may inspect tens of
# thousands of locators during a corpus run, and this is routing syntax only.
_FINLEX_SOURCE_LOCATOR_RE = re.compile(
    r"finlex://sd/(\d{4}/[^/]+)/fin/main\.xml$"
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _utcnow_str() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _age_days(iso_ts: str) -> float:
    dt = datetime.strptime(iso_ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    return (datetime.now(UTC) - dt).total_seconds() / 86400.0


def _parse_cached_pit_listing(raw: bytes) -> list[str]:
    """Parse a cached PIT listing payload.

    Older cache entries store the raw API directory listing; newer ones store
    a newline-separated list of PIT versions.  This parser accepts both.
    """
    text = raw.decode("utf-8", errors="replace").strip()
    if not text:
        return []
    versions = _PIT_DIR_ENTRY_RE.findall(text)
    if versions:
        return sorted(set(versions), key=lambda v: int(v))
    versions = [line.strip() for line in text.splitlines() if line.strip().isdigit()]
    return sorted(set(versions), key=lambda v: int(v))


def _http_get_bytes(url: str) -> bytes | None:
    """Synchronous HTTP GET. Returns None on 404; raises RuntimeError on other errors."""
    import urllib.error
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    backoffs = (0.0, 5.0, 15.0)
    for idx, delay in enumerate(backoffs):
        if delay > 0:
            time.sleep(delay)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            if exc.code == 429 and idx + 1 < len(backoffs):
                continue
            raise RuntimeError(
                f"TransparentCorpusStore: HTTP {exc.code} for {url}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            raise RuntimeError(
                f"TransparentCorpusStore: network error for {url}: {exc}"
            ) from exc
    return None


def _source_missing_url(sid: str, lang: str = "fin") -> str:
    """Local negative-cache URL for missing source/amendment XML.

    Language-partitioned (D1): the Finnish negative-cache entry for a work must
    not suppress its Swedish source expression, and vice versa — one expression's
    absence is an expression fact, not a work fact.
    """
    return f"finlex://missing/sd/{sid}/{lang}/main.xml"


def _oracle_missing_url(sid: str) -> str:
    """Local negative-cache URL for missing consolidated/oracle XML."""
    return build_missing_consolidated_locator(sid=sid)


def _load_known_missing_sources() -> frozenset[str]:
    """Load the repo-managed permanent-404 list from data/finland/known_missing_sources.txt.

    These are statute/amendment IDs confirmed to have no source XML in the Finlex
    Open Data API. The file is updated intentionally (never auto-rewritten at runtime)
    so new genuine 404s show up as detectable additions rather than silent farchive markers.
    """
    from lawvm.corpus_store import resolve_data_path

    candidates = [
        resolve_data_path("finland", "known_missing_sources.txt"),
    ]
    for p in candidates:
        if p.exists():
            return frozenset(line.strip() for line in p.read_text(encoding="utf-8").splitlines() if line.strip())
    return frozenset()


# Loaded once at import time — safe because the file is repo-managed and read-only at runtime.
_KNOWN_MISSING_SOURCES: frozenset[str] = _load_known_missing_sources()


def is_known_missing_source(sid: str) -> bool:
    """Return True if sid is a confirmed permanent 404 in the Finlex Open Data API.

    These IDs are declared in data/finland/known_missing_sources.txt and will
    never have source XML available. Callers can use this to skip replay rather
    than letting it fail with FileNotFoundError.
    """
    return sid in _KNOWN_MISSING_SOURCES


@dataclass(frozen=True, slots=True)
class KnownMissingSourceConflict:
    """A parseable canonical source contradicts the permanent-missing registry."""

    statute_id: str
    locator: str
    content_sha256: str


class KnownMissingSourceRegistryInvalid(ValueError):
    """The permanent-missing registry suppresses present canonical source XML."""

    def __init__(self, conflicts: tuple[KnownMissingSourceConflict, ...]) -> None:
        self.conflicts = conflicts
        ids = ", ".join(conflict.statute_id for conflict in conflicts)
        super().__init__(
            "FI.KNOWN_MISSING_SOURCE_PRESENT: remove or re-adjudicate parseable "
            f"canonical source(s) in data/finland/known_missing_sources.txt: {ids}"
        )


# ---------------------------------------------------------------------------
# Source-bundle admission for staged reads
# ---------------------------------------------------------------------------
#
# Finland source/amendment XML is read EXCLUSIVELY from the Farchive cache
# (finlex://sd/... locators; see read_source/read_amendment). The conservative
# default policy admits EXACTLY that lane and nothing else — it type-carries the
# current behavior (every byte the store returns today comes from this lane) and
# changes no acceptance decision. It is NOT replay authority: an admitted source
# is footing only, never authorization to mutate legal state (the firewall stays
# in AuthoritySurface.effect_execution_authorization, which is False without an explicit
# ExecutionAuthorization). Tightening the admitted-lane set is a separate,
# escalated source-acquisition-policy decision.
_FI_FARCHIVE_SOURCE_LANE: str = "finlex_farchive_cache"

_FI_DEFAULT_SOURCE_BUNDLE_POLICY: SourceBundlePolicy = SourceBundlePolicy(
    policy_id="fi.source_bundle.farchive_cache.v0",
    jurisdiction="fi",
    admitted_source_lanes=(_FI_FARCHIVE_SOURCE_LANE,),
)


class FiStagedSourceBindingInvalid(ValueError):
    """The staged FI source carrier differs from its declared acquisition profile."""


def fi_source_bundle_admission(sid: str) -> SourceBundleAdmission:
    """Build the canonical Farchive-cache admission for one FI source artifact."""

    assertion = SourceAcquisitionAssertion(
        assertion_id=f"fi:source:{sid}",
        jurisdiction="fi",
        artifact_id=sid,
        source_lane=_FI_FARCHIVE_SOURCE_LANE,
        assertion_kind="enacted_statute_source",
        acquisition_status="cached",
    )
    return _FI_DEFAULT_SOURCE_BUNDLE_POLICY.evaluate(assertion)


def _exact_string_field(value: object, expected: str, *, field_name: str) -> None:
    if type(value) is not str or value != expected:
        raise FiStagedSourceBindingInvalid(
            f"staged FI source {field_name} differs from the canonical acquisition profile"
        )


def _exact_string_tuple_field(
    value: object,
    expected: tuple[str, ...],
    *,
    field_name: str,
) -> None:
    if (
        type(value) is not tuple
        or any(type(item) is not str for item in value)
        or value != expected
    ):
        raise FiStagedSourceBindingInvalid(
            f"staged FI source {field_name} differs from the canonical acquisition profile"
        )


def _validate_admission_detail(
    detail: object,
    expected: object,
) -> None:
    if (
        type(detail) is not FrozenDict
        or type(expected) is not FrozenDict
        or len(detail) != len(expected)
    ):
        raise FiStagedSourceBindingInvalid(
            "staged FI source admission detail differs from the canonical acquisition profile"
        )
    for key, expected_value in expected.items():
        if type(key) is not str or key not in detail:
            raise FiStagedSourceBindingInvalid(
                "staged FI source admission detail differs from the canonical acquisition profile"
            )
        value = detail[key]
        if type(value) is not type(expected_value) or value != expected_value:
            raise FiStagedSourceBindingInvalid(
                "staged FI source admission detail differs from the canonical acquisition profile"
            )
    if any(type(key) is not str or key not in expected for key in detail):
        raise FiStagedSourceBindingInvalid(
            "staged FI source admission detail differs from the canonical acquisition profile"
        )


def validate_fi_staged_source_binding(
    *,
    artifact_id: str,
    source_bytes: bytes,
    staged_source_witness: SourceWitness | DigestWitness | None,
    source_admission: SourceBundleAdmission | None,
) -> None:
    """Validate the complete FI staged-read provenance before XML acquisition.

    Two explicit profiles exist: the generic ``CorpusStore`` digest-only read
    (no admission), and the production Farchive read with its exact FI policy,
    locator, lane, and admission projection. Any other carrier shape fails loud;
    source footing remains non-executable.
    """

    if type(artifact_id) is not str or not artifact_id:
        raise FiStagedSourceBindingInvalid("FI staged source artifact id is invalid")
    if type(source_bytes) is not bytes:
        raise FiStagedSourceBindingInvalid("FI staged source value must be exactly bytes")
    if type(staged_source_witness) is not SourceWitness:
        raise FiStagedSourceBindingInvalid(
            "FI staged source witness must be exactly SourceWitness"
        )

    witness = staged_source_witness
    try:
        _exact_string_field(
            witness.source_role,
            "amendment_source_xml",
            field_name="witness source role",
        )
        _exact_string_field(
            witness.artifact_id,
            artifact_id,
            field_name="witness artifact id",
        )
        if type(witness.digest) is not DigestWitness:
            raise FiStagedSourceBindingInvalid(
                "FI staged source witness must carry an exact DigestWitness"
            )
        _exact_string_field(
            witness.digest.digest_algorithm,
            "sha256",
            field_name="witness digest algorithm",
        )
        _exact_string_field(
            witness.digest.digest,
            hashlib.sha256(source_bytes).hexdigest(),
            field_name="witness content digest",
        )
        for field_name, value in (
            ("witness source unit id", witness.source_unit_id),
            ("witness version id", witness.version_id),
            ("witness source path", witness.source_path),
            ("witness bounded preview", witness.bounded_preview),
        ):
            _exact_string_field(value, "", field_name=field_name)
        if witness.preview_digest is not None:
            raise FiStagedSourceBindingInvalid(
                "FI staged source witness unexpectedly carries a preview digest"
            )
        if type(witness.metadata) is not FrozenDict or witness.metadata:
            raise FiStagedSourceBindingInvalid(
                "FI staged source witness metadata differs from the canonical empty profile"
            )

        if source_admission is None:
            _exact_string_field(witness.locator, "", field_name="witness locator")
            _exact_string_field(witness.source_lane, "", field_name="witness source lane")
            return

        if type(source_admission) is not SourceBundleAdmission:
            raise FiStagedSourceBindingInvalid(
                "FI staged source admission must be exactly SourceBundleAdmission"
            )
        expected = fi_source_bundle_admission(artifact_id)
        admission = source_admission
        _exact_string_field(
            witness.locator,
            statute_url(artifact_id),
            field_name="witness locator",
        )
        _exact_string_field(
            witness.source_lane,
            _FI_FARCHIVE_SOURCE_LANE,
            field_name="witness source lane",
        )
        if type(admission.admitted) is not bool or admission.admitted is not True:
            raise FiStagedSourceBindingInvalid(
                "FI staged source admission is not the canonical admitted verdict"
            )
        for field_name, value, expected_value in (
            ("assertion_id", admission.assertion_id, expected.assertion_id),
            (
                "admission_status",
                admission.admission_status,
                expected.admission_status,
            ),
            ("policy_id", admission.policy_id, expected.policy_id),
            ("source_lane", admission.source_lane, expected.source_lane),
            ("safe_default", admission.safe_default, expected.safe_default),
        ):
            _exact_string_field(
                value,
                expected_value,
                field_name=f"admission {field_name}",
            )
        for field_name, value, expected_value in (
            (
                "missing_attestation_kinds",
                admission.missing_attestation_kinds,
                expected.missing_attestation_kinds,
            ),
            (
                "blocking_attestation_ids",
                admission.blocking_attestation_ids,
                expected.blocking_attestation_ids,
            ),
            (
                "forbidden_shortcuts",
                admission.forbidden_shortcuts,
                expected.forbidden_shortcuts,
            ),
        ):
            _exact_string_tuple_field(
                value,
                expected_value,
                field_name=f"admission {field_name}",
            )
        _validate_admission_detail(admission.detail, expected.detail)
    except AttributeError as exc:
        raise FiStagedSourceBindingInvalid(
            "FI staged source carrier is missing a required provenance field"
        ) from exc


# ---------------------------------------------------------------------------
# FreshnessReport
# ---------------------------------------------------------------------------

@dataclass
class StatuteFreshness:
    """Freshness record for one statute."""
    sid: str
    source: str          # "api_pit | not_found"
    pit_version: str     # e.g. "20210680", or "" if none
    last_seen: str       # ISO timestamp of latest observation, or ""
    age_days: float      # days since last_seen, or -1.0
    section_count_xml: int | None   # from XML oracle
    section_count_html: int | None  # from HTML (freshness check)
    stale: bool          # True if HTML count > XML count or age > threshold


@dataclass
class FreshnessReport:
    """Aggregated freshness across all statutes."""
    total: int = 0
    fresh: int = 0
    stale: int = 0
    no_pit: int = 0
    zip_only: int = 0
    not_found: int = 0
    rows: list[StatuteFreshness] = field(default_factory=list)

    def print_summary(self, file=None) -> None:
        if file is None:
            file = sys.stderr
        print(f"Freshness report: {self.total} statutes", file=file)
        print(f"  FRESH:    {self.fresh}", file=file)
        print(f"  STALE:    {self.stale}", file=file)
        print(f"  NO_PIT:   {self.no_pit}", file=file)
        print(f"  MISSING:  {self.not_found}", file=file)


# ---------------------------------------------------------------------------
# TransparentCorpusStore
# ---------------------------------------------------------------------------


def _fin_at_locator_version(url: str) -> int:
    """Numeric ``fin@`` version already present on a locator, else -1."""
    matched = re.search(r"/fin@(\d+)/", url)
    if matched is None:
        return -1
    return int(matched.group(1))


def _pit_locator_for_selected_version(
    archive: object,
    sid: str,
    selected_locator: str,
) -> str:
    """Pick the pit locator with the selected version id. Do not read members."""
    parts = parse_versioned_consolidated_main_locator(selected_locator)
    selected_version = parts.version if parts is not None else ""
    if not selected_version:
        return selected_locator
    chosen = ""
    for url in list_cached_consolidated_pit_locators(cast(Any, archive), sid):
        candidate = parse_versioned_consolidated_main_locator(url)
        if candidate is None or candidate.version != selected_version:
            continue
        if url == selected_locator:
            return url
        if not chosen:
            chosen = url
    return chosen or selected_locator


@runtime_checkable
class _ClosableArchive(Protocol):
    """The optional lifecycle seam accepted by test/archive adapters."""

    def close(self) -> None: ...


class TransparentCorpusStore(CorpusStore):
    """Farchive-backed oracle CorpusStore for Finnish statutes.

    read_oracle(sid) cascade:
      1. Return cached PIT XML if fresh (< pit_xml_max_age_days old).
      2. Discover available PIT versions from the API directory listing.
      3. Fetch the highest-numbered PIT XML and cache it.
      4. Stale cached PIT as last resort.

    read_source / read_amendment read from Farchive (finlex://sd/... locators).
    list_statute_ids derives from Farchive locators.
    oracle_path_index reports the best oracle URL for each SID.
    """

    def __init__(
        self,
        archive: Any,
        cache_only: bool = False,
        pit_listing_max_age_days: float = _PIT_LISTING_MAX_AGE_DAYS,
        pit_xml_max_age_days: float = _PIT_XML_MAX_AGE_DAYS,
        api_rate_limit_secs: float = _API_RATE_LIMIT_SECS,
        verbose: bool = False,
    ) -> None:
        """Create a TransparentCorpusStore.

        Args:
            archive: Farchive for caching PIT XMLs and source/amendment XMLs.
                     Source/amendment XMLs (finlex://sd/...) live in the same DB.
            cache_only: If True, never fetch live from Finlex; use cached
                          archive content only.
            pit_listing_max_age_days: How old a PIT listing can be before
                          re-fetching. Default 7 days.
            pit_xml_max_age_days: How old a cached PIT XML can be before
                          re-fetching. Default 30 days.
            api_rate_limit_secs: Minimum seconds between API requests.
            verbose: If True, print fetch activity to stderr.
        """
        self._archive = archive
        self._cache_only = cache_only
        # All source/amendment XMLs live in the same Farchive DB via finlex://sd/... locators.
        self._listing_max_age_h = pit_listing_max_age_days * 24.0
        self._pit_xml_max_age_h = pit_xml_max_age_days * 24.0
        self._api_delay = api_rate_limit_secs
        self._verbose = verbose
        self._last_api_call: float = 0.0
        self._oracle_index_cache: dict[str, str] | None = None
        self._oracle_index_fingerprint: tuple[str, str, str] | None = None
        self._selected_pit_cache: dict[
            tuple[str, str, tuple[str, str, str, str, tuple[str, str, str]]],
            tuple[str, str, bytes] | None,
        ] = {}
        # Registry validation runs before every corpus-wide source scan. Keep
        # the successful check cheap on repeated scans, while retaining exact
        # invalidation when a relevant canonical source digest or the
        # repo-managed registry object changes.
        self._known_missing_validation_signature: tuple[
            tuple[str, str], ...
        ] | None = None
        self._known_missing_validation_registry: frozenset[str] | None = None

    def clear_replay_caches(self) -> None:
        """Release selected PIT locators retained by one replay's path.

        ``_selected_pit_cache`` is deliberately a per-store read-through cache
        so repeated oracle reads during one replay do not rescan the archive.
        Its values are locator, version, and content commitment, not XML
        payloads, but the replay boundary still owns their lifetime so a worker
        does not accumulate one entry for every statute.  The archive remains
        the durable cache and no semantic state is lost.
        """

        self._selected_pit_cache.clear()

    # ------------------------------------------------------------------
    # Rate limiting
    # ------------------------------------------------------------------

    def _rate_limit(self) -> None:
        elapsed = time.monotonic() - self._last_api_call
        if elapsed < self._api_delay:
            time.sleep(self._api_delay - elapsed)
        self._last_api_call = time.monotonic()

    # ------------------------------------------------------------------
    # PIT discovery
    # ------------------------------------------------------------------

    def _pit_listing_locator(self, year: str, num: str) -> str:
        return build_consolidated_listing_locator(f"{year}/{num}")

    def _discover_pit_versions(self, year: str, num: str) -> list[str]:
        """Return available PIT amendment-id labels (e.g. ['20210680', '20230142']).

        Fetches the paginated OpenAPI consolidated collection and parses
        Finnish fin@YYYYNNNN amendment-id entries. Results are cached for
        pit_listing_max_age_days.

        Returns empty list if the statute has no PIT versions.
        """
        locator = self._pit_listing_locator(year, num)

        # Return cached listing if fresh enough
        if self._archive.has(locator, max_age_hours=self._listing_max_age_h):
            raw = self._archive.get(locator)
            if raw is not None:
                return _parse_cached_pit_listing(raw)

        # Fetch live listing via the OpenAPI consolidated collection.
        if self._verbose:
            print(f"[TransparentStore] Listing PITs: {year}/{num}", file=sys.stderr)
        try:
            versions = list_consolidated_pit_versions(year, num)
        except RuntimeError as exc:
            if self._verbose:
                print(f"[TransparentStore] Listing failed: {exc}", file=sys.stderr)
            stale = self._archive.get(locator)
            if stale is not None:
                return _parse_cached_pit_listing(stale)
            return []

        payload = ("\n".join(versions) + ("\n" if versions else "")).encode("utf-8")
        self._archive.store(locator, payload, storage_class="text")
        if self._verbose:
            print(
                f"[TransparentStore] Found {len(versions)} PIT versions for {year}/{num}",
                file=sys.stderr,
            )
        return versions

    # ------------------------------------------------------------------
    # PIT XML fetch
    # ------------------------------------------------------------------

    def _fetch_pit_xml(self, year: str, num: str, pit_version: str, lang: str = "fin") -> bytes | None:
        """Fetch one PIT XML from the API using its amendment-id label. Returns None on 404."""
        # Try without /main.xml first (some API endpoints only serve the bare URL),
        # then fall back to /main.xml for endpoints that require it.
        url = f"{_API_BASE}/{year}/{num}/{lang}@{pit_version}"
        self._rate_limit()
        if self._verbose:
            print(f"[TransparentStore] Fetching PIT XML: {url}", file=sys.stderr)
        try:
            return _http_get_bytes(url)
        except RuntimeError as exc:
            if self._verbose:
                print(f"[TransparentStore] PIT fetch failed: {exc}", file=sys.stderr)
            return None

    # ------------------------------------------------------------------
    # Internal oracle refresh
    # ------------------------------------------------------------------

    def _cached_selected_pit(
        self,
        year: str,
        num: str,
        selector: ConsolidatedArtifactSelector | None = None,
        lang: str = "fin",
    ) -> tuple[bytes, str, str] | None:
        """Return (xml_bytes, embedded_version_tag, locator) for the selected PIT.

        The cache stores the selected locator, version tag, and the content
        commitment of the bytes selection bound. It does not retain the XML.
        A warm reread must present that same commitment. A missing or different
        payload is not that selection; the consolidated store then reselects
        or refuses, which is the cold-path rule.
        """
        sid = f"{year}/{num}"
        cache_key = (sid, lang, _consolidated_memo_identity(selector, self))
        if cache_key in self._selected_pit_cache:
            cached = self._selected_pit_cache[cache_key]
            if cached is None:
                return None
            locator, version_tag, commitment = cached
            rebound = _reread_committed_payload(
                self._archive,
                CachedConsolidatedArtifact(
                    sid=sid,
                    locator=locator,
                    canonical_locator=locator,
                    xml=b"",
                    version_tag=version_tag,
                    date_consolidated=None,
                    content_commitment=commitment,
                ),
            )
            if rebound is not None:
                return rebound.xml, rebound.version_tag, rebound.locator
            # The bytes at the locator are no longer the selected document.
            # Drop the entry and reselect so a changed payload cannot keep
            # the previous version tag.
            self._selected_pit_cache.pop(cache_key, None)
        artifact = select_cached_consolidated_artifact(
            self._archive,
            sid,
            selector=selector,
            lang=lang,
        )
        if artifact is None:
            self._selected_pit_cache[cache_key] = None
            return None
        observed = _xml_content_commitment(artifact.xml)
        commitment = artifact.content_commitment or observed
        if observed != commitment:
            return None
        self._selected_pit_cache[cache_key] = (
            artifact.locator,
            artifact.version_tag,
            commitment,
        )
        return artifact.xml, artifact.version_tag, artifact.locator

    def _invalidate_consolidated_selection_caches(self) -> None:
        """Drop locators chosen before a source refresh or a new archive fingerprint."""
        self._selected_pit_cache.clear()
        self._oracle_index_cache = None
        self._oracle_index_fingerprint = None
        _clear_consolidated_selection_memos(self)

    def _refresh_oracle(self, sid: str) -> bytes | None:
        """Run the refresh cascade for one statute.

        Returns the best available XML bytes, or None if nothing is available.
        Side effects: stores fetched XML in the archive.
        """
        year, num = sid.split("/", 1)
        self._invalidate_consolidated_selection_caches()

        # Step 1: Select the best comparable PIT from the API collection.
        xml, best_pit = fetch_latest_consolidated(year, num)
        if xml is not None and best_pit:
            locator = oracle_url(sid, version=best_pit)

            # Already cached this exact PIT? Return it directly.
            if self._archive.has(locator):
                data = self._archive.get(locator)
                if data is not None:
                    if self._verbose:
                        print(
                            f"[TransparentStore] {sid}: using cached PIT {best_pit}",
                            file=sys.stderr,
                        )
                    return data

            store_consolidated_xml(
                self._archive,
                sid,
                xml,
                requested_locator=locator,
                storage_class="xml",
            )
            self._invalidate_consolidated_selection_caches()
            if self._verbose:
                print(
                    f"[TransparentStore] {sid}: stored PIT {best_pit} "
                    f"({len(xml):,} bytes)",
                    file=sys.stderr,
                )
            return xml

        # Step 3: Return stale cached PIT if available (better than nothing)
        urls = list_cached_consolidated_pit_locators(self._archive, sid)
        if urls:
            artifact = select_cached_consolidated_artifact(
                self._archive,
                sid,
                selector=ConsolidatedArtifactSelector.latest_cached_editorial(),
            )
            if artifact is not None:
                if self._verbose:
                    print(
                        f"[TransparentStore] {sid}: using stale cached PIT (no fresh available)",
                        file=sys.stderr,
                    )
                return artifact.xml

        return None

    def _fetch_source_xml(self, sid: str) -> bytes | None:
        from lawvm.corpus_store import statute_url
        from lawvm.finland.finlex_api import fetch_statute_xml

        year, num = sid.split("/", 1)
        data = fetch_statute_xml(year, num, doc_type="statute", lang_version="fin@")
        if data is not None:
            self._archive.store(statute_url(sid), data, storage_class="xml")
            if self._verbose:
                print(f"[TransparentStore] {sid}: cached source XML via API", file=sys.stderr)
        else:
            # Persist a local negative cache so the same historical miss does not
            # fan out into repeated API requests on every bench run.
            self._archive.store(_source_missing_url(sid), b"404", storage_class="text")
            if self._verbose:
                print(f"[TransparentStore] {sid}: cached missing-source marker", file=sys.stderr)
        return data

    # ------------------------------------------------------------------
    # CorpusStore interface
    # ------------------------------------------------------------------

    @override
    def read_oracle(self, sid: str) -> bytes | None:
        """Return best cached consolidated XML for sid.

        Ordinary reads are archive-only. PIT XML is treated as immutable once
        cached, so read_oracle never refreshes it opportunistically.

        The default selection route is explicit: latest cached/editorial
        consolidated artifact by embedded payload identity, not by raw path
        suffix.
        """
        cached = self.select_oracle(
            sid,
            ConsolidatedArtifactSelector.latest_cached_editorial(),
        )
        if cached is not None:
            return cached

        if self._archive.has(_oracle_missing_url(sid)):
            return None

        return None

    def select_oracle(
        self,
        sid: str,
        selector: ConsolidatedArtifactSelector,
        lang: str = "fin",
    ) -> bytes | None:
        """Return the consolidated oracle selected by an explicit selector.

        ``lang`` is the Finlex archive language code (``fin`` default preserves
        the legacy Finnish behaviour); expression-aware callers thread the
        resolved code so oracle selection never crosses languages.
        """
        year, num = sid.split("/", 1)
        cached = self._cached_selected_pit(year, num, selector=selector, lang=lang)
        if cached is not None:
            return cached[0]
        return None

    @override
    def read_source(self, sid: str) -> bytes | None:
        """Read original enacted statute XML.

        Thin value-only wrapper over :meth:`read_source_staged`: returns just the
        produced bytes (or None) so the ~30 bare consumers remain byte-identical.
        The staged form is total and carries the constructor-distinct
        unavailable terminal plus the content-witness/bundle-admission account.
        """
        result = self.read_source_staged(sid)
        if isinstance(result.value, SourceReadProduced):
            return result.value.data
        if result.value.disposition is not SourceReadDisposition.SOURCE_NOT_PRESENT:
            raise OSError(result.value.reason)
        return None

    def read_source_for_internal_scan(self, sid: str) -> bytes | None:
        """Read source bytes for non-authoritative corpus-wide scan indexes.

        This bypasses staged witness/admission construction deliberately. It is
        only for read-only scans whose typed output carries its own witness rows
        and never treats the source wrapper as replay authority.
        """
        return self._read_source_bytes(sid)

    def iter_source_bytes_for_internal_scan(
        self,
        *,
        min_year: int | None = None,
    ) -> Iterator[tuple[str, bytes]]:
        """Yield current source XML bytes for corpus-wide read-only scan indexes.

        This is the bulk form of :meth:`read_source_for_internal_scan`.  It uses
        the source-locator index once, then reads each content digest directly,
        avoiding one locator-resolution query per statute while preserving the
        same archive-only source surface.
        """
        where = "locator LIKE ? AND observed_until IS NULL"
        params: tuple[object, ...] = ("finlex://sd/%/fin/main.xml",)
        if min_year is not None:
            where += " AND locator >= ?"
            params = (*params, f"finlex://sd/{min_year:04d}/")
        self.validate_known_missing_source_registry()
        rows = self._archive._conn.execute(
            "SELECT locator, digest FROM locator_span "
            f"WHERE {where} "
            "ORDER BY locator",
            params,
        ).fetchall()

        for locator, digest in rows:
            m = _FINLEX_SOURCE_LOCATOR_RE.match(str(locator))
            if m is None:
                continue
            sid = m.group(1)
            if sid in _KNOWN_MISSING_SOURCES:
                continue
            data = self._archive.read(str(digest))
            if data is not None:
                yield sid, data

    def validate_known_missing_source_registry(self) -> None:
        """Reject a permanent-missing claim contradicted by canonical XML.

        Corpus enumeration calls this before honoring the negative registry, so
        an acquired source cannot silently disappear from a census. Malformed
        bytes do not refute a claim that *parseable source XML* is unavailable;
        their parse failure remains owned by the ordinary acquisition lane.
        """

        rows = self._archive._conn.execute(
            "SELECT locator, digest FROM locator_span "
            "WHERE locator LIKE ? AND observed_until IS NULL "
            "ORDER BY locator",
            ("finlex://sd/%/fin/main.xml",),
        ).fetchall()
        known_rows: list[tuple[str, str, str]] = []
        for locator, digest in rows:
            match = _FINLEX_SOURCE_LOCATOR_RE.match(str(locator))
            if match is None or match.group(1) not in _KNOWN_MISSING_SOURCES:
                continue
            known_rows.append((match.group(1), str(locator), str(digest)))

        signature = tuple((locator, digest) for _, locator, digest in known_rows)
        if (
            self._known_missing_validation_signature == signature
            and self._known_missing_validation_registry is _KNOWN_MISSING_SOURCES
        ):
            return

        conflicts: list[KnownMissingSourceConflict] = []
        for statute_id, locator, digest in known_rows:
            data = self._archive.read(digest)
            if data is None:
                continue
            try:
                parse_corpus_xml(data)
            except etree.XMLSyntaxError:
                continue
            conflicts.append(
                KnownMissingSourceConflict(
                    statute_id=statute_id,
                    locator=str(locator),
                    content_sha256=hashlib.sha256(data).hexdigest(),
                )
            )
        if conflicts:
            raise KnownMissingSourceRegistryInvalid(tuple(conflicts))
        self._known_missing_validation_signature = signature
        self._known_missing_validation_registry = _KNOWN_MISSING_SOURCES

    def _read_source_bytes(self, sid: str, lang: str = "fin") -> bytes | None:
        """Read original enacted statute XML bytes (Farchive cache only).

        Live source fetch is reserved for explicit refresh_source() calls.
        A present canonical archive artifact takes precedence over the
        repo-managed permanent-404 list. The list is negative evidence only; it
        must never suppress source bytes that have subsequently been acquired.

        ``lang`` is the Finlex archive code (``fin``/``swe``). The expression-
        aware surface (:meth:`read_source_expression`) threads the language so a
        Swedish source expression resolves to ``finlex://sd/.../swe/main.xml``.
        """
        from lawvm.corpus_store import statute_url
        url = statute_url(sid, lang)
        # Check archive (source/amendment XMLs live under finlex://sd/... locators)
        data = self._archive.get(url)
        if data is not None:
            return data
        if sid in _KNOWN_MISSING_SOURCES:
            return None
        if self._archive.has(_source_missing_url(sid, lang)):
            return None

        return None

    def read_source_staged(self, sid: str) -> SourceReadResult:
        """Read enacted XML as one total, profile-bound source-read result.

        The Farchive locator/lane and the existing admission policy are carried
        in the immutable claim/account.  An absent artifact is a typed terminal,
        not an outer ``None``; present empty bytes remain ``SourceReadProduced``.
        Source admission is footing only and never replay authority.
        """
        try:
            source_bytes = self._read_source_bytes(sid)
        except OSError as exc:
            return SourceReadResult.unavailable_for(
                request_id=sid,
                disposition=SourceReadDisposition.PROVIDER_READ_FAILURE,
                reason=(
                    "Finlex Farchive provider raised OSError at the staged read boundary: "
                    f"{type(exc).__name__}: {str(exc)[:300]}"
                )[:400],
                provider_profile_id=_FI_DEFAULT_SOURCE_BUNDLE_POLICY.policy_id,
                producer_id="TransparentCorpusStore.read_source_staged",
                producer_revision=_FI_DEFAULT_SOURCE_BUNDLE_POLICY.policy_id,
                locator=statute_url(sid),
                source_lane=_FI_FARCHIVE_SOURCE_LANE,
            )
        witnessed = self._read_with_witness(
            source_bytes,
            sid,
            "amendment_source_xml",
            locator=statute_url(sid),
            source_lane=_FI_FARCHIVE_SOURCE_LANE,
        )
        if witnessed is None:
            value = SourceReadUnavailable(
                disposition=SourceReadDisposition.SOURCE_NOT_PRESENT,
                reason="the requested Finlex Farchive source locator was absent",
            )
            evidence = EvidenceBundle()
            authority = AuthoritySurface()
        else:
            data, witness = witnessed
            value = SourceReadProduced(data=data)
            admission = self._source_bundle_admission(sid)
            evidence = EvidenceBundle((witness,))
            authority = AuthoritySurface(source_admission=admission)
        claim = SourceReadClaim(
            request_id=sid,
            source_role="amendment_source_xml",
            provider_profile_id=_FI_DEFAULT_SOURCE_BUNDLE_POLICY.policy_id,
            locator=statute_url(sid),
            source_lane=_FI_FARCHIVE_SOURCE_LANE,
        )
        account = SourceReadAccount(
            request_population_id=claim.request_population_id(),
            terminal_disposition=(
                SourceReadDisposition.PRODUCED
                if isinstance(value, SourceReadProduced)
                else value.disposition
            ),
            evidence=evidence,
            residuals=(),
            findings=(),
            coverage=CoverageCertificate(
                unit="source_request",
                total=1,
                owned=1,
                benign=0,
                residual=0,
                violation=0,
                totality_claimed=True,
            ),
            authority=authority,
        )
        return SourceReadResult(
            claim=claim,
            producer=SourceReadProducer(
                producer_id="TransparentCorpusStore.read_source_staged",
                producer_revision=_FI_DEFAULT_SOURCE_BUNDLE_POLICY.policy_id,
            ),
            value=value,
            account=account,
        )

    @staticmethod
    def _source_bundle_admission(sid: str) -> SourceBundleAdmission:
        """Admit one Farchive-cache source read under the conservative policy.

        Type-carries current behavior: every byte the store returns comes from the
        Farchive cache lane, which the default policy admits. Admission is source
        footing, never replay authority.
        """
        return fi_source_bundle_admission(sid)

    @override
    def read_amendment(self, sid: str) -> bytes | None:
        """Read amendment act XML.

        Checks Farchive cache only. Live amendment fetch is reserved for
        explicit refresh_source() calls.
        Present canonical bytes take precedence over the permanent-404 list.
        """
        from lawvm.corpus_store import statute_url
        url = statute_url(sid)
        data = self._archive.get(url)
        if data is not None:
            return data
        if sid in _KNOWN_MISSING_SOURCES:
            return None
        if self._archive.has(_source_missing_url(sid)):
            return None

        return None

    @override
    def read_locator(self, locator: str) -> bytes | None:
        return self._archive.get(locator)

    def capture_original_source_population(self, work_id: str) -> CapturedOriginalPopulation:
        """Archive-only original capture; no refresh, fallback or new source."""
        from lawvm.finland.archive_store import capture_original_source_population

        return capture_original_source_population(self._archive, work_id)

    def supports_original_source_capture(self) -> bool:
        """Only the real Farchive backend provides a read snapshot."""
        from farchive import Farchive

        return type(self._archive) is Farchive

    # ------------------------------------------------------------------
    # Expression-aware source access (QA3 §10 Tranche 3 — D1)
    # ------------------------------------------------------------------
    #
    # Additive Finland-store surface for the bilingual program. The legacy
    # ``read_source``/``read_oracle``/``read_attachment_media`` methods remain
    # Finnish-language wrappers (0-delta). These new methods resolve a
    # ``LegalExpressionRef`` (work + language) to a Finlex archive locator via
    # ``lawvm.finland.language``; the archive SID remains a locator key, never a
    # work identity. All reads are archive-only (the deterministic offline lane);
    # live refresh stays Finnish-scoped and explicit.

    def read_source_expression(self, ref: LegalExpressionRef) -> bytes | None:
        """Read original enacted statute XML for one expression (archive only).

        Returns None when that expression's source is absent. An absent Swedish
        expression is an expression fact: the Finnish negative cache for the same
        work never suppresses it (language-partitioned negative cache).
        """
        sid, lang = expression_ref_to_finlex_locator_key(ref)
        return self._read_source_bytes(sid, lang=lang)

    def read_source_expression_staged(self, ref: LegalExpressionRef) -> StageResult[bytes] | None:
        """Read one expression's source as a typed :class:`StageResult`.

        Mirrors :meth:`read_source_staged` for the language-aware surface: on a
        present read the account carries the content-addressed source witness and
        the conservative Farchive-cache bundle admission (footing, never replay
        authority). ``coverage`` is :data:`NOT_ASSERTED_COVERAGE` (anonymous zeros
        are not a clean totality claim) and there are no residuals on success —
        the same fail-loud contract as the legacy staged read.
        """
        sid, lang = expression_ref_to_finlex_locator_key(ref)
        witnessed = self._read_with_witness(
            self._read_source_bytes(sid, lang=lang),
            sid,
            "amendment_source_xml",
            locator=statute_url(sid, lang),
            source_lane=_FI_FARCHIVE_SOURCE_LANE,
        )
        if witnessed is None:
            return None
        data, witness = witnessed
        admission = self._source_bundle_admission(sid)
        return StageResult(
            value=data,
            evidence=EvidenceBundle((witness,)),
            coverage=NOT_ASSERTED_COVERAGE,
            authority=AuthoritySurface(source_admission=admission),
        )

    def read_oracle_expression(
        self,
        ref: LegalExpressionRef,
        selector: ConsolidatedArtifactSelector | None = None,
    ) -> bytes | None:
        """Read the best cached consolidated oracle for one expression.

        ``selector`` is the payload-identity selector from
        ``consolidated_artifacts`` (latest editorial by default). Selection is
        restricted to artifacts whose Finlex archive language matches the
        expression — a ``swe`` PIT never falls back to a ``fin`` PIT even when
        the Swedish one is absent. A FRBR-language mismatch between the requested
        expression and the cached artifact's embedded identity is reported by
        :meth:`read_oracle_expression_with_info`, not silently accepted.
        """
        sid, lang = expression_ref_to_finlex_locator_key(ref)
        return self.select_oracle(sid, selector or ConsolidatedArtifactSelector.latest_cached_editorial(), lang=lang)

    def read_oracle_expression_with_info(
        self,
        ref: LegalExpressionRef,
        selector: ConsolidatedArtifactSelector | None = None,
    ) -> tuple[bytes | None, str]:
        """Return (oracle bytes, embedded_version_tag) for one expression.

        The second element is the embedded keeper version tag when the artifact
        carries one, else ``""``. Language isolation is enforced exactly as in
        :meth:`read_oracle_expression`; a requested-SV/FI-mismatch never selects
        across languages.
        """
        sid, lang = expression_ref_to_finlex_locator_key(ref)
        year, num = sid.split("/", 1)
        selected = self._cached_selected_pit(
            year,
            num,
            selector=selector or ConsolidatedArtifactSelector.latest_cached_editorial(),
            lang=lang,
        )
        if selected is None:
            return None, ""
        return selected[0], selected[1]

    def list_expression_versions(self, ref: LegalExpressionRef) -> tuple[str, ...]:
        """List cached keeper version tags for one expression (archive only).

        Tags are treated as opaque :term:`KeeperTemporalVersionId` values (QA3
        A1) — no event semantics are assumed here; the snapshot-to-event resolver
        (Tranche 4) assigns those. The union comes from the cached PIT listing
        and the cached ``sd-cons`` artifacts for exactly this sid+language.
        Deterministic and offline: nothing is fetched when the archive lacks it.
        """
        sid, lang = expression_ref_to_finlex_locator_key(ref)
        year, num = sid.split("/", 1)
        tags: set[str] = set()
        listing_locator = self._pit_listing_locator(year, num)
        if self._archive.has(listing_locator):
            raw = self._archive.get(listing_locator)
            if raw is not None:
                tags.update(_parse_cached_pit_listing(raw))
        for locator in self._archive.locators(
            build_versioned_consolidated_main_glob(sid=sid, lang=lang)
        ):
            parts = parse_versioned_consolidated_main_locator(locator, lang=lang)
            if parts is not None and parts.version:
                tags.add(parts.version)
        return tuple(sorted(tags))

    def read_expression_attachment(
        self,
        ref: LegalExpressionRef,
        filename: str,
    ) -> bytes | None:
        """Read an attachment (PDF/media) for one expression.

        Tries the versioned ``sd-cons`` media family first, then the unversioned
        ``sd/`` media locator, both restricted to the expression's language.
        """
        sid, lang = expression_ref_to_finlex_locator_key(ref)
        pattern = f"finlex://sd-cons/{sid}/{lang}@%/media/{filename}"
        best_data: bytes | None = None
        best_pit = -2
        for url in self._archive.locators(pattern):
            m = re.search(rf"/{lang}@(\d+)/", url)
            pit_key = int(m.group(1)) if m else -1
            if pit_key > best_pit:
                data = self._archive.get(url)
                if data is not None:
                    best_pit = pit_key
                    best_data = data
        if best_data is not None:
            return best_data
        return self._archive.get(f"finlex://sd/{sid}/{lang}/media/{filename}")

    def read_source_witness(self, sid: str) -> tuple[bytes, SourceWitness] | None:
        """Return source XML bytes paired with a content-addressed witness.

        The witness carries a sha256 ``DigestWitness`` computed from the actual
        artifact bytes (never from ``sid``), so callers that need to prove source
        identity get a content hash rather than reconstructing it from a name.
        Returns None when the read is absent (same as ``read_source``).
        """
        return self._read_with_witness(
            self.read_source(sid),
            sid,
            "amendment_source_xml",
            locator=statute_url(sid),
            source_lane=_FI_FARCHIVE_SOURCE_LANE,
        )

    def read_amendment_witness(self, sid: str) -> tuple[bytes, SourceWitness] | None:
        """Return amendment XML bytes paired with a content-addressed witness."""
        return self._read_with_witness(
            self.read_amendment(sid),
            sid,
            "amendment_source_xml",
            locator=statute_url(sid),
            source_lane=_FI_FARCHIVE_SOURCE_LANE,
        )

    def read_oracle_witness(self, sid: str) -> tuple[bytes, SourceWitness] | None:
        """Return oracle XML bytes paired with a content-addressed witness."""
        return self._read_with_witness(
            self.read_oracle(sid), sid, "consolidated_oracle_xml"
        )

    @staticmethod
    def _read_with_witness(
        data: bytes | None,
        sid: str,
        source_role: str,
        *,
        locator: str = "",
        source_lane: str = "",
    ) -> tuple[bytes, SourceWitness] | None:
        if data is None:
            return None
        witness = SourceWitness(
            source_role=source_role,
            artifact_id=sid,
            digest=content_digest_witness(data),
            locator=locator,
            source_lane=source_lane,
        )
        return data, witness

    @override
    def read_media(self, sid: str, filename: str) -> bytes | None:
        """Read media blob. Not cached in Farchive; always returns None."""
        return None

    @override
    def read_corrigendum_media(self, sid: str, filename: str) -> bytes | None:
        """Read consolidated corrigendum PDF from the corpus store."""
        urls = list_cached_corrigendum_locators(self._archive, sid, filename)
        return read_highest_versioned_member(
            self._archive,
            urls,
            _fin_at_locator_version,
        )

    @override
    def read_attachment_media(self, sid: str, filename: str) -> bytes | None:
        """Read attachment PDF — tries sd-cons (versioned) then sd/ (original)."""
        pattern = f"finlex://sd-cons/{sid}/fin@%/media/{filename}"
        urls = self._archive.locators(pattern)
        best_data = read_highest_versioned_member(
            self._archive,
            urls,
            _fin_at_locator_version,
        )
        if best_data is not None:
            return best_data
        return self._archive.get(f"finlex://sd/{sid}/fin/media/{filename}")

    @override
    def list_statute_ids(self) -> list[str]:
        """List all statute IDs present in the Farchive (source XMLs)."""
        sids: list[str] = []
        for locator in self._archive.locators("finlex://sd/%/fin/main.xml"):
            m = re.match(r'finlex://sd/(\d{4}/[^/]+)/fin/main\.xml$', locator)
            if m:
                sids.append(m.group(1))
        return sids

    def list_expression_statute_ids(self, language: str = "fi") -> list[str]:
        """List source works present in the requested Finlex language lane.

        The historical ``list_statute_ids`` API is Finnish-only.  Keep that
        API stable while giving bilingual corpus enumeration an explicit
        ``fi``/``sv`` boundary backed by the archive locators themselves.
        """
        from lawvm.finland.language import canonical_finlex_language_code

        code = canonical_finlex_language_code(language)
        sids: list[str] = []
        for locator in self._archive.locators(f"finlex://sd/%/{code}/main.xml"):
            match = re.match(rf"finlex://sd/(\d{{4}}/[^/]+)/{re.escape(code)}/main\.xml$", locator)
            if match:
                sids.append(match.group(1))
        return sids

    @override
    def oracle_path_index(
        self, **kwargs: Unpack[OraclePathIndexKwargs]
    ) -> dict[str, str]:
        """Return {sid -> best oracle identifier}.

        Embedded XML identity wins over the path suffix when both exist.
        """
        selector = kwargs.get("selector")
        if (
            selector is None
            or selector == ConsolidatedArtifactSelector.latest_cached_editorial()
        ):
            token = _archive_fingerprint_token(self)
            if (
                self._oracle_index_cache is not None
                and self._oracle_index_fingerprint == token
            ):
                return self._oracle_index_cache
            result = best_cached_consolidated_path_index(self._archive)
            self._oracle_index_cache = dict(result)
            self._oracle_index_fingerprint = token
            return self._oracle_index_cache

        return select_cached_consolidated_path_index(
            self._archive,
            selector=cast(ConsolidatedArtifactSelector, selector),
        )

    @override
    def close(self) -> None:
        archive = self._archive
        if isinstance(archive, _ClosableArchive):
            archive.close()

    # ------------------------------------------------------------------
    # Refresh one statute
    # ------------------------------------------------------------------

    def refresh(self, sid: str, force: bool = False) -> bytes | None:
        """Force-refresh the oracle for one statute from the API.

        Args:
            sid:   Statute ID e.g. "2002/738".
            force: If True, bypass the fresh-cache check and always re-fetch.
                   If False, behave like read_oracle (return cache if fresh).

        Returns XML bytes, or None if unavailable.
        """
        if force:
            # Force mode bypasses the fresh-cache shortcut and re-fetches from API.
            return self._refresh_oracle(sid)
        cached = self.read_oracle(sid)
        if cached is not None:
            return cached
        return self._refresh_oracle(sid)

    def refresh_source(self, sid: str) -> bytes | None:
        """Fetch one source/amendment XML into the archive explicitly."""
        if sid in _KNOWN_MISSING_SOURCES:
            return None
        result = self._fetch_source_xml(sid)
        # A source refresh can change a separate-commencement act.  Invalidate
        # only this store's bounded typed witness cache; replay-local cleanup
        # deliberately retains it across parents for scan reuse.
        from lawvm.finland.metadata import clear_separate_commencement_witness_cache

        clear_separate_commencement_witness_cache(self)
        self._invalidate_consolidated_selection_caches()
        return result

    # ------------------------------------------------------------------
    # Refresh stale statutes
    # ------------------------------------------------------------------

    def refresh_stale(
        self,
        max_age_days: float = 30.0,
        limit: int | None = None,
        verbose: bool = False,
    ) -> dict[str, int]:
        """Find all cached oracles older than max_age_days and refresh them.

        Args:
            max_age_days: Oracles older than this are refreshed.
            limit: If set, stop after this many refreshes (useful for testing).
            verbose: Print per-statute results.

        Returns:
            {"refreshed": N, "unchanged": N, "failed": N}
        """
        max_age_h = max_age_days * 24.0
        urls = list_cached_consolidated_locators(self._archive)

        # Find stale SIDs
        stale_sids: list[str] = []
        for url in urls:
            parts = parse_versioned_consolidated_main_locator(url)
            if parts is None:
                continue
            if not self._archive.has(url, max_age_hours=max_age_h):
                stale_sids.append(parts.sid)

        # Deduplicate (a SID may have multiple PIT URLs in archive)
        unique_stale = sorted(set(stale_sids))

        if limit is not None:
            unique_stale = unique_stale[:limit]

        stats: dict[str, int] = {"refreshed": 0, "unchanged": 0, "failed": 0}

        for i, sid in enumerate(unique_stale):
            if verbose:
                print(
                    f"[TransparentStore] refresh_stale [{i+1}/{len(unique_stale)}]: {sid}",
                    file=sys.stderr,
                )
            try:
                result = self._refresh_oracle(sid)
                if result is not None:
                    stats["refreshed"] += 1
                else:
                    stats["failed"] += 1
            except RuntimeError as exc:
                if verbose:
                    print(f"  ERROR: {exc}", file=sys.stderr)
                stats["failed"] += 1

        return stats

    # ------------------------------------------------------------------
    # Freshness report
    # ------------------------------------------------------------------

    def freshness_report(
        self,
        sids: list[str] | None = None,
        check_html: bool = False,
        html_cache_path: str | Path | None = None,
    ) -> FreshnessReport:
        """Generate per-statute freshness report.

        Args:
            sids: Statute IDs to report on. Defaults to all in list_statute_ids().
            check_html: If True, also fetch HTML section count for comparison
                        (slow — makes one HTML request per stale statute).
            html_cache_path: Path to HTML cache DB (passed to finlex_html).

        Returns:
            FreshnessReport with per-statute StatuteFreshness rows.
        """
        if sids is None:
            sids = self.list_statute_ids()

        report = FreshnessReport(total=len(sids))

        for sid in sids:
            year, num = sid.split("/", 1)

            best_record = self._cached_selected_pit(
                year,
                num,
                ConsolidatedArtifactSelector.latest_cached_editorial(),
            )
            best_pit_url = ""
            best_pit_str = ""
            best_pit_data: bytes | None = None
            if best_record is not None:
                best_pit_data, best_pit_str, best_pit_url = best_record
                best_pit_url = _pit_locator_for_selected_version(
                    self._archive,
                    sid,
                    best_pit_url,
                )

            # Get last_seen timestamp
            last_seen = ""
            age_days = -1.0
            source = "not_found"

            if best_pit_url:
                # Get most recent observation timestamp from Farchive locator_span table.
                # last_confirmed_at is stored as milliseconds since Unix epoch.
                row = self._archive._conn.execute(
                    "SELECT MAX(last_confirmed_at) FROM locator_span WHERE locator=?",
                    (best_pit_url,),
                ).fetchone()
                if row and row[0]:
                    epoch_ms = row[0]
                    # Convert ms epoch to ISO timestamp string
                    dt = datetime.fromtimestamp(epoch_ms / 1000.0, tz=UTC)
                    last_seen = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                    age_days = _age_days(last_seen)
                    source = "api_pit"

            # Section count from XML oracle
            xml_section_count: int | None = None
            if best_pit_data is not None:
                # Count <section> elements as proxy for section count
                xml_section_count = best_pit_data.count(b'<section ')

            # Section count from HTML (freshness check)
            html_section_count: int | None = None
            if check_html and source == "api_pit":
                # ``finlex_html.html_section_count`` may raise across network/parse
                # paths. Previously ``except Exception: html_section_count = None``
                # silently swallowed to None; now routed through ``named_swallow``
                # (AGENTS.md §1.10) — the typed Finding is logged at WARNING so a
                # freshness-check failure is observable while still leaving the
                # comparison logic to fall back to ``xml_section_count`` only.
                # Default args bind the loop-driven ``year``/``num``/``html_cache_path``
                # by value (B023: closure-over-loop-variable is unsafe by reference).
                def _compute_html_section_count(
                    year: str = year,
                    num: str = num,
                    html_cache_path: str | Path | None = html_cache_path,
                ) -> int | None:
                    from lawvm.finland.finlex_html import html_section_count as _hsc
                    return _hsc(year, num, cache_path=html_cache_path)

                from lawvm.core.named_swallow import log_emitter, swallow_call
                html_section_count = swallow_call(
                    _compute_html_section_count,
                    rule_id="fi_transparent_store_html_section_count",
                    default=None,
                    jurisdiction="fi",
                    source_statute=f"{year}/{num}",
                    clause_text=f"year={year} num={num} cache_path={html_cache_path}",
                    emit=log_emitter(),
                )

            # Determine staleness
            stale = False
            if source == "not_found":
                stale = True
            elif age_days > _PIT_XML_MAX_AGE_DAYS:
                stale = True
            elif (
                html_section_count is not None
                and xml_section_count is not None
                and html_section_count > xml_section_count
            ):
                stale = True

            row_obj = StatuteFreshness(
                sid=sid,
                source=source,
                pit_version=best_pit_str,
                last_seen=last_seen,
                age_days=round(age_days, 1),
                section_count_xml=xml_section_count,
                section_count_html=html_section_count,
                stale=stale,
            )
            report.rows.append(row_obj)

            if source == "not_found":
                report.not_found += 1
            elif stale:
                report.stale += 1
            else:
                report.fresh += 1

            if not best_pit_str:
                report.no_pit += 1

        return report
