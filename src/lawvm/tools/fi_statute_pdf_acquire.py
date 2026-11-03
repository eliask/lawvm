"""``fi-statute-pdf-acquire`` — the SPECIAL opendata full-text statute PDF ACQUISITION tool .

This is an ACQUISITION tool, **firewalled from the deterministic replay/reading pipeline**. It does
NETWORK I/O (it fetches PDFs from the Finlex opendata API) and is therefore kept OUT of the replay
import graph: no replay/reading module imports it (asserted by
``tests/test_fi_statute_pdf_acquire_firewall.py``). It exists solely to GROW the independent PDF↔XML
statute census (:mod:`lawvm.finland.statute_ir_equivalence_slice`) by acquiring the SOURCE witnesses (full-text
original-statute PDFs) the farchive does not systematically hold.

WHAT IT DOES
------------
1. ENUMERATE the ``sd`` original-statute XML universe from ``data/finlex.farchive`` (the REFERENCE
   witnesses we already hold at scale) by the farchive locator index — parsing ``(year, number)`` by
   SPLITTING the locator (no regex), keeping only BARE-integer statutes (versioned ``39-001`` /
   ``1-000`` consolidated numbers are excluded, exactly as the census pairing does).

2. Draw a SEED-FROZEN, PRE-DECLARED random sample over the FULL ``sd`` universe (all years — NOT
   biased toward recent / PDF-having statutes, which would cherry-pick toward yield). The sample is
   the denominator-defining step: it is frozen BEFORE any fetch result is known and is re-derivable
   from ``(seed, n_candidates, universe snapshot)``. ``--seed`` and ``--n-candidates`` are declared
   with fixed defaults.

3. For each sampled statute, fetch the opendata full-text PDF
   ``https://opendata.finlex.fi/finlex/avoindata/v1/akn/fi/act/statute/{year}/{number}/fin@/main.pdf``
   (this IS :func:`lawvm.finland.statute_ir_equivalence_slice.pdf_locator` — the census-enumerated locator ==
   the fetch URL). POLITE: sequential, inter-request delay, timeout, retry-with-backoff on
   5xx/transient, skip-if-already-present, ``%PDF`` magic validation. Outcomes are TYPED and counted,
   never silently dropped:
     * ``acquired``          — 200 + a real ``%PDF`` body, stored;
     * ``pdf_unavailable``   — 404 (the statute has no opendata full-text PDF; pre-opendata era);
     * ``fetch_error``       — any other HTTP status, transport error, or non-PDF body.

4. STORE each acquired PDF into a DEDICATED, gitignored ``data/finlex_statute_pdf.farchive`` — NOT the
   shared ``data/finlex.farchive`` — under the EXACT locator the census enumerates
   (:func:`lawvm.finland.statute_ir_equivalence_slice.pdf_locator`), AND copy the statute's ``sd`` reference XML
   (byte-identical, its digest recorded) into the same dedicated farchive under
   :func:`lawvm.finland.statute_ir_equivalence_slice.xml_locator`. The dedicated farchive is thus SELF-CONTAINED
   (both witnesses under the exact census locators), so the #48 census machinery runs over it with only
   a ``members=`` addition to :func:`lawvm.tools.fi_statute_ir_census.assess_slice` and ZERO change to
   the pairing / lowering / resolution.

   WHY A DEDICATED FARCHIVE (the storage tradeoff, surfaced deliberately). ``data/finlex.farchive`` is
   a symlink into the SHARED real data corpus (an out-of-repo directory) read by every
   worktree and the main checkout. Appending the acquired PDFs there would (a) mutate the shared real
   corpus, and (b) silently GROW the objective slice ``enumerate_slice_from_farchive`` re-derives,
   breaking the FROZEN pilot manifest test (``SLICE_STATUTES == ((2018, 1121),)``) in EVERY checkout.
   The dedicated farchive keeps the shared corpus pristine and the pilot test green everywhere; its
   only cost is that the census reads the reference XML from a byte-identical COPY (digest-verified) and
   that the census over the acquired sample is reproducible where acquisition ran (or by re-running
   acquisition from the frozen seed).

5. EMIT an acquisition MANIFEST (JSON): seed, n_candidates, universe snapshot size, the sampled
   ``(year, number)`` list, per-item outcome + status + sha256 + byte count, and the outcome counts.
   NO real statute text — locators + counts + hashes only.

The HTTP + rate-limit + store-if-new + ``%PDF`` semantics mirror
:mod:`lawvm.uk_legislation.pdf_acquire` (same ``LAWVM_USER_AGENT``, monotonic-timer delay,
digest-dedup ``store``).
"""
import argparse
import hashlib
import json
import random
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lawvm.core.http_identity import LAWVM_USER_AGENT
from lawvm.corpus_store import resolve_farchive_path
from lawvm.finland import statute_ir_equivalence_slice as slice_mod

# --------------------------------------------------------------------------- #
# PRE-DECLARED sample parameters (declared BEFORE any fetch result is known).  #
# --------------------------------------------------------------------------- #

#: The frozen default seed. The sample is a pure function of (seed, n_candidates, universe snapshot).
DEFAULT_SEED: int = 20260715
#: The frozen default candidate count (owner-bounded 100–1000; network authorized for THIS bound only).
DEFAULT_N_CANDIDATES: int = 500

#: The dedicated (gitignored) farchive the acquired PDFs + copied reference XML are stored into. NOT the
#: shared ``data/finlex.farchive`` — see the module docstring for the storage tradeoff.
DEFAULT_ACQUIRED_FARCHIVE_REL: str = str(
    resolve_farchive_path(
        "finlex_statute_pdf.farchive",
        explicit_env="LAWVM_FINLEX_STATUTE_PDF_FARCHIVE_DB",
    )[0]
)

#: The source (reference-XML) farchive the ``sd`` universe is enumerated from and XML copied from.
DEFAULT_FINLEX_FARCHIVE_REL: str = slice_mod.FARCHIVE_REL

_USER_AGENT = LAWVM_USER_AGENT
#: Courteous default inter-request delay (seconds) — opendata.finlex.fi is a public government API.
_DEFAULT_DELAY: float = 0.5
_DEFAULT_TIMEOUT: float = 60.0
#: Retry budget for 5xx / transient transport errors (NOT for 404 / other 4xx — those are terminal).
_MAX_RETRIES: int = 3
_BACKOFF_BASE: float = 1.0

#: The TYPED acquisition outcomes (every sampled statute lands in exactly one — never silently dropped).
OUTCOME_ACQUIRED = "acquired"
OUTCOME_UNAVAILABLE = "pdf_unavailable"
OUTCOME_ERROR = "fetch_error"

# --------------------------------------------------------------------------- #
# Universe enumeration + seed-frozen sampling.                                 #
# --------------------------------------------------------------------------- #


def enumerate_sd_universe(finlex_path: str) -> tuple[tuple[int, int], ...]:
    """Enumerate the ``sd`` original-statute XML universe (BARE-integer statutes only), sorted.

    Reads only the farchive locator index. Parses ``(year, number)`` by SPLITTING each
    ``finlex://sd/{year}/{number}/fin/main.xml`` locator (no regex), keeping only statutes whose
    number is a bare integer (versioned / consolidated numbers like ``39-001`` or ``1-000`` are
    excluded — exactly the census's pairing criterion). This is the REFERENCE-witness universe the
    sample is drawn over, and its size is the denominator snapshot recorded in the manifest.
    """
    from farchive import Farchive

    fa = Farchive(finlex_path, readonly=True)
    try:
        locs = fa.locators(f"{slice_mod._XML_PREFIX}/%/%/{slice_mod.SLICE_LANG}/main.xml")
    finally:
        fa.close()
    pairs: set[tuple[int, int]] = set()
    for loc in locs:
        pair = slice_mod._parse_year_number(loc, marker="sd")
        if pair is not None:
            pairs.add(pair)
    return tuple(sorted(pairs))


def draw_sample(
    universe: tuple[tuple[int, int], ...], *, seed: int, n_candidates: int
) -> tuple[tuple[int, int], ...]:
    """Draw the SEED-FROZEN random sample over the FULL universe, returned sorted.

    A pure function of ``(universe, seed, n_candidates)``: the same three inputs always yield the same
    sample, so the denominator is frozen and re-derivable. The whole universe is the population — NO
    bias toward recent / PDF-having statutes (that would cherry-pick toward yield and violate
    denominator honesty). If ``n_candidates`` exceeds the universe, the whole universe is the sample.
    """
    population = sorted(universe)
    k = min(n_candidates, len(population))
    rng = random.Random(seed)
    drawn = rng.sample(population, k)
    return tuple(sorted(drawn))


# --------------------------------------------------------------------------- #
# HTTP (mirrors uk_legislation.pdf_acquire: UA header, monotonic-timer delay). #
# --------------------------------------------------------------------------- #


def _http_get(
    url: str,
    *,
    delay: float = _DEFAULT_DELAY,
    last_time: list[float] | None = None,
    timeout: float = _DEFAULT_TIMEOUT,
) -> tuple[bytes | None, int | None]:
    """Fetch *url* with a courteous inter-request delay. Returns ``(data, status)``; data None on error."""
    if last_time is not None and last_time:
        elapsed = time.monotonic() - last_time[0]
        if elapsed < delay:
            time.sleep(delay - elapsed)

    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
            if last_time is not None:
                last_time[:] = [time.monotonic()]
            return data, getattr(resp, "status", 200)
    except urllib.error.HTTPError as exc:
        if last_time is not None:
            last_time[:] = [time.monotonic()]
        return None, exc.code
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
        if last_time is not None:
            last_time[:] = [time.monotonic()]
        return None, None


def _http_get_with_retry(
    url: str,
    *,
    delay: float,
    last_time: list[float],
    timeout: float,
    max_retries: int = _MAX_RETRIES,
) -> tuple[bytes | None, int | None]:
    """``_http_get`` with exponential backoff on 5xx / transient transport errors ONLY.

    A 404 (or any other 4xx) is a TERMINAL answer about availability, not a transient fault, so it is
    returned immediately without retry. A 5xx or a transport error (status ``None``) is retried up to
    ``max_retries`` times with exponential backoff, then returned as-is (typed ``fetch_error`` upstream).
    """
    data, status = _http_get(url, delay=delay, last_time=last_time, timeout=timeout)
    attempt = 0
    while data is None and (status is None or 500 <= status < 600) and attempt < max_retries:
        time.sleep(_BACKOFF_BASE * (2 ** attempt))
        attempt += 1
        data, status = _http_get(url, delay=delay, last_time=last_time, timeout=timeout)
    return data, status


def _looks_like_pdf(data: bytes) -> bool:
    """A real PDF starts with ``%PDF-`` (allowing a small BOM/whitespace lead-in)."""
    head = data.lstrip(b"\xef\xbb\xbf \t\r\n")[:16]
    return head.startswith(b"%PDF-")


# --------------------------------------------------------------------------- #
# Acquisition.                                                                 #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class ItemOutcome:
    """The TYPED outcome for one sampled statute (loci + counts + hashes only — no statute text)."""

    year: int
    number: int
    statute_id: str
    pdf_locator: str
    xml_locator: str
    outcome: str
    http_status: int | None = None
    pdf_sha256: str | None = None
    pdf_bytes: int | None = None
    xml_sha256: str | None = None
    already_present: bool = False
    detail: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "year": self.year,
            "number": self.number,
            "statute_id": self.statute_id,
            "pdf_locator": self.pdf_locator,
            "xml_locator": self.xml_locator,
            "outcome": self.outcome,
            "http_status": self.http_status,
            "already_present": self.already_present,
        }
        if self.pdf_sha256 is not None:
            d["pdf_sha256"] = self.pdf_sha256
        if self.pdf_bytes is not None:
            d["pdf_bytes"] = self.pdf_bytes
        if self.xml_sha256 is not None:
            d["xml_sha256"] = self.xml_sha256
        if self.detail is not None:
            d["detail"] = self.detail
        return d


def _store_pdf_if_new(acquired_fa: Any, locator: str, data: bytes) -> None:
    """Store the PDF under the census locator (storage_class ``pdf``) only if its digest is new."""
    digest = hashlib.sha256(data).hexdigest()
    spans = acquired_fa.history(locator)
    if spans and spans[-1].digest == digest:
        observe = getattr(acquired_fa, "observe", None)
        if callable(observe):
            observe(locator, digest)
        return
    acquired_fa.store(locator, data, storage_class="pdf")


def _copy_reference_xml(finlex_fa: Any, acquired_fa: Any, xml_locator: str) -> str | None:
    """Copy the ``sd`` reference XML from the source farchive into the dedicated one (digest-dedup).

    Returns the XML sha256 (so the manifest records the reference witness identity), or None if the
    reference XML is unexpectedly absent from the source farchive (should not happen — the sample is
    drawn FROM the ``sd`` XML universe).
    """
    xml_bytes = finlex_fa.get(xml_locator)
    if not xml_bytes:
        return None
    digest = hashlib.sha256(xml_bytes).hexdigest()
    spans = acquired_fa.history(xml_locator)
    if spans and spans[-1].digest == digest:
        observe = getattr(acquired_fa, "observe", None)
        if callable(observe):
            observe(xml_locator, digest)
        return digest
    acquired_fa.store(xml_locator, xml_bytes, storage_class="xml")
    return digest


def acquire_one(
    finlex_fa: Any,
    acquired_fa: Any,
    year: int,
    number: int,
    *,
    delay: float,
    timer: list[float],
    timeout: float,
    verbose: bool = False,
) -> ItemOutcome:
    """Acquire one sampled statute's PDF into the dedicated farchive; return its TYPED outcome.

    Idempotent: if the PDF is already in the dedicated farchive, records ``acquired``
    (``already_present=True``) without a network call. Otherwise fetches politely, validates the
    ``%PDF`` magic, stores the PDF + copies the reference XML, and types the outcome.
    """
    sid = slice_mod.statute_id(year, number)
    pdf_loc = slice_mod.pdf_locator(year, number)
    xml_loc = slice_mod.xml_locator(year, number)

    if acquired_fa.has(pdf_loc):
        cached = acquired_fa.get(pdf_loc)
        xml_sha = _copy_reference_xml(finlex_fa, acquired_fa, xml_loc)
        if verbose:
            print(f"  {sid}: cached  {pdf_loc}")
        return ItemOutcome(
            year=year, number=number, statute_id=sid,
            pdf_locator=pdf_loc, xml_locator=xml_loc,
            outcome=OUTCOME_ACQUIRED, http_status=200,
            pdf_sha256=hashlib.sha256(cached).hexdigest() if cached else None,
            pdf_bytes=len(cached) if cached else None,
            xml_sha256=xml_sha, already_present=True,
        )

    data, status = _http_get_with_retry(
        pdf_loc, delay=delay, last_time=timer, timeout=timeout
    )
    if data is None:
        if status == 404:
            if verbose:
                print(f"  {sid}: pdf_unavailable (404)")
            return ItemOutcome(
                year=year, number=number, statute_id=sid,
                pdf_locator=pdf_loc, xml_locator=xml_loc,
                outcome=OUTCOME_UNAVAILABLE, http_status=404,
            )
        if verbose:
            print(f"  {sid}: fetch_error (status={status})")
        return ItemOutcome(
            year=year, number=number, statute_id=sid,
            pdf_locator=pdf_loc, xml_locator=xml_loc,
            outcome=OUTCOME_ERROR, http_status=status,
            detail="transport_error" if status is None else f"http_{status}",
        )
    if not _looks_like_pdf(data):
        if verbose:
            print(f"  {sid}: fetch_error (not_a_pdf, {len(data)} bytes)")
        return ItemOutcome(
            year=year, number=number, statute_id=sid,
            pdf_locator=pdf_loc, xml_locator=xml_loc,
            outcome=OUTCOME_ERROR, http_status=status,
            pdf_bytes=len(data), detail="not_a_pdf",
        )

    _store_pdf_if_new(acquired_fa, pdf_loc, data)
    xml_sha = _copy_reference_xml(finlex_fa, acquired_fa, xml_loc)
    if verbose:
        print(f"  {sid}: acquired  {len(data):,} bytes  -> {pdf_loc}")
    return ItemOutcome(
        year=year, number=number, statute_id=sid,
        pdf_locator=pdf_loc, xml_locator=xml_loc,
        outcome=OUTCOME_ACQUIRED, http_status=status,
        pdf_sha256=hashlib.sha256(data).hexdigest(), pdf_bytes=len(data),
        xml_sha256=xml_sha,
    )


@dataclass
class AcquisitionManifest:
    """The acquisition manifest — the frozen sample + typed per-item outcomes + counts (no text)."""

    seed: int
    n_candidates: int
    universe_size: int
    finlex_farchive: str
    acquired_farchive: str
    opendata_base: str
    sample: tuple[tuple[int, int], ...]
    items: list[ItemOutcome] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        out = {OUTCOME_ACQUIRED: 0, OUTCOME_UNAVAILABLE: 0, OUTCOME_ERROR: 0}
        for it in self.items:
            out[it.outcome] = out.get(it.outcome, 0) + 1
        return out

    def availability_by_decade(self) -> dict[str, dict[str, int]]:
        """Per-decade {acquired, pdf_unavailable, fetch_error} — surfaces the era boundary."""
        by: dict[str, dict[str, int]] = {}
        for it in self.items:
            dec = f"{(it.year // 10) * 10}s"
            row = by.setdefault(dec, {OUTCOME_ACQUIRED: 0, OUTCOME_UNAVAILABLE: 0, OUTCOME_ERROR: 0})
            row[it.outcome] = row.get(it.outcome, 0) + 1
        return dict(sorted(by.items()))

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": "fi-statute-pdf-acquire",
            "seed": self.seed,
            "n_candidates": self.n_candidates,
            "universe_size": self.universe_size,
            "finlex_farchive": self.finlex_farchive,
            "acquired_farchive": self.acquired_farchive,
            "opendata_base": self.opendata_base,
            "sample_size": len(self.sample),
            "sample": [[y, n] for (y, n) in self.sample],
            "counts": self.counts(),
            "availability_by_decade": self.availability_by_decade(),
            "items": [it.to_dict() for it in self.items],
        }


def run_acquisition(
    *,
    finlex_path: str,
    acquired_path: str,
    seed: int = DEFAULT_SEED,
    n_candidates: int = DEFAULT_N_CANDIDATES,
    delay: float = _DEFAULT_DELAY,
    timeout: float = _DEFAULT_TIMEOUT,
    verbose: bool = False,
) -> AcquisitionManifest:
    """Enumerate the universe, draw the frozen sample, acquire each PDF, return the manifest.

    Sequential + polite (one shared monotonic-timer delay). Idempotent/resumable: PDFs already in the
    dedicated farchive are skipped, so a re-run only fetches what is still missing.
    """
    from farchive import Farchive

    universe = enumerate_sd_universe(finlex_path)
    sample = draw_sample(universe, seed=seed, n_candidates=n_candidates)

    manifest = AcquisitionManifest(
        seed=seed,
        n_candidates=n_candidates,
        universe_size=len(universe),
        finlex_farchive=finlex_path,
        acquired_farchive=acquired_path,
        opendata_base=slice_mod._PDF_PREFIX,
        sample=sample,
    )

    Path(acquired_path).parent.mkdir(parents=True, exist_ok=True)
    finlex_fa = Farchive(finlex_path, readonly=True)
    acquired_fa = Farchive(acquired_path)
    timer: list[float] = [0.0]
    try:
        for idx, (year, number) in enumerate(sample, start=1):
            manifest.items.append(
                acquire_one(
                    finlex_fa, acquired_fa, year, number,
                    delay=delay, timer=timer, timeout=timeout, verbose=verbose,
                )
            )
            if verbose and (idx % 25 == 0 or idx == len(sample)):
                c = manifest.counts()
                print(
                    f"  [{idx}/{len(sample)}] acquired={c[OUTCOME_ACQUIRED]} "
                    f"unavailable={c[OUTCOME_UNAVAILABLE]} error={c[OUTCOME_ERROR]}",
                    flush=True,
                )
    finally:
        finlex_fa.close()
        acquired_fa.close()
    return manifest


def acquired_slice_members(acquired_path: str) -> tuple[tuple[int, int], ...]:
    """Re-derive the census members from the dedicated farchive (the objective locator criterion).

    Applies :func:`lawvm.finland.statute_ir_equivalence_slice.enumerate_slice_from_farchive` to the dedicated
    farchive: since it holds BOTH the acquired PDF and the copied XML under the exact census locators,
    this returns EXACTLY the acquired statutes — the census denominator over the acquired sample.
    """
    return slice_mod.enumerate_slice_from_farchive(acquired_path)


# --------------------------------------------------------------------------- #
# CLI.                                                                         #
# --------------------------------------------------------------------------- #


def main(args: argparse.Namespace) -> None:
    finlex_path = getattr(args, "finlex", None) or DEFAULT_FINLEX_FARCHIVE_REL
    acquired_path = getattr(args, "acquired", None) or DEFAULT_ACQUIRED_FARCHIVE_REL
    seed = int(getattr(args, "seed", DEFAULT_SEED))
    n_candidates = int(getattr(args, "n_candidates", DEFAULT_N_CANDIDATES))
    delay = float(getattr(args, "delay", _DEFAULT_DELAY))
    timeout = float(getattr(args, "timeout", _DEFAULT_TIMEOUT))
    verbose = bool(getattr(args, "verbose", False))

    if not Path(finlex_path).exists():
        raise SystemExit(f"error: source finlex farchive not found: {finlex_path}")

    manifest = run_acquisition(
        finlex_path=finlex_path,
        acquired_path=acquired_path,
        seed=seed,
        n_candidates=n_candidates,
        delay=delay,
        timeout=timeout,
        verbose=verbose,
    )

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
            f"fi-statute-pdf-acquire: seed={seed} n_candidates={n_candidates} "
            f"universe={manifest.universe_size} sample={len(manifest.sample)}"
        )
        print(
            f"  acquired={c[OUTCOME_ACQUIRED]} pdf_unavailable={c[OUTCOME_UNAVAILABLE]} "
            f"fetch_error={c[OUTCOME_ERROR]}  -> {acquired_path}"
        )
        for dec, row in manifest.availability_by_decade().items():
            print(
                f"    {dec}: acquired={row[OUTCOME_ACQUIRED]} "
                f"unavailable={row[OUTCOME_UNAVAILABLE]} error={row[OUTCOME_ERROR]}"
            )
        if manifest_path:
            print(f"  manifest -> {manifest_path}")
