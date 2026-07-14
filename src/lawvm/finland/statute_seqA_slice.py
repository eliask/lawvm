"""Sequence-A STATUTE IR-equivalence census — the FROZEN, pre-declared slice MANIFEST (task #48).

This is the statute analogue of :mod:`lawvm.finland.he_seqA_slice`. It fixes — by an OBJECTIVE,
locator-only criterion decided BEFORE any assessment was run — exactly which Finnish statutes the
census ranges over: the ones for which the finlex farchive holds BOTH an independent full-text
statute **PDF** source witness AND the official statute **XML** reference witness, so the census can
be a genuinely INDEPENDENT PDF↔XML lane (never a shared-parser XML↔XML exact — the ~93.1% statute
IR-equivalence campaign compares an XML-amendment-applied IR against an XML-consolidated oracle, BOTH
lxml/libxml2 lineage, which #18 demoted; that is NOT this lane).

THE PRE-DECLARED SLICE CRITERION (objective, reproducible, content-independent)
------------------------------------------------------------------------------
The slice is EVERY ``(year, number)`` statute for which ``data/finlex.farchive`` holds BOTH:

    https://opendata.finlex.fi/finlex/avoindata/v1/akn/fi/act/statute/<year>/<number>/fin@/main.pdf
    finlex://sd/<year>/<number>/fin/main.xml

i.e. the ORIGINAL-statute full-text PDF (from the Finlex opendata endpoint) AND the ORIGINAL statute
XML (the ``sd`` säädös scheme). Both are the SAME statute at the SAME (original-enactment) version, so
a body comparison is meaningful. The consolidated-statute PDFs the farchive also holds are DELIBERATELY
excluded: they are a DIFFERENT (consolidated) version than the ``sd`` original XML — comparing them
would compare different content — and in this farchive they additionally fail to load (a truncated
blob), so they can carry no source reading at all. The criterion is purely locator-based; nothing about
the assessment OUTCOME enters it, so it cannot be cherry-picked toward a REFERENCE_EXACT count.

DENOMINATOR HONESTY — a TINY PILOT SLICE, stated as such
--------------------------------------------------------
Applied to the live farchive the criterion yields a SINGLE statute (``1121/2018``); the farchive holds
statute XML at scale (~118k ``sd`` main.xml) but essentially NO systematic full-text statute PDFs — its
per-statute PDFs are attachment media, and only a handful of full-text statute PDFs were ever fetched
from the opendata endpoint. So the honest available denominator for an INDEPENDENT PDF↔XML statute
census is one statute / its section-cells. This is reported as a PILOT slice of the full statute
corpus, never as the whole corpus; growing it is an ACQUISITION task (fetch the opendata full-text
statute PDFs at scale), surfaced as explicit future work.

BORN-DIGITAL is an ASSESSED STRATUM of the slice, NOT a filter (mirrors #38).
    The criterion stays purely locator-based; the census runner CLASSIFIES each member into a source
    stratum by its native pdfium text-layer density (:func:`classify_source_stratum`) and keeps it in
    the denominator regardless. For the frozen slice the one member classifies ``born_digital`` — a
    REPORTED census fact, never a pre-filter.
"""
from __future__ import annotations

from typing import Optional

# --------------------------------------------------------------------------- #
# The frozen criterion parameters.                                            #
# --------------------------------------------------------------------------- #

#: The farchive the two witnesses are read from (repo-relative; a symlink into the data corpus).
FARCHIVE_REL: str = "data/finlex.farchive"

#: Language segment (Finnish).
SLICE_LANG: str = "fin"

#: The opendata full-text ORIGINAL-statute PDF endpoint prefix (the SOURCE witness scheme).
_PDF_PREFIX: str = "https://opendata.finlex.fi/finlex/avoindata/v1/akn/fi/act/statute"

#: The ``sd`` original-statute XML scheme prefix (the REFERENCE witness scheme).
_XML_PREFIX: str = "finlex://sd"

#: Born-digital is an ASSESSED STRATUM: a member whose native pdfium text layer carries strictly more
#: than this many non-space characters classifies ``born_digital`` (the same objective threshold #25
#: used). A member at or below it classifies into a thin/empty stratum and stays in the denominator.
BORN_DIGITAL_MIN_NONSPACE: int = 400

#: The source-stratum labels a paired PDF+XML statute is classified into by its PDF text-layer density.
STRATUM_BORN_DIGITAL: str = "born_digital"
STRATUM_SPARSE_OCR_REQUIRED: str = "sparse_text_layer_ocr_required"
STRATUM_NO_TEXT_LAYER: str = "no_text_layer"


def classify_source_stratum(nonspace: int) -> str:
    """Classify a member's PDF source stratum from its text-layer non-space char count (POST-HOC)."""
    if nonspace <= 0:
        return STRATUM_NO_TEXT_LAYER
    if nonspace <= BORN_DIGITAL_MIN_NONSPACE:
        return STRATUM_SPARSE_OCR_REQUIRED
    return STRATUM_BORN_DIGITAL


#: Objective compute cap (documented escape hatch). ``None`` = assess the WHOLE slice (the honest
#: default). If set to an int ``K`` the slice is the first ``K`` statutes by locator sort.
SLICE_PREFIX_CAP: Optional[int] = None

#: THE FROZEN SLICE. The ``(year, number)`` statutes for which the farchive holds BOTH the opendata
#: full-text PDF and the ``sd`` original XML, sorted ascending. Locators/integers only — no statute
#: text. Frozen from the farchive at task time; the census test re-derives and asserts equality.
SLICE_STATUTES: tuple[tuple[int, int], ...] = ((2018, 1121),)


def pdf_locator(year: int, number: int) -> str:
    """The full-text ORIGINAL-statute PDF (source witness) locator for one statute of the slice."""
    return f"{_PDF_PREFIX}/{year}/{number}/{SLICE_LANG}@/main.pdf"


def xml_locator(year: int, number: int) -> str:
    """The ``sd`` original-statute XML (reference witness) locator for one statute of the slice."""
    return f"{_XML_PREFIX}/{year}/{number}/{SLICE_LANG}/main.xml"


def statute_id(year: int, number: int) -> str:
    """The canonical statute id string, e.g. ``1121/2018``."""
    return f"{number}/{year}"


def slice_members() -> tuple[tuple[int, int], ...]:
    """The frozen slice statutes, honoring the (unused) objective prefix cap."""
    members = SLICE_STATUTES
    if SLICE_PREFIX_CAP is not None:
        members = members[: SLICE_PREFIX_CAP]
    return members


def _parse_year_number(locator: str, *, marker: str) -> Optional[tuple[int, int]]:
    """Extract ``(year, number)`` from a locator by SPLITTING on ``marker`` (no regex).

    ``marker`` is the path segment immediately BEFORE ``<year>/<number>`` (``act/statute`` for the
    PDF endpoint, ``sd`` for the XML scheme). The number segment must be a bare integer (so a
    versioned ``39-001`` ``sd`` number does not spuriously pair with a bare-number PDF).
    """
    parts = locator.split("/")
    for i in range(len(parts) - 2):
        if parts[i] == marker and parts[i + 1].isdigit() and parts[i + 2].isdigit():
            return int(parts[i + 1]), int(parts[i + 2])
    return None


def enumerate_slice_from_farchive(farchive_path: str) -> tuple[tuple[int, int], ...]:
    """Re-derive the slice from the farchive BY THE OBJECTIVE CRITERION (locators only).

    Applies the pre-declared criterion — an opendata full-text ORIGINAL-statute ``main.pdf`` AND an
    ``sd`` original ``main.xml`` both present — to the live farchive and returns the sorted
    ``(year, number)`` pairs. The census test asserts this equals :func:`slice_members`, proving the
    frozen manifest is exactly the criterion's output (no hand-curation). Reads only the locator
    index, never the blobs.
    """
    from farchive import Farchive

    fa = Farchive(farchive_path)
    try:
        pdfs = fa.locators(f"{_PDF_PREFIX}/%/%/{SLICE_LANG}@/main.pdf")
        xmls = fa.locators(f"{_XML_PREFIX}/%/%/{SLICE_LANG}/main.xml")
    finally:
        fa.close()

    def _pairs(locs: list[str], marker: str) -> set[tuple[int, int]]:
        out: set[tuple[int, int]] = set()
        for loc in locs:
            pair = _parse_year_number(loc, marker=marker)
            if pair is not None:
                out.add(pair)
        return out

    both = sorted(_pairs(pdfs, "statute") & _pairs(xmls, "sd"))
    if SLICE_PREFIX_CAP is not None:
        both = both[: SLICE_PREFIX_CAP]
    return tuple(both)
