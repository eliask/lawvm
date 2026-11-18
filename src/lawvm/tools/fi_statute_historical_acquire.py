"""``fi-statute-historical-acquire`` — SPECIAL scanned historical statute-volume ACQUISITION .

This is an ACQUISITION tool, **firewalled from the deterministic replay/reading pipeline**. It does
NETWORK I/O (it fetches page images + OCR from the National Library "digi" service) and is therefore
kept OUT of the replay import graph: no replay/reading module imports it (asserted by
``tests/test_fi_statute_historical_acquire_firewall.py``). It exists to acquire the SCANNED historical
Finnish statute volumes — a deliberately DIFFERENT stratum from the born-digital opendata XML/PDF lanes
(#48 / #51): there is NO XML here, only scanned page JPEGs and the PUBLISHER's pre-existing ALTO/OCR.

WHAT IT ACQUIRES
----------------
Two public-domain scanned volumes of *Suomen asetuskokoelma* from ``digi.kansalliskirjasto.fi``:

  * binding **1357344** — "Suomen asetuskokoelma Vuodelta 1917" — 1138 pages
  * binding **1357346** — "Suomen asetuskokoelma Vuodelta 1919" — 2142 pages

Every request carries the header ``digidownloadtool: true`` (the header the service's own download tool
sends) plus the shared ``LAWVM_USER_AGENT`` identity, and is POLITE (sequential, monotonic-timer
inter-request delay, timeout, retry-with-backoff on 5xx/transient).

Endpoints (host-relative; ``{b}`` = ``bindingInformation.baseUrl`` e.g. ``/aikakausi/binding/1357344``):

  * binding info JSON : ``/rest/binding?id={id}``            — stored verbatim (``digi://binding/{id}/info``)
  * METS structure    : ``{b}/mets.xml?removeTechDetails=true&workingUrls=true`` (``.../mets``)
  * page image (JPEG) : ``{b}/image/{n}``                    (``.../page/{n}/image``)
  * page ALTO OCR XML : ``{b}/page-{n}.xml``                 (``.../page/{n}/alto``)
  * page OCR plaintext: ``{b}/page-{n}.txt``                 (``.../page/{n}/text``) — MAY BE EMPTY (valid)

Pages are 1-indexed, ``1..pageCount``. The ``pages`` array length in the binding-info JSON is the
AUTHORITATIVE page count; it is verified against the expected count and the run STOPS (no fabricated
coverage) if ``isAvailable`` is false, ``pages`` is empty, or the count disagrees.

TYPED, COUNTED OUTCOMES (census honesty — every artifact accounted, never silently dropped)
  * ``acquired``        — 200 + a valid body, stored;
  * ``already_present`` — the locator is already in the dedicated farchive (idempotent / resumable);
  * ``empty_ok``        — a 0-byte ``.txt`` body (a valid outcome on blank pages), stored verbatim;
  * ``not_found``       — 404;
  * ``fetch_error``     — any other status, transport error, or a body failing its magic check.

STORAGE. A DEDICATED, gitignored ``data/fi_statute_historical.farchive`` (NEVER the shared corpus — same
rationale as #51's dedicated farchive: keep the shared real corpus pristine). One blob per artifact under
a stable, self-describing locator scheme (see :data:`LOCATOR_SCHEME_DOC`). The MANIFEST (JSON) records the
host, binding ids/titles/page-counts, access flags (``downloadable`` / ``restrictedMaterial`` /
``isAvailable`` — recorded honestly), per-artifact outcome + sha256 + byte count, and the outcome COUNTS —
locators + counts + hashes ONLY, never any document text.

The HTTP + rate-limit + store-if-new semantics mirror :mod:`lawvm.tools.fi_statute_pdf_acquire` and
:mod:`lawvm.uk_legislation.pdf_acquire` (same ``LAWVM_USER_AGENT``, monotonic-timer delay, digest-dedup
``store``). Determinism rule: ``fetched_at`` is CALLER-SUPPLIED (never ``datetime.now()`` in logic).
"""
import argparse
import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, UTC
from pathlib import Path
from typing import Any
from collections.abc import Callable

from lawvm.corpus_store import resolve_farchive_path, validate_farchive_create_path
from lawvm.core.http_identity import LAWVM_USER_AGENT

# --------------------------------------------------------------------------- #
# Declared contract (verified against the live API before this tool was built).#
# --------------------------------------------------------------------------- #

#: The National Library "digi" host every artifact is fetched from.
DEFAULT_HOST: str = "https://digi.kansalliskirjasto.fi"

#: The header the service's own download tool sends (harmless; unlocks the download endpoints).
_DOWNLOAD_HEADER_KEY: str = "digidownloadtool"
_DOWNLOAD_HEADER_VAL: str = "true"

#: The two authorized public-domain bindings and their EXPECTED page counts. The binding-info JSON's
#: ``pages`` array length is authoritative and is verified against these; a disagreement STOPS the run.
EXPECTED_BINDINGS: dict[str, int] = {
    "1357344": 1138,  # Suomen asetuskokoelma Vuodelta 1917
    "1357346": 2142,  # Suomen asetuskokoelma Vuodelta 1919
}

#: The dedicated (gitignored) farchive the acquired artifacts are stored into. NOT a shared corpus.
DEFAULT_FARCHIVE_REL: str = str(
    resolve_farchive_path(
        "fi_statute_historical.farchive",
        explicit_env="LAWVM_FI_STATUTE_HISTORICAL_FARCHIVE_DB",
    )[0]
)

_USER_AGENT = LAWVM_USER_AGENT
#: Courteous default inter-request delay (seconds) — digi.kansalliskirjasto.fi is a public service.
_DEFAULT_DELAY: float = 0.35
_DEFAULT_TIMEOUT: float = 60.0
#: Retry budget for 5xx / transient transport errors (NOT for 4xx — those are terminal).
_MAX_RETRIES: int = 3
_BACKOFF_BASE: float = 1.0

#: The TYPED per-artifact outcomes (every artifact lands in exactly one — never silently dropped).
OUTCOME_ACQUIRED = "acquired"
OUTCOME_ALREADY_PRESENT = "already_present"
OUTCOME_EMPTY_OK = "empty_ok"
OUTCOME_NOT_FOUND = "not_found"
OUTCOME_ERROR = "fetch_error"
ALL_OUTCOMES: tuple[str, ...] = (
    OUTCOME_ACQUIRED,
    OUTCOME_ALREADY_PRESENT,
    OUTCOME_EMPTY_OK,
    OUTCOME_NOT_FOUND,
    OUTCOME_ERROR,
)

#: Artifact kinds (one blob per artifact).
KIND_INFO = "info"
KIND_METS = "mets"
KIND_IMAGE = "image"
KIND_ALTO = "alto"
KIND_TEXT = "text"

LOCATOR_SCHEME_DOC = (
    "digi://binding/{id}/info | .../mets | .../page/{n}/image | .../page/{n}/alto | .../page/{n}/text"
)

# --------------------------------------------------------------------------- #
# Locator scheme (stable, self-describing, one blob per artifact).             #
# --------------------------------------------------------------------------- #


def info_locator(binding_id: str) -> str:
    return f"digi://binding/{binding_id}/info"


def mets_locator(binding_id: str) -> str:
    return f"digi://binding/{binding_id}/mets"


def page_locator(binding_id: str, page: int, kind: str) -> str:
    return f"digi://binding/{binding_id}/page/{page}/{kind}"


# --------------------------------------------------------------------------- #
# The fetch SEAM: ``Fetch(url) -> (status, bytes, content_type)``.            #
# Default = live urllib; unit tests inject a FAKE (zero real network in CI).   #
# --------------------------------------------------------------------------- #

Fetch = Callable[[str], "tuple[int | None, bytes, str | None]"]


def make_live_fetch(*, timeout: float = _DEFAULT_TIMEOUT) -> Fetch:
    """Build the LIVE urllib fetch (the default seam). Sends UA + ``digidownloadtool: true``.

    Returns ``(status, body, content_type)``. On an HTTP error the status is the response code (and any
    error body is returned); on a transport error the status is ``None``. It performs NO delay/retry —
    the polite pacing + backoff live in :func:`_fetch_with_retry`, so the seam stays a thin transport.
    """

    def _fetch(url: str) -> tuple[int | None, bytes, str | None]:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": _USER_AGENT,
                _DOWNLOAD_HEADER_KEY: _DOWNLOAD_HEADER_VAL,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
                ctype = resp.headers.get_content_type() if resp.headers else None
                return (getattr(resp, "status", 200) or 200, data, ctype)
        except urllib.error.HTTPError as exc:
            body = b""
            try:
                body = exc.read()
            # lawvm-failloud: optional HTTP error body remains empty while the status code is retained.
            except Exception:  # pragma: no cover - defensive; error body is optional
                body = b""
            return (exc.code, body, None)
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            return (None, b"", None)

    return _fetch


def _polite_wait(delay: float, timer: list[float]) -> None:
    if timer and timer[0]:
        elapsed = time.monotonic() - timer[0]
        if elapsed < delay:
            time.sleep(delay - elapsed)


def _fetch_with_retry(
    url: str,
    *,
    fetch: Fetch,
    delay: float,
    timer: list[float],
    max_retries: int = _MAX_RETRIES,
) -> tuple[int | None, bytes, str | None]:
    """Politely fetch *url* through *fetch*, retrying only on 5xx / transient transport errors.

    A monotonic-timer inter-request delay throttles every call. A 4xx (e.g. 404) is a TERMINAL answer
    and is returned immediately without retry; a 5xx or a transport error (status ``None``) is retried up
    to ``max_retries`` times with exponential backoff, then surfaced as-is (typed ``fetch_error`` above).
    """
    _polite_wait(delay, timer)
    status, data, ctype = fetch(url)
    timer[:] = [time.monotonic()]
    attempt = 0
    while (status is None or (status is not None and 500 <= status < 600)) and attempt < max_retries:
        time.sleep(_BACKOFF_BASE * (2 ** attempt))
        attempt += 1
        _polite_wait(delay, timer)
        status, data, ctype = fetch(url)
        timer[:] = [time.monotonic()]
    return status, data, ctype


# --------------------------------------------------------------------------- #
# Magic validation (a fetched body must look like what its kind claims).       #
# --------------------------------------------------------------------------- #


def _looks_like_jpeg(data: bytes) -> bool:
    return data[:2] == b"\xff\xd8"


def _looks_like_xml(data: bytes) -> bool:
    # Accept both ``<?xml ...`` and a bare root element (the ALTO bodies open ``<alto ...``).
    return data.lstrip(b"\xef\xbb\xbf \t\r\n")[:1] == b"<"


def _looks_like_json(data: bytes) -> bool:
    return data.lstrip(b"\xef\xbb\xbf \t\r\n")[:1] in (b"{", b"[")


def _validate_body(kind: str, data: bytes) -> str | None:
    """Return None if *data* is a valid body for *kind*, else a short failure detail string.

    ``text`` has no magic and MAY be empty — always valid here (emptiness is typed ``empty_ok`` by the
    caller, not an error). Image must be JPEG; ALTO/METS must look like XML; info must look like JSON.
    """
    if kind == KIND_TEXT:
        return None
    if kind == KIND_IMAGE:
        return None if _looks_like_jpeg(data) else "not_a_jpeg"
    if kind in (KIND_ALTO, KIND_METS):
        return None if _looks_like_xml(data) else "not_xml"
    if kind == KIND_INFO:
        return None if _looks_like_json(data) else "not_json"
    return None


# --------------------------------------------------------------------------- #
# Per-artifact acquisition + typed outcome.                                    #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class ArtifactOutcome:
    """The TYPED outcome for ONE artifact (locator + counts + hashes only — never any body text)."""

    binding_id: str
    kind: str
    page: int | None
    locator: str
    outcome: str
    http_status: int | None = None
    sha256: str | None = None
    n_bytes: int | None = None
    detail: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "binding_id": self.binding_id,
            "kind": self.kind,
            "page": self.page,
            "locator": self.locator,
            "outcome": self.outcome,
            "http_status": self.http_status,
        }
        if self.sha256 is not None:
            d["sha256"] = self.sha256
        if self.n_bytes is not None:
            d["n_bytes"] = self.n_bytes
        if self.detail is not None:
            d["detail"] = self.detail
        return d


def _store_if_new(fa: Any, locator: str, data: bytes, *, storage_class: str) -> str:
    """Store *data* under *locator* only if its digest is new; return the sha256 either way."""
    digest = hashlib.sha256(data).hexdigest()
    spans = fa.history(locator)
    if spans and spans[-1].digest == digest:
        observe = getattr(fa, "observe", None)
        if callable(observe):
            observe(locator, digest)
        return digest
    fa.store(locator, data, storage_class=storage_class)
    return digest


def acquire_artifact(
    fa: Any,
    url: str,
    locator: str,
    kind: str,
    *,
    binding_id: str,
    page: int | None,
    fetch: Fetch,
    delay: float,
    timer: list[float],
    verbose: bool = False,
) -> ArtifactOutcome:
    """Acquire ONE artifact into the dedicated farchive; return its TYPED outcome.

    Idempotent/resumable: if the locator is already present, records ``already_present`` WITHOUT a
    network call (so a re-run only fetches what is still missing). Otherwise fetches politely, validates
    the body's magic for its kind, stores it (empty ``.txt`` bodies included — typed ``empty_ok``), and
    types the outcome. Every artifact lands in exactly one outcome; nothing is silently dropped.
    """
    if fa.has(locator):
        cached = fa.get(locator)
        if verbose:
            print(f"    {locator}: already_present")
        return ArtifactOutcome(
            binding_id=binding_id, kind=kind, page=page, locator=locator,
            outcome=OUTCOME_ALREADY_PRESENT, http_status=None,
            sha256=hashlib.sha256(cached).hexdigest() if cached is not None else None,
            n_bytes=len(cached) if cached is not None else None,
        )

    status, data, _ctype = _fetch_with_retry(url, fetch=fetch, delay=delay, timer=timer)

    if status == 404:
        if verbose:
            print(f"    {locator}: not_found (404)")
        return ArtifactOutcome(
            binding_id=binding_id, kind=kind, page=page, locator=locator,
            outcome=OUTCOME_NOT_FOUND, http_status=404,
        )
    if status is None or not (200 <= status < 300):
        if verbose:
            print(f"    {locator}: fetch_error (status={status})")
        return ArtifactOutcome(
            binding_id=binding_id, kind=kind, page=page, locator=locator,
            outcome=OUTCOME_ERROR, http_status=status,
            detail="transport_error" if status is None else f"http_{status}",
        )

    # A 0-byte ``.txt`` is a VALID blank-page outcome — store it verbatim, typed ``empty_ok``.
    if kind == KIND_TEXT and len(data) == 0:
        sha = _store_if_new(fa, locator, data, storage_class="text")
        if verbose:
            print(f"    {locator}: empty_ok (0 bytes)")
        return ArtifactOutcome(
            binding_id=binding_id, kind=kind, page=page, locator=locator,
            outcome=OUTCOME_EMPTY_OK, http_status=status, sha256=sha, n_bytes=0,
        )

    fail = _validate_body(kind, data)
    if fail is not None:
        if verbose:
            print(f"    {locator}: fetch_error ({fail}, {len(data)} bytes)")
        return ArtifactOutcome(
            binding_id=binding_id, kind=kind, page=page, locator=locator,
            outcome=OUTCOME_ERROR, http_status=status, n_bytes=len(data), detail=fail,
        )

    sha = _store_if_new(fa, locator, data, storage_class=kind)
    if verbose:
        print(f"    {locator}: acquired ({len(data):,} bytes)")
    return ArtifactOutcome(
        binding_id=binding_id, kind=kind, page=page, locator=locator,
        outcome=OUTCOME_ACQUIRED, http_status=status, sha256=sha, n_bytes=len(data),
    )


# --------------------------------------------------------------------------- #
# Binding info fetch + STOP-and-surface page-count verification.               #
# --------------------------------------------------------------------------- #


class AcquisitionStop(RuntimeError):
    """Raised to STOP-and-surface (not fabricate) when the binding contract is violated.

    e.g. ``isAvailable`` is false, ``pages`` is empty, the page count disagrees with the expected count,
    or the binding-info JSON is unfetchable/unparseable. The message names the exact divergence.
    """


@dataclass(frozen=True, slots=True)
class BindingInfo:
    """The parsed, verified binding-info envelope (structure only — no page bodies)."""

    binding_id: str
    base_url: str
    title: str
    page_count: int
    downloadable: bool
    restricted_material: bool
    is_available: bool
    raw_bytes: bytes


def fetch_binding_info(
    binding_id: str,
    *,
    host: str,
    fetch: Fetch,
    delay: float,
    timer: list[float],
    expected_pages: int | None = None,
) -> BindingInfo:
    """Fetch + parse + VERIFY the binding-info JSON; STOP-and-surface on any contract violation."""
    url = f"{host}/rest/binding?id={urllib.parse.quote(binding_id)}"
    status, data, _ctype = _fetch_with_retry(url, fetch=fetch, delay=delay, timer=timer)
    if status is None or not (200 <= status < 300):
        raise AcquisitionStop(
            f"binding {binding_id}: binding-info fetch failed (status={status}) at {url}"
        )
    try:
        payload = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise AcquisitionStop(
            f"binding {binding_id}: binding-info body is not valid JSON ({exc})"
        ) from exc

    if not payload.get("isAvailable", False):
        raise AcquisitionStop(f"binding {binding_id}: isAvailable is false — refusing to fabricate coverage")
    info = payload.get("bindingInformation") or {}
    pages = info.get("pages") or []
    if not pages:
        raise AcquisitionStop(f"binding {binding_id}: binding-info 'pages' array is empty")
    page_count = len(pages)
    if expected_pages is not None and page_count != expected_pages:
        raise AcquisitionStop(
            f"binding {binding_id}: page count {page_count} disagrees with expected {expected_pages} "
            f"— refusing to fabricate coverage"
        )
    base_url = info.get("baseUrl") or ""
    if not base_url:
        raise AcquisitionStop(f"binding {binding_id}: binding-info has no baseUrl")
    return BindingInfo(
        binding_id=binding_id,
        base_url=base_url,
        title=str(info.get("title") or ""),
        page_count=page_count,
        downloadable=bool(info.get("downloadable", False)),
        restricted_material=bool(info.get("restrictedMaterial", False)),
        is_available=bool(payload.get("isAvailable", False)),
        raw_bytes=data,
    )


# --------------------------------------------------------------------------- #
# Whole-binding acquisition.                                                   #
# --------------------------------------------------------------------------- #


@dataclass
class BindingResult:
    """Per-binding acquisition record — access flags + typed per-artifact outcomes (no page text)."""

    binding_id: str
    title: str
    page_count: int
    downloadable: bool
    restricted_material: bool
    is_available: bool
    items: list[ArtifactOutcome] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        out = {o: 0 for o in ALL_OUTCOMES}
        for it in self.items:
            out[it.outcome] = out.get(it.outcome, 0) + 1
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "binding_id": self.binding_id,
            "title": self.title,
            "page_count": self.page_count,
            "downloadable": self.downloadable,
            "restricted_material": self.restricted_material,
            "is_available": self.is_available,
            "counts": self.counts(),
            "items": [it.to_dict() for it in self.items],
        }


def acquire_binding(
    fa: Any,
    binding_id: str,
    *,
    host: str,
    fetch: Fetch,
    delay: float,
    timer: list[float],
    expected_pages: int | None = None,
    limit_pages: int | None = None,
    verbose: bool = False,
) -> BindingResult:
    """Acquire ONE binding (info + METS + every page's image/alto/text) into the dedicated farchive.

    STOPS (raises :class:`AcquisitionStop`) before any page fetch if the binding-info contract is
    violated. ``limit_pages`` caps the page count for a SMOKE run (the full run passes None).
    """
    info = fetch_binding_info(
        binding_id, host=host, fetch=fetch, delay=delay, timer=timer, expected_pages=expected_pages
    )
    result = BindingResult(
        binding_id=binding_id,
        title=info.title,
        page_count=info.page_count,
        downloadable=info.downloadable,
        restricted_material=info.restricted_material,
        is_available=info.is_available,
    )
    if verbose:
        print(
            f"  binding {binding_id}: '{info.title}' pages={info.page_count} "
            f"downloadable={info.downloadable} restricted={info.restricted_material}"
        )

    b = info.base_url  # e.g. /aikakausi/binding/1357344

    # Binding-info JSON — store verbatim (we already have the exact bytes; no second fetch).
    info_loc = info_locator(binding_id)
    if fa.has(info_loc):
        cached = fa.get(info_loc)
        result.items.append(ArtifactOutcome(
            binding_id=binding_id, kind=KIND_INFO, page=None, locator=info_loc,
            outcome=OUTCOME_ALREADY_PRESENT, http_status=None,
            sha256=hashlib.sha256(cached).hexdigest() if cached is not None else None,
            n_bytes=len(cached) if cached is not None else None,
        ))
    else:
        sha = _store_if_new(fa, info_loc, info.raw_bytes, storage_class=KIND_INFO)
        result.items.append(ArtifactOutcome(
            binding_id=binding_id, kind=KIND_INFO, page=None, locator=info_loc,
            outcome=OUTCOME_ACQUIRED, http_status=200, sha256=sha, n_bytes=len(info.raw_bytes),
        ))

    # METS structure (once per binding).
    mets_url = f"{host}{b}/mets.xml?removeTechDetails=true&workingUrls=true"
    result.items.append(acquire_artifact(
        fa, mets_url, mets_locator(binding_id), KIND_METS,
        binding_id=binding_id, page=None, fetch=fetch, delay=delay, timer=timer, verbose=verbose,
    ))

    n_pages = info.page_count if limit_pages is None else min(limit_pages, info.page_count)
    for n in range(1, n_pages + 1):
        result.items.append(acquire_artifact(
            fa, f"{host}{b}/image/{n}", page_locator(binding_id, n, KIND_IMAGE), KIND_IMAGE,
            binding_id=binding_id, page=n, fetch=fetch, delay=delay, timer=timer, verbose=verbose,
        ))
        result.items.append(acquire_artifact(
            fa, f"{host}{b}/page-{n}.xml", page_locator(binding_id, n, KIND_ALTO), KIND_ALTO,
            binding_id=binding_id, page=n, fetch=fetch, delay=delay, timer=timer, verbose=verbose,
        ))
        result.items.append(acquire_artifact(
            fa, f"{host}{b}/page-{n}.txt", page_locator(binding_id, n, KIND_TEXT), KIND_TEXT,
            binding_id=binding_id, page=n, fetch=fetch, delay=delay, timer=timer, verbose=verbose,
        ))
        if verbose and (n % 100 == 0 or n == n_pages):
            c = result.counts()
            print(
                f"    [{binding_id} {n}/{n_pages}] acquired={c[OUTCOME_ACQUIRED]} "
                f"already={c[OUTCOME_ALREADY_PRESENT]} empty_ok={c[OUTCOME_EMPTY_OK]} "
                f"not_found={c[OUTCOME_NOT_FOUND]} error={c[OUTCOME_ERROR]}",
                flush=True,
            )
    return result


# --------------------------------------------------------------------------- #
# Manifest.                                                                    #
# --------------------------------------------------------------------------- #


@dataclass
class AcquisitionManifest:
    """The acquisition manifest — host, bindings, access flags, typed outcomes + counts (no text)."""

    host: str
    farchive: str
    fetched_at: str
    bindings: list[BindingResult] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        out = {o: 0 for o in ALL_OUTCOMES}
        for br in self.bindings:
            for k, v in br.counts().items():
                out[k] = out.get(k, 0) + v
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": "fi-statute-historical-acquire",
            "host": self.host,
            "farchive": self.farchive,
            "fetched_at": self.fetched_at,
            "locator_scheme": LOCATOR_SCHEME_DOC,
            "counts": self.counts(),
            "bindings": [br.to_dict() for br in self.bindings],
        }


def run_acquisition(
    *,
    farchive_path: str,
    bindings: dict[str, int | None],
    fetched_at: datetime,
    host: str = DEFAULT_HOST,
    fetch: Fetch | None = None,
    delay: float = _DEFAULT_DELAY,
    timeout: float = _DEFAULT_TIMEOUT,
    limit_pages: int | None = None,
    verbose: bool = False,
) -> AcquisitionManifest:
    """Acquire every requested binding into the dedicated farchive; return the manifest.

    ``bindings`` maps ``binding_id -> expected_page_count`` (or None to skip the count check). ``fetch``
    is the transport seam — defaults to a live urllib fetch bound to ``timeout``; tests inject a fake so
    NO real network is touched. ``fetched_at`` is CALLER-SUPPLIED (determinism rule). Sequential + polite
    (one shared monotonic-timer delay); idempotent/resumable (present locators are skipped).
    """
    from farchive import Farchive

    if fetch is None:
        fetch = make_live_fetch(timeout=timeout)

    dest = Path(farchive_path)
    validate_farchive_create_path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)

    manifest = AcquisitionManifest(
        host=host,
        farchive=farchive_path,
        fetched_at=fetched_at.astimezone(UTC).isoformat(),
    )
    fa = Farchive(farchive_path, readonly=False)
    timer: list[float] = [0.0]
    try:
        for binding_id, expected in bindings.items():
            manifest.bindings.append(
                acquire_binding(
                    fa, binding_id, host=host, fetch=fetch, delay=delay, timer=timer,
                    expected_pages=expected, limit_pages=limit_pages, verbose=verbose,
                )
            )
    finally:
        fa.close()
    return manifest


# --------------------------------------------------------------------------- #
# CLI.                                                                         #
# --------------------------------------------------------------------------- #


def _parse_bindings_arg(raw: str | None) -> dict[str, int | None]:
    """Parse ``--bindings 1357344,1357346`` into ``{id: expected_pages_or_None}`` (default = both)."""
    if not raw:
        return dict(EXPECTED_BINDINGS)
    out: dict[str, int | None] = {}
    for tok in raw.split(","):
        bid = tok.strip()
        if not bid:
            continue
        out[bid] = EXPECTED_BINDINGS.get(bid)  # None if not a pre-declared binding (count check skipped)
    return out


def main(args: argparse.Namespace) -> None:
    farchive_path = getattr(args, "dest", None) or DEFAULT_FARCHIVE_REL
    host = getattr(args, "host", None) or DEFAULT_HOST
    delay = float(getattr(args, "delay", _DEFAULT_DELAY))
    timeout = float(getattr(args, "timeout", _DEFAULT_TIMEOUT))
    limit_pages = getattr(args, "limit_pages", None)
    verbose = bool(getattr(args, "verbose", False))
    bindings = _parse_bindings_arg(getattr(args, "bindings", None))

    fetched_at = datetime.now(UTC)  # CLI entrypoint may stamp wall-clock; logic never does.

    try:
        manifest = run_acquisition(
            farchive_path=farchive_path,
            bindings=bindings,
            fetched_at=fetched_at,
            host=host,
            delay=delay,
            timeout=timeout,
            limit_pages=limit_pages,
            verbose=verbose,
        )
    except AcquisitionStop as exc:
        raise SystemExit(f"fi-statute-historical-acquire STOP: {exc}")

    manifest_path = getattr(args, "manifest", None)
    if manifest_path:
        Path(manifest_path).parent.mkdir(parents=True, exist_ok=True)
        Path(manifest_path).write_text(
            json.dumps(manifest.to_dict(), indent=2, sort_keys=True), encoding="utf-8"
        )

    c = manifest.counts()
    if bool(getattr(args, "json", False)):
        print(json.dumps(manifest.to_dict(), indent=2, sort_keys=True))
    else:
        print(
            f"fi-statute-historical-acquire: host={host} bindings={list(bindings)} -> {farchive_path}"
        )
        for br in manifest.bindings:
            bc = br.counts()
            print(
                f"  {br.binding_id} '{br.title}' pages={br.page_count}: "
                f"acquired={bc[OUTCOME_ACQUIRED]} already={bc[OUTCOME_ALREADY_PRESENT]} "
                f"empty_ok={bc[OUTCOME_EMPTY_OK]} not_found={bc[OUTCOME_NOT_FOUND]} "
                f"error={bc[OUTCOME_ERROR]}"
            )
        print(
            f"  TOTAL: acquired={c[OUTCOME_ACQUIRED]} already_present={c[OUTCOME_ALREADY_PRESENT]} "
            f"empty_ok={c[OUTCOME_EMPTY_OK]} not_found={c[OUTCOME_NOT_FOUND]} "
            f"fetch_error={c[OUTCOME_ERROR]}"
        )
        if manifest_path:
            print(f"  manifest -> {manifest_path}")
