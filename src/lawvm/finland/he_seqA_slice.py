"""Sequence-A HE op-equivalence census — the FROZEN, pre-declared slice MANIFEST (task #37).

This module is the committed, reproducible *manifest* for the Sequence-A universal HE
op-equivalence disposition census. It fixes — by an OBJECTIVE, locator-only criterion decided
BEFORE any assessment was run — exactly which government proposals (HEs) the census ranges over.
The anti-benchmaxxing discipline is the whole point: the slice is defined by *provenance of the
witnesses*, NEVER by "produces a REFERENCE_EXACT". So it cannot be cherry-picked toward a headline
RX count, and the honest ~98% Unresolved tail is reported as-is.

THE PRE-DECLARED SLICE CRITERION (objective, reproducible, content-independent)
------------------------------------------------------------------------------
The slice is EVERY government-proposal number ``n`` in the FROZEN period **calendar year 2023**
for which ``data/fi_government_proposal.farchive`` holds BOTH witnesses::

    akn/fi/doc/government-proposal/2023/<n>/fin@/main.pdf   (the PDF source)
    akn/fi/doc/government-proposal/2023/<n>/fin@/main.xml   (the AKN/XML reference)

sorted deterministically ascending by ``n``. Nothing about the assessment OUTCOME enters the
criterion — only the frozen year and the presence of the two witness locators. The resulting slice
is frozen below as :data:`SLICE_HE_NUMBERS` (a list of integers — locators only; NO real HE text is
committed). :func:`enumerate_slice_from_farchive` re-derives the very same set from the farchive by
applying the criterion, and the census test asserts the two agree — a machine proof that the frozen
manifest is exactly the criterion's output and was not hand-curated.

BORN-DIGITAL is an ASSESSED STRATUM of the slice, NOT a filter (task #38).
    The criterion stays purely locator-based (every paired PDF+XML 2023 HE), and the census runner
    CLASSIFIES each member into a source stratum by its native pdfium text-layer density
    (:func:`classify_source_stratum`) — ``born_digital`` (a real text layer, > :data:`BORN_DIGITAL_MIN_NONSPACE`
    non-space chars), ``sparse_text_layer_ocr_required`` (a thin/scanned layer needing OCR), or
    ``no_text_layer`` (empty/unreadable). A non-born-digital member is NOT excluded and does NOT
    fail the run: it stays in the denominator, tagged with its stratum, and its ops surface as the
    usual typed dispositions (a thin source layer yields mostly ``reference_only`` census-incomplete
    units). The census freezes the aggregate stratum distribution, so a member changing stratum is
    caught as drift while remaining counted. For the frozen 2023 slice all members classify
    ``born_digital`` — but that is now a REPORTED census fact, never a pre-filter that could shrink
    the honest denominator.

Compute is bounded: the whole slice assesses in well under a minute, so no objective prefix cap is
needed (the ``K``-prefix escape hatch below is documented but unused: ``SLICE_PREFIX_CAP is None``).
"""
from __future__ import annotations

from typing import Optional

# --------------------------------------------------------------------------- #
# The frozen criterion parameters.                                            #
# --------------------------------------------------------------------------- #

#: The FROZEN period (a single calendar year), fixed before any assessment ran.
SLICE_YEAR: int = 2023

#: Language segment of the AKN government-proposal locator (Finnish).
SLICE_LANG: str = "fin"

#: The farchive the two witnesses are read from (repo-relative; a symlink into the data corpus).
FARCHIVE_REL: str = "data/fi_government_proposal.farchive"

#: Born-digital is an ASSESSED STRATUM, not a filter: a slice member whose native pdfium text layer
#: carries strictly more than this many non-space characters classifies ``born_digital`` (the same
#: objective threshold #25 used). A member at or below it classifies into a thin/empty stratum and
#: stays in the denominator — it is never silently dropped (task #38).
BORN_DIGITAL_MIN_NONSPACE: int = 400

#: The source-stratum labels a paired PDF+XML HE is classified into by its PDF text-layer density.
#: Every member carries exactly one; NONE is excluded from the census denominator.
STRATUM_BORN_DIGITAL: str = "born_digital"
STRATUM_SPARSE_OCR_REQUIRED: str = "sparse_text_layer_ocr_required"
STRATUM_NO_TEXT_LAYER: str = "no_text_layer"


def classify_source_stratum(nonspace: int) -> str:
    """Classify a member's PDF source stratum from its text-layer non-space char count.

    A POST-HOC classification (task #38), never a pre-filter: ``no_text_layer`` (empty/unreadable
    layer — an OCR/scan candidate), ``sparse_text_layer_ocr_required`` (a thin layer at/below
    :data:`BORN_DIGITAL_MIN_NONSPACE` — scanned or OCR-required), else ``born_digital``. Each
    stratum stays in the denominator; the label only records WHICH residual stratum a member fell
    into, so a scanned/thin member is surfaced explicitly instead of silently excluded.
    """
    if nonspace <= 0:
        return STRATUM_NO_TEXT_LAYER
    if nonspace <= BORN_DIGITAL_MIN_NONSPACE:
        return STRATUM_SPARSE_OCR_REQUIRED
    return STRATUM_BORN_DIGITAL

#: Objective compute cap (documented escape hatch). ``None`` = assess the WHOLE period (the honest
#: default). If ever set to an int ``K``, the slice is the first ``K`` numbers by locator sort — an
#: objective, non-outcome-based truncation. Unused for the 2023 slice (runs in well under a minute).
SLICE_PREFIX_CAP: Optional[int] = None

#: THE FROZEN SLICE. The government-proposal numbers in calendar year 2023 for which the farchive
#: holds BOTH main.pdf and main.xml, sorted ascending. Locators/integers only — no HE text. Frozen
#: from the farchive at task time; the census test re-derives and asserts equality (no cherry-pick).
SLICE_HE_NUMBERS: tuple[int, ...] = tuple(range(1, 110))  # 1..109 inclusive (109 HEs)


def pdf_locator(he_number: int, *, year: int = SLICE_YEAR) -> str:
    """The main.pdf (source witness) locator for one HE of the slice."""
    return f"akn/fi/doc/government-proposal/{year}/{he_number}/{SLICE_LANG}@/main.pdf"


def xml_locator(he_number: int, *, year: int = SLICE_YEAR) -> str:
    """The main.xml (AKN reference witness) locator for one HE of the slice."""
    return f"akn/fi/doc/government-proposal/{year}/{he_number}/{SLICE_LANG}@/main.xml"


def he_id(he_number: int, *, year: int = SLICE_YEAR) -> str:
    """The canonical HE id string, e.g. ``HE 1/2023 vp``."""
    return f"HE {he_number}/{year} vp"


def slice_members() -> tuple[int, ...]:
    """The frozen slice HE numbers, honoring the (unused) objective prefix cap."""
    nums = SLICE_HE_NUMBERS
    if SLICE_PREFIX_CAP is not None:
        nums = tuple(nums[: SLICE_PREFIX_CAP])
    return nums


def enumerate_slice_from_farchive(farchive_path: str) -> tuple[int, ...]:
    """Re-derive the slice from the farchive BY THE OBJECTIVE CRITERION (locators only).

    Applies the pre-declared criterion — year == :data:`SLICE_YEAR`, and BOTH main.pdf and main.xml
    present — to the live farchive and returns the sorted HE numbers. The census test asserts this
    equals :func:`slice_members`, proving the frozen manifest is exactly the criterion's output (no
    hand-curation, no outcome-based selection). Reads only the locator index, never the blobs.
    """
    from farchive import Farchive

    fa = Farchive(farchive_path)
    try:
        pdfs = fa.locators(
            f"akn/fi/doc/government-proposal/{SLICE_YEAR}/%/{SLICE_LANG}@/main.pdf"
        )
        xmls = fa.locators(
            f"akn/fi/doc/government-proposal/{SLICE_YEAR}/%/{SLICE_LANG}@/main.xml"
        )
    finally:
        fa.close()

    def _nums(locs: list[str]) -> set[int]:
        # Parse the HE number by SPLITTING the AKN locator (no regex): the number is the path
        # segment immediately after `government-proposal/<SLICE_YEAR>`.
        out: set[int] = set()
        for loc in locs:
            parts = loc.split("/")
            for i in range(len(parts) - 2):
                if (
                    parts[i] == "government-proposal"
                    and parts[i + 1] == str(SLICE_YEAR)
                    and parts[i + 2].isdigit()
                ):
                    out.add(int(parts[i + 2]))
                    break
        return out

    both = sorted(_nums(pdfs) & _nums(xmls))
    if SLICE_PREFIX_CAP is not None:
        both = both[: SLICE_PREFIX_CAP]
    return tuple(both)
