"""``lawvm fi-parallel-witness`` — cross-language (fin↔swe) invariant-token verifier.

A FREE, zero-shared-prior fidelity witness over the Finlex corpus. Finland is
bilingual: every statute (``sd/<y>/<n>/{fin,swe}/main.xml``) and government
proposal (``.../{fin@,swe@}/main.pdf``) carries an official, INDEPENDENTLY
typeset Swedish version. The two versions share no OCR/model/reading prior, yet
their language-invariant tokens — statute citations ``num/year`` (and optionally
monetary amounts / integers) — must be identical. A token that differs between
the two reads is a candidate MISREAD in one of them (the confusability kernel
``l``/``1``, ``O``/``0``, digit transposition), caught with zero shared prior.

This is a READ-ONLY census CLI, ADDITIVE to the ingest pipeline (it never writes
the derived-IR store). It REUSES the reading lane: statute XML is read as its
element text; HE PDFs are read through the pdfium text layer (the same substrate
as ``fi-scan-stratum`` / the born-digital geom lane). The pure cross-check lives
in :mod:`lawvm.ingest.parallel_text_witness`; this driver owns only I/O, pairing,
and reporting.

``--seed-misread`` PROVES the witness: it picks a pair whose FI/SV citations
already agree, injects a single confusability misread (``0``→``O``) into ONE FI
citation, and shows the Swedish parallel flags exactly that token — a real
end-to-end catch without any shared prior.

Determinism (AGENTS.md §0): pairing and the per-pair cross-check are pure
functions of the archived bytes; output is content-key sorted by pair id. A pair
that cannot be read is a typed ``unreadable`` record, never a crash.
"""
import argparse
import json
import threading
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from collections.abc import Sequence

from lawvm.corpus_store import resolve_farchive_path
from lawvm.ingest.parallel_text_witness import (
    ALL_KINDS,
    FINLEX_INVARIANT_SPEC,
    InvariantSpec,
    ParallelWitnessResult,
    witness_pair,
)

# pdfium C state is process-global + not thread-safe (see fi_scan_stratum): keep
# the ThreadPool for overlapping farchive I/O but serialise every pdfium critical
# section under one module lock.
_PDFIUM_LOCK = threading.Lock()

_FINLEX_DEFAULT = str(resolve_farchive_path("finlex.farchive")[0])
_HE_DEFAULT = str(
    resolve_farchive_path(
        "fi_government_proposal.farchive",
        explicit_env="LAWVM_HE_FARCHIVE_DB",
    )[0]
)
_DEFAULT_WORKERS = 6

SOURCE_STATUTE = "statute"
SOURCE_HE = "he"

# ---------------------------------------------------------------------------
# Reading lane
# ---------------------------------------------------------------------------

def _xml_text(xml_bytes: bytes) -> str:
    """Element text of a Finlex ``main.xml`` (whitespace-joined). Raises on junk."""
    root = ET.fromstring(xml_bytes)
    return " ".join(root.itertext())


def _pdf_text_layer(pdf_bytes: bytes) -> str:
    """Full pdfium text-layer read of a PDF (the born-digital reading substrate).

    Serialised under the process-global pdfium lock; pages iterate serially.
    """
    import importlib

    pdfium = importlib.import_module("pypdfium2")
    with _PDFIUM_LOCK:
        doc = pdfium.PdfDocument(pdf_bytes)
        try:
            parts: list[str] = []
            for i in range(len(doc)):
                textpage = doc[i].get_textpage()
                try:
                    parts.append(textpage.get_text_range())
                finally:
                    close = getattr(textpage, "close", None)
                    if close is not None:
                        close()
            return "\n".join(parts)
        finally:
            doc.close()


def _read_text(archive_path: str, locator: str, *, source: str) -> str:
    """Read one locator into text via the appropriate reading lane."""
    from farchive import Farchive

    fa = Farchive(archive_path, readonly=True)
    try:
        span = fa.resolve(locator)
        if span is None:
            raise ValueError(f"locator not resolvable: {locator}")
        data = fa.read(span.digest)
        if not data:
            raise ValueError(f"empty bytes: {locator}")
        return _xml_text(data) if source == SOURCE_STATUTE else _pdf_text_layer(data)
    finally:
        fa.close()


# ---------------------------------------------------------------------------
# Pairing
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class LangPair:
    """One fin↔swe pairing: a stable pair id and the two language locators."""

    pair_id: str
    fin_locator: str
    swe_locator: str


def _pair_by_marker(
    archive_path: str,
    *,
    suffix: str,
    prefix: str,
    fin_marker: str,
    swe_marker: str,
) -> list[LangPair]:
    """Generic fin/swe pairing by locator marker substitution (deterministic)."""
    from farchive import Farchive

    fa = Farchive(archive_path, readonly=True)
    try:
        locs = [
            loc
            for loc in fa.locators()
            if loc.endswith(suffix) and prefix in loc
        ]
    finally:
        fa.close()

    fin: dict[str, str] = {}
    swe: dict[str, str] = {}
    for loc in locs:
        if fin_marker in loc:
            fin[loc.replace(fin_marker, "/@/")] = loc
        elif swe_marker in loc:
            swe[loc.replace(swe_marker, "/@/")] = loc

    pairs: list[LangPair] = []
    for key in sorted(set(fin) & set(swe)):
        pairs.append(
            LangPair(pair_id=key, fin_locator=fin[key], swe_locator=swe[key])
        )
    return pairs


def _statute_pairs(archive_path: str) -> list[LangPair]:
    """Enumerate ``sd/<y>/<n>`` statutes present in BOTH fin and swe XML."""
    return _pair_by_marker(
        archive_path,
        suffix="/main.xml",
        prefix="finlex://sd/",
        fin_marker="/fin/",
        swe_marker="/swe/",
    )


def _he_pairs(archive_path: str) -> list[LangPair]:
    """Enumerate HE proposals present in BOTH fin@ and swe@ PDF."""
    return _pair_by_marker(
        archive_path,
        suffix="/main.pdf",
        prefix="akn/fi/doc/government-proposal/",
        fin_marker="/fin@/",
        swe_marker="/swe@/",
    )


def enumerate_pairs(archive_path: str, *, source: str) -> list[LangPair]:
    if source == SOURCE_STATUTE:
        return _statute_pairs(archive_path)
    if source == SOURCE_HE:
        return _he_pairs(archive_path)
    raise ValueError(f"unknown source: {source!r}")


# ---------------------------------------------------------------------------
# Census
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class PairRecord:
    """One pair's witness verdict (or a typed unreadable/read-error)."""

    pair_id: str
    verdict: str  # "clean | disagreement" | "unreadable"
    n_disagreements: int
    result: ParallelWitnessResult | None


def _inject_confusable_misread(text: str) -> str:
    """Corrupt the FIRST full-year citation with a single ``0``→``O`` misread.

    Simulates the confusability-kernel error a PDF/OCR read can make on ONE
    citation. Only the first ``.../NNNN`` year containing a ``0`` is touched; the
    rest of the text is byte-identical, so the witness must flag exactly that
    token. Returns the text unchanged if no such citation exists (caller skips).
    """
    import re

    # Seed-only misread injector for the --seed-misread PROOF path: not a
    # production recognizer, mints no op, synthetically corrupts one citation to
    # demonstrate the cross-language catch.
    # lawvm-regex: diagnostic seed-only misread injector for --seed-misread proof (no production op)
    for m in re.finditer(r"(?<![\d/])(\d{1,4})/(\d{4})(?![\d/])", text):
        year = m.group(2)
        if "0" not in year:
            continue
        corrupted = m.group(1) + "/" + year.replace("0", "O", 1)
        return text[: m.start()] + corrupted + text[m.end():]
    return text


def _witness_one(
    pair: LangPair,
    *,
    archive_path: str,
    source: str,
    spec: InvariantSpec,
    seed_misread: bool = False,
) -> PairRecord:
    """Read both language versions, cross-check; never raises (typed record)."""
    try:
        fin_text = _read_text(archive_path, pair.fin_locator, source=source)
        swe_text = _read_text(archive_path, pair.swe_locator, source=source)
    # lawvm-failloud: unreadable language pair is retained as the typed PairRecord status.
    except Exception:  # a bad read is a typed record, not a crash (§1.8)
        return PairRecord(pair.pair_id, "unreadable", 0, None)

    if seed_misread:
        fin_text = _inject_confusable_misread(fin_text)

    result = witness_pair(
        pair.pair_id, fin_text, swe_text, spec=spec,
        left_label="fin", right_label="swe",
    )
    verdict = "clean" if result.agrees else "disagreement"
    return PairRecord(pair.pair_id, verdict, len(result.disagreements), result)


@dataclass(frozen=True, slots=True)
class CensusReport:
    source: str
    records: tuple[PairRecord, ...]

    @property
    def n_pairs(self) -> int:
        return len(self.records)

    @property
    def n_clean(self) -> int:
        return sum(r.verdict == "clean" for r in self.records)

    @property
    def n_disagreement(self) -> int:
        return sum(r.verdict == "disagreement" for r in self.records)

    @property
    def n_unreadable(self) -> int:
        return sum(r.verdict == "unreadable" for r in self.records)

    @property
    def disagreeing(self) -> tuple[PairRecord, ...]:
        return tuple(r for r in self.records if r.verdict == "disagreement")


def census(
    *,
    archive_path: str,
    source: str,
    spec: InvariantSpec,
    limit: int | None = None,
    workers: int = _DEFAULT_WORKERS,
    pairs: Sequence[LangPair] | None = None,
) -> CensusReport:
    """Cross-check every fin/swe pair; deterministic content-key sorted report."""
    if pairs is None:
        pairs = enumerate_pairs(archive_path, source=source)
    selected = list(pairs)[:limit] if limit is not None else list(pairs)

    records: list[PairRecord] = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {
            pool.submit(
                _witness_one, p, archive_path=archive_path, source=source, spec=spec
            ): p
            for p in selected
        }
        for fut in as_completed(futures):
            records.append(fut.result())

    records.sort(key=lambda r: r.pair_id)
    return CensusReport(source=source, records=tuple(records))


# ---------------------------------------------------------------------------
# Emit
# ---------------------------------------------------------------------------

def render_text(report: CensusReport, *, show: str = "disagreement") -> str:
    lines: list[str] = []
    lines.append(
        f"fi-parallel-witness [{report.source}] "
        f"pairs={report.n_pairs} clean={report.n_clean} "
        f"disagreement={report.n_disagreement} unreadable={report.n_unreadable}"
    )
    for rec in report.records:
        if show == "disagreement" and rec.verdict != "disagreement":
            continue
        if show == "all" or rec.verdict == "disagreement":
            lines.append(f"  {rec.pair_id}: {rec.verdict} ({rec.n_disagreements})")
            if rec.result is not None:
                for d in rec.result.disagreements:
                    lines.append(f"      {d.as_message()}")
    return "\n".join(lines) + "\n"


def render_json(report: CensusReport) -> str:
    payload = {
        "source": report.source,
        "counts": {
            "pairs": report.n_pairs,
            "clean": report.n_clean,
            "disagreement": report.n_disagreement,
            "unreadable": report.n_unreadable,
        },
        "disagreements": [
            {
                "pair_id": rec.pair_id,
                "tokens": [
                    {
                        "kind": d.kind,
                        "canonical": d.canonical,
                        "present_in": d.present_in,
                        "absent_from": d.absent_from,
                        "surfaces": list(d.surfaces),
                    }
                    for d in (rec.result.disagreements if rec.result else ())
                ],
            }
            for rec in report.disagreeing
        ],
    }
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def _spec_from_args(args: argparse.Namespace) -> InvariantSpec:
    kinds = (
        tuple(args.kinds)
        if getattr(args, "kinds", None)
        else FINLEX_INVARIANT_SPEC.compare_kinds
    )
    return InvariantSpec(name="cli", compare_kinds=kinds)


def _run_seed_demo(
    *, archive_path: str, source: str, spec: InvariantSpec, limit: int
) -> str:
    """Find a clean pair, inject one misread into the FI read, prove the catch."""
    pairs = enumerate_pairs(archive_path, source=source)[:limit]
    for pair in pairs:
        base = _witness_one(pair, archive_path=archive_path, source=source, spec=spec)
        if base.verdict != "clean":
            continue
        seeded = _witness_one(
            pair, archive_path=archive_path, source=source, spec=spec,
            seed_misread=True,
        )
        if seeded.verdict == "disagreement":
            lines = [
                "fi-parallel-witness --seed-misread PROOF",
                f"  pair          : {pair.pair_id}",
                f"  fin locator   : {pair.fin_locator}",
                f"  swe locator   : {pair.swe_locator}",
                "  baseline      : clean (FI/SV invariants agree)",
                "  after 0->O misread injected into ONE fin citation:",
            ]
            if seeded.result is not None:
                for d in seeded.result.disagreements:
                    lines.append(f"      {d.as_message()}")
            lines.append(
                "  => the Swedish parallel caught the seeded misread "
                "with zero shared prior."
            )
            return "\n".join(lines) + "\n"
    return (
        "fi-parallel-witness --seed-misread: no clean pair with an injectable "
        "full-year citation found in the scanned window (raise --limit).\n"
    )


def main(args: argparse.Namespace) -> None:
    """CLI handler for ``lawvm fi-parallel-witness``."""
    source = args.source
    default_archive = _HE_DEFAULT if source == SOURCE_HE else _FINLEX_DEFAULT
    archive_path = args.archive or default_archive
    spec = _spec_from_args(args)
    workers = args.workers if args.workers else _DEFAULT_WORKERS

    if args.seed_misread:
        out = _run_seed_demo(
            archive_path=archive_path, source=source, spec=spec,
            limit=args.limit or 200,
        )
        print(out, end="")
        return

    report = census(
        archive_path=archive_path, source=source, spec=spec,
        limit=args.limit, workers=workers,
    )
    if args.json:
        out = render_json(report)
    else:
        out = render_text(report, show="all" if args.show_all else "disagreement")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(out)
        print(
            f"fi-parallel-witness → {args.out} (pairs={report.n_pairs} "
            f"clean={report.n_clean} disagreement={report.n_disagreement})"
        )
    else:
        print(out, end="")


__all__ = [
    "SOURCE_STATUTE",
    "SOURCE_HE",
    "LangPair",
    "PairRecord",
    "CensusReport",
    "enumerate_pairs",
    "census",
    "render_text",
    "render_json",
    "main",
    "ALL_KINDS",
]
