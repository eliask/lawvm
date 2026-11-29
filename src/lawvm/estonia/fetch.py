"""Riigi Teataja HTTP fetcher and act discovery utilities.

All fetched content is persisted in a content-addressed Farchive.
HTTP fetching uses curl (Cloudflare-safe) — urllib is never
used here. The archive provides deduplication, change tracking, and acts as
the permanent local cache so network access is one-shot per URL.

Default archive: data/ee_riigiteataja.farchive

Public API:
  normalize_aktviide(raw)                               → str
  fetch_rt_xml(aktViide, archive)                       → bytes
  fetch_rt_url(url, archive, max_age_hours)             → bytes
  fetch_redactions_feed(grupi_id, archive)              → List[RedactionInfo]
  extract_grupi_id(xml_bytes)                           → Optional[str]
  extract_amendment_refs(xml_bytes)                     → List[AmendmentRef]
  get_oracle_aktviide_for_pit(grupi_id, as_of, archive) → Optional[str]
  open_rt_archive(db_path)                              → Farchive
"""
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from lawvm.estonia.rt_xml import (
    RTXmlMetadataDiagnostic,
    RedactionInfo,
    RedactionsFeedDiagnostic,
    _dd_mm_yyyy_to_iso,
    _record_rt_xml_metadata_diagnostic,
    extract_grupi_id,
    extract_tekstiliik,
    normalize_aktviide,
    rt_group_id,
)
from lawvm.estonia import rt_xml as _rt_xml

# Backward-compatible re-exports for boundary/tool callers.
AmendmentRef = _rt_xml.AmendmentRef
extract_amendment_refs = _rt_xml.extract_amendment_refs
extract_effective_date = _rt_xml.extract_effective_date
extract_rt_pub_ref = _rt_xml.extract_rt_pub_ref

_BASE_URL = "https://www.riigiteataja.ee"
_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
_DEFAULT_RT_DB = Path(__file__).parent.parent.parent.parent / "data" / "ee_riigiteataja.farchive"

# RT acts are immutable — once published, never change.
_ACT_CACHE_HOURS: float = float("inf")
# Redactions feed refreshed daily (new redactions get published when RT updates).
_FEED_CACHE_HOURS: float = 24.0


def open_rt_archive(db_path: Path | None = None, *, readonly: bool | None = None) -> Any:
    """Open the Riigi Teataja fetch archive.

    By default, existing archives keep the historical writable cache behavior,
    while missing paths open read-only so accidental diagnostic names do not
    materialize empty SQLite archives. Pass ``readonly=False`` from intentional
    acquisition/write paths.
    """
    from farchive import Farchive

    path = db_path or _DEFAULT_RT_DB
    if readonly is None:
        readonly = not path.exists()
    return Farchive(path, readonly=readonly)


def open_rt_archive_immutable(db_path: Path | None = None) -> Any:
    """Open the RT archive as an ``immutable`` read-only SQLite snapshot.

    Thin wrapper around :func:`lawvm.substrate.worker_pool.open_farchive_immutable`
    that fills in the EE default path when ``db_path`` is omitted.  See that
    function's docstring for the full local Linux environment / ``immutable=1`` rationale.

    The caller must own a checkpointed main file frozen for the read lifetime.
    A configured corpus path or absence of a current writer is insufficient.
    Ordinary readers use ``open_rt_archive(..., readonly=True)``.
    """
    from lawvm.substrate.worker_pool import open_farchive_immutable

    path = Path(db_path) if db_path is not None else _DEFAULT_RT_DB
    return open_farchive_immutable(path)


# ---------------------------------------------------------------------------
# Core fetch — curl-only, stored in Farchive
# ---------------------------------------------------------------------------

def fetch_rt_url(
    url: str,
    archive: Any = None,
    max_age_hours: float = _ACT_CACHE_HOURS,
) -> bytes:
    """Fetch any RT URL via curl, caching in archive.

    Returns cached content if fresh enough (has check); otherwise
    re-fetches with curl and stores the result. Raises RuntimeError on failure.
    """
    _archive = archive or open_rt_archive()

    # Return cached content if still fresh
    if not _is_inf(max_age_hours):
        if _archive.has(url, max_age_hours=max_age_hours):
            data = _archive.get(url)
            if data and not _looks_like_html(data):
                return data
    else:
        # Infinite TTL: return whatever we have in archive (immutable acts)
        data = _archive.get(url)
        if data and not _looks_like_html(data):
            return data

    # Fetch via curl
    data = _curl(url, _archive)
    if data and not _looks_like_html(data):
        return data

    raise RuntimeError(f"Failed to fetch: {url}")


def fetch_rt_xml(aktViide: str, archive: Any = None) -> bytes:
    """Fetch act XML by aktViide (immutable — cached forever after first fetch)."""
    aid = normalize_aktviide(aktViide)
    url = f"{_BASE_URL}/akt/{aid}.xml"
    return fetch_rt_url(url, archive, max_age_hours=_ACT_CACHE_HOURS)


def _is_inf(v: float) -> bool:
    import math
    return math.isinf(v)


def _looks_like_html(data: bytes) -> bool:
    prefix = data[:300].lower()
    return b"<html" in prefix or b"<!doctype" in prefix


def _curl(url: str, archive: Any) -> bytes | None:
    """Fetch URL via curl and store in archive. Returns bytes or None."""
    # ``tempfile.TemporaryDirectory`` context manager cleans up the intermediate
    # curl output file on every exit path (normal return, exception, early-
    # return). The prior ``NamedTemporaryFile(suffix=".tmp", delete=False)`` +
    # ``finally: tmp_path.unlink(missing_ok=True)`` shape worked but leaked
    # the tempfile if the body raised an exception BEFORE the ``finally`` ran
    # (e.g. an interrupt between the ``with`` exit and the ``try`` entry —
    # ``delete=False`` means ``NamedTemporaryFile.__exit__`` does not unlink).
    # The directory-scoped context manager closes that race (mirrors the
    # corrigendum.py ``_pdf_page_count`` migration at iter2 W6 LOW-1).
    with tempfile.TemporaryDirectory(prefix="ee_fetch_curl_") as tmpdir:
        tmp_path = Path(tmpdir) / "input.tmp"
        result = subprocess.run(
            ["curl", "-s", "-A", _UA, "-L", "--max-time", "30",
             "-o", str(tmp_path),
             # ``--`` separator stops curl from parsing the URL as a flag —
             # without it, a URL starting with ``-`` (e.g. an attacker-
             # controlled ``--help``) would be interpreted as a curl option
             # (MEDIUM-3).
             "--",
             url],
            capture_output=True,
        )
        if result.returncode != 0 or not tmp_path.exists() or tmp_path.stat().st_size < 50:
            return None
        data = tmp_path.read_bytes()
        archive.store(url, data)
        return data


# ---------------------------------------------------------------------------
# Redactions feed
# ---------------------------------------------------------------------------

def fetch_redactions_feed(
    grupi_id: str,
    archive: Any = None,
    diagnostics_out: list[RedactionsFeedDiagnostic] | None = None,
) -> list[RedactionInfo]:
    """Fetch /akti_redaktsioonid.xml?grupiId=N and parse all redactions.

    Lists all consolidated (terviktekst) versions of an act, with effective
    dates in the title parenthetical "(DD.MM.YYYY)". Cached for 24 hours.

    Returns list sorted by effective date descending (newest first).
    """
    url = f"{_BASE_URL}/akti_redaktsioonid.xml?grupiId={rt_group_id(grupi_id)}"
    try:
        rss_bytes = fetch_rt_url(url, archive, max_age_hours=_FEED_CACHE_HOURS)
    except RuntimeError as exc:
        if diagnostics_out is not None:
            diagnostics_out.append(
                RedactionsFeedDiagnostic(
                    rule_id="ee_redactions_feed_fetch_failed",
                    family="source_pathology",
                    phase="acquisition",
                    reason="RT redactions feed fetch failed; oracle selection cannot distinguish this from no redactions without the diagnostic",
                    grupi_id=grupi_id,
                    url=url,
                    exception_type=type(exc).__name__,
                )
            )
        return []

    text = rss_bytes.decode("utf-8", errors="replace")
    redactions: list[RedactionInfo] = []
    for item in re.findall(r"<item>(.*?)</item>", text, re.DOTALL):
        title_m = re.search(r"<title>(.*?)</title>", item)
        id_m    = re.search(r"riigiteataja\.ee/akt/(\d+)", item)
        if not (title_m and id_m):
            continue
        title = title_m.group(1).strip()
        aid   = id_m.group(1)
        date_m = re.search(r"\((\d{1,2}\.\d{1,2}\.\d{4})\)", title)
        effective = _dd_mm_yyyy_to_iso(date_m.group(1)) if date_m else ""
        redactions.append(RedactionInfo(aktViide=aid, title=title, effective=effective))

    redactions.sort(key=lambda r: r.effective, reverse=True)
    return redactions


# ---------------------------------------------------------------------------
# Algtekst (original enactment) discovery
# ---------------------------------------------------------------------------

def find_algtekst_aktviide(
    grupi_id: str,
    archive: Any = None,
    probe_below: str | None = None,
    diagnostics_out: list[RTXmlMetadataDiagnostic] | None = None,
) -> str | None:
    """Try to find the original algtekst aktViide for a statute group.

    Strategy:
      1. If the oldest entry in the redactions feed has a very early effective date
         that predates all muutmismarge amendments, it may already be the algtekst.
      2. Probe sequential IDs below ``probe_below`` (if provided) looking for an act
         in the same terviktekstiGrupiID group.
      3. Returns None if algtekst cannot be found — this is expected for statutes
         whose original XML was not digitized by RT (common for pre-2010 acts).

    Note:
      The RT digital XML archive (tyviseadus_1_10.02.2010 schema) was established
      around 2010. Original enactments from before ~2003 often have no XML available.
      For such statutes, the oldest available terviktekst is the best starting point.

    Args:
        grupi_id:    terviktekstiGrupiID to search within.
        archive:     Farchive for caching.
        probe_below: Optional aktViide (numeric string). If provided, probes
                     sequential IDs from probe_below-1 downward (up to 2000 attempts)
                     looking for an act with matching grupi_id.

    Returns:
        aktViide string (normalized), or None.
    """
    _archive = archive or open_rt_archive()

    if probe_below:
        # Probe sequential IDs just below the given boundary (typically the
        # first known amendment's aktViide).  Stop after finding one match or
        # exhausting the search range.
        try:
            start = int(probe_below) - 1
        except ValueError as exc:
            _record_rt_xml_metadata_diagnostic(
                diagnostics_out,
                rule_id="ee_algtekst_probe_boundary_invalid",
                reason="RT algtekst discovery probe was skipped because probe_below was not a numeric aktViide",
                extractor="find_algtekst_aktviide",
                element_name="probe_below",
                exception_type=type(exc).__name__,
                phase="acquisition",
            )
            return None
        attempted = 0
        fetch_failures = 0
        same_group_non_algtekst = 0
        different_group = 0
        for step in range(0, 2001, 10):
            candidate = str(start - step)
            if int(candidate) <= 0:
                break
            attempted += 1
            try:
                xml = fetch_rt_xml(candidate, _archive)
            except RuntimeError:
                fetch_failures += 1
                continue  # ID doesn't exist / not XML
            found_grupi = extract_grupi_id(xml, diagnostics_out=diagnostics_out)
            if found_grupi == grupi_id:
                tl = extract_tekstiliik(xml, diagnostics_out=diagnostics_out)
                if tl in ("algtekst", ""):
                    return candidate
                same_group_non_algtekst += 1
                # Found a terviktekst with the right grupiId — keep looking for algtekst
            elif found_grupi:
                different_group += 1  # different statute; keep probing
        _record_rt_xml_metadata_diagnostic(
            diagnostics_out,
            rule_id="ee_algtekst_probe_no_match",
            reason="RT algtekst discovery probe exhausted the bounded candidate window without finding an algtekst in the requested group",
            extractor="find_algtekst_aktviide",
            element_name="algtekst",
            phase="acquisition",
            detail={
                "grupi_id": grupi_id,
                "probe_below": probe_below,
                "attempted_candidates": attempted,
                "fetch_failures": fetch_failures,
                "same_group_non_algtekst": same_group_non_algtekst,
                "different_group": different_group,
            },
        )
        return None

    _record_rt_xml_metadata_diagnostic(
        diagnostics_out,
        rule_id="ee_algtekst_probe_not_requested",
        reason="RT algtekst discovery was not attempted because no probe boundary was supplied",
        extractor="find_algtekst_aktviide",
        element_name="probe_below",
        phase="acquisition",
        detail={"grupi_id": grupi_id},
    )
    return None


# ---------------------------------------------------------------------------
# PIT oracle selection
# ---------------------------------------------------------------------------

def get_oracle_aktviide_for_pit(
    grupi_id: str,
    as_of: str,
    archive: Any = None,
    diagnostics_out: list[RedactionsFeedDiagnostic] | None = None,
) -> str | None:
    """Return aktViide of the consolidated redaction active at as_of.

    Picks the latest redaction whose effective date <= as_of.
    Returns None if no such redaction exists (as_of predates all redactions).
    """
    redactions = fetch_redactions_feed(grupi_id, archive, diagnostics_out=diagnostics_out)
    ascending  = sorted(redactions, key=lambda r: r.effective)
    result: str | None = None
    for r in ascending:
        if r.effective and r.effective <= as_of:
            result = r.aktViide
    return result
