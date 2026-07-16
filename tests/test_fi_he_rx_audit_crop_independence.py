"""Adversarial source/reference-INDEPENDENCE of the RX blind-audit Stage-A crop (task #57).

THE DEFECT this guards against
    The blind Stage-A audit crop must be derived from the SOURCE occurrence's own region — the op
    lowered from the PDF source reading BEFORE any candidate/reference comparison. The earlier
    generator selected the crop with ``unit.candidate_payload`` (a resolver OUTPUT of the
    candidate/reference comparison), so material derived from the candidate/reference leaked into
    the crop that the blind audit must be INDEPENDENT of. The fix binds the crop to
    ``unit.source_occ`` (:func:`fi_he_rx_audit_packet._select_source_crop_location`).

THE INVARIANT (three attacks)
    Holding the frozen SOURCE occurrence fixed, the located crop region (page index, band fractions,
    granularity) is UNCHANGED under any mutation of the candidate op tuple / reference. Each test
    poses a candidate that points at a DIFFERENT locus than the source occurrence, and asserts the
    crop stays on the SOURCE occurrence's region — so each test FAILS against the old
    candidate-payload logic and PASSES against the source-bound fix.

Hermetic: the page-text lookup is monkeypatched (no farchive), and the pdfium band geometry is
unavailable on a dummy PDF (honest ``full_page_with_hint`` fallback), so page-index selection is the
discriminator. No poppler / no rendering.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

import lawvm.tools.fi_he_ir_compare as ir_compare
from lawvm.core.assessment_bundle import Occurrence, UnitRecord
from lawvm.core.source_document.disposition import ReferenceExact
from lawvm.finland import he_seqA_slice as slice_mod
from lawvm.tools import fi_he_rx_audit_packet as pkt

# Distinctive (>=10-char alphabetic) anchor tokens so the page locator resolves deterministically.
_SOURCE_TOKEN = "Sourcexactprovisionbody"
_CANDIDATE_TOKEN = "Candidatepoisonbody"
_SOURCE_PAYLOAD = f"{_SOURCE_TOKEN} enacted in the source reading."
_CANDIDATE_PAYLOAD = f"{_CANDIDATE_TOKEN} asserted by the comparison."

_DUMMY_PDF = b"%PDF-1.4 dummy-not-really-parsed"


def _unit(*, source_payload: str | None, candidate_payload: str | None) -> UnitRecord:
    """A matched ReferenceExact unit whose SOURCE reading and CANDIDATE output are set separately."""
    source_occ = (
        None
        if source_payload is None
        else Occurrence(
            side="source",
            local_id="src-local-1",
            match_key="lakiX/2020/12",
            action="replace",
            payload=source_payload,
            raw_ref="lakiX/2020/12",
        )
    )
    return UnitRecord(
        unit_id="unit:lakiX/2020/mod/12",
        classification="matched",
        disposition=ReferenceExact(reference_id="ref:xml", equivalence_id="eq:v1"),
        source_occ=source_occ,
        candidate_payload=candidate_payload,
        reference_payload=candidate_payload,
    )


def _patch_pages(monkeypatch, page_texts: list[str]) -> None:
    monkeypatch.setattr(ir_compare, "_page_texts", lambda _pdf_bytes: page_texts)


def test_poisoned_candidate_leaves_the_crop_unchanged(monkeypatch) -> None:
    """Mutating the candidate op payload does NOT move the Stage-A crop off the source region."""
    # SOURCE body on page 1; a candidate that points at page 3 (and a second poison at page 0).
    pages = [
        "front matter, no provision here",
        f"page one -- {_SOURCE_PAYLOAD}",
        "unrelated recitals",
        f"page three -- {_CANDIDATE_TOKEN} elsewhere",
    ]
    _patch_pages(monkeypatch, pages)

    unit_a = _unit(source_payload=_SOURCE_PAYLOAD, candidate_payload=_CANDIDATE_PAYLOAD)
    loc_a = pkt._select_source_crop_location(unit_a, _DUMMY_PDF, dpi=150)

    # A DIFFERENT poisoned candidate (matching a wholly different page) must not change the crop.
    pages_poison = [
        f"page zero now carries {_CANDIDATE_TOKEN}",
        f"page one -- {_SOURCE_PAYLOAD}",
        "unrelated recitals",
        "page three, candidate token removed",
    ]
    _patch_pages(monkeypatch, pages_poison)
    unit_b = _unit(
        source_payload=_SOURCE_PAYLOAD,
        candidate_payload=f"{_CANDIDATE_TOKEN} now points at page zero.",
    )
    loc_b = pkt._select_source_crop_location(unit_b, _DUMMY_PDF, dpi=150)

    # The source occurrence is identical across A and B, so the located region is byte-identical
    # (and sits on the SOURCE page 1 — NOT the candidate's page 3 or page 0).
    assert loc_a.page_index == 1
    assert loc_b.page_index == 1
    assert loc_a == loc_b


def test_wrong_locus_candidate_does_not_move_the_crop(monkeypatch) -> None:
    """A candidate whose payload matches a DIFFERENT page keeps the crop on the true source locus."""
    pages = [
        "cover page",
        "table of contents",
        f"the real provision -- {_SOURCE_PAYLOAD}",  # source occurrence lives on page 2
        f"a DECOY page carrying only {_CANDIDATE_TOKEN}",  # candidate would mis-anchor here
    ]
    _patch_pages(monkeypatch, pages)

    unit = _unit(source_payload=_SOURCE_PAYLOAD, candidate_payload=_CANDIDATE_PAYLOAD)
    loc = pkt._select_source_crop_location(unit, _DUMMY_PDF, dpi=150)

    # Bound to the source occurrence -> page 2, NOT the candidate's decoy page 3.
    assert loc.page_index == 2


def test_duplicate_text_crop_is_the_frozen_source_occurrence(monkeypatch) -> None:
    """With the same candidate text on two pages, the crop follows the frozen source occurrence."""
    # The candidate token appears on BOTH page 0 and page 3 (a duplicate string-match trap); the
    # source occurrence's distinctive body is unique to page 2.
    pages = [
        f"page zero -- {_CANDIDATE_TOKEN} appears here",
        "an intervening page",
        f"page two -- {_SOURCE_PAYLOAD}",
        f"page three -- {_CANDIDATE_TOKEN} appears here too (duplicate)",
    ]
    _patch_pages(monkeypatch, pages)

    unit = _unit(source_payload=_SOURCE_PAYLOAD, candidate_payload=_CANDIDATE_PAYLOAD)
    loc = pkt._select_source_crop_location(unit, _DUMMY_PDF, dpi=150)

    # The crop is the source occurrence's region (page 2), never an arbitrary duplicate candidate
    # string-match (which would land on page 0, the first best-hit page).
    assert loc.page_index == 2


def test_missing_source_occurrence_refuses_rather_than_fabricating(monkeypatch) -> None:
    """No independent source body -> REFUSE (never fall back to comparison-derived material)."""
    _patch_pages(monkeypatch, ["only page", f"{_CANDIDATE_TOKEN} present"])
    # A unit whose source occurrence carries no body, but a well-formed candidate payload.
    unit_no_body = _unit(source_payload=None, candidate_payload=_CANDIDATE_PAYLOAD)
    try:
        pkt._select_source_crop_location(unit_no_body, _DUMMY_PDF, dpi=150)
    except pkt.RxAuditPacketError:
        pass
    else:  # pragma: no cover - failure path
        raise AssertionError("expected RxAuditPacketError when the source body is absent")

    # An empty-string source body is equally not an independent locus.
    unit_empty = _unit(source_payload="", candidate_payload=_CANDIDATE_PAYLOAD)
    try:
        pkt._select_source_crop_location(unit_empty, _DUMMY_PDF, dpi=150)
    except pkt.RxAuditPacketError:
        pass
    else:  # pragma: no cover - failure path
        raise AssertionError("expected RxAuditPacketError when the source body is empty")


# --------------------------------------------------------------------------------------------------
# FULL-CENSUS invariance: the three attack dimensions above are hermetic/synthetic. This asserts the
# SAME candidate-independence property over ALL 44 real frozen RX cells with the real PDFs + real
# pdfium band geometry — perturbing the candidate op (poison / wrong-locus / duplicate-page text)
# does NOT move the Stage-A crop off the frozen source occurrence's region for ANY of the 44.
# --------------------------------------------------------------------------------------------------

_FARCHIVE = Path(slice_mod.FARCHIVE_REL)
_CENSUS_SKIP = not _FARCHIVE.exists()
_EXPECTED_RX_CELL_COUNT = 44
_CENSUS_DPI = 150


def _real_rx_cells() -> list[tuple[str, UnitRecord, bytes]]:
    """Every frozen RX cell as ``(claim_id, real UnitRecord, source pdf_bytes)`` — mirrors the
    generator's own per-HE assembly (assess -> group -> run_from_farchive -> match units)."""
    from farchive import Farchive

    from lawvm.tools.fi_he_assessment_bundle import run_from_farchive
    from lawvm.tools.fi_he_op_census import assess_slice

    census = assess_slice(str(_FARCHIVE), verify_rx=True)
    frozen = list(census.rx_cells)
    by_he: dict[int, list] = {}
    for cell in frozen:
        n = int(cell.he_id.split()[1].split("/")[0])
        by_he.setdefault(n, []).append(cell)

    out: list[tuple[str, UnitRecord, bytes]] = []
    for n in sorted(by_he):
        pdf_loc = slice_mod.pdf_locator(n)
        xml_loc = slice_mod.xml_locator(n)
        he_id = slice_mod.he_id(n)
        fa = Farchive(str(_FARCHIVE))
        try:
            pdf_bytes = fa.get(pdf_loc)
        finally:
            fa.close()
        assert pdf_bytes, f"{he_id}: source PDF {pdf_loc!r} absent/empty"
        report, _identity = run_from_farchive(
            farchive_path=str(_FARCHIVE),
            pdf_locator=pdf_loc,
            xml_locator=xml_loc,
            he_year=slice_mod.SLICE_YEAR,
            he_number=n,
            he_id=he_id,
        )
        units_by_id = {u.unit_id: u for u in report.account.units}
        for cell in by_he[n]:
            unit = units_by_id[f"unit:{cell.unit_locus}"]
            out.append((f"{he_id}|unit:{cell.unit_locus}", unit, pdf_bytes))
    return out


@pytest.mark.slow
@pytest.mark.skipif(_CENSUS_SKIP, reason=f"{slice_mod.FARCHIVE_REL} not available")
def test_candidate_independence_holds_across_all_44_real_cells() -> None:
    """For ALL 44 frozen RX cells: the Stage-A crop is a function of the frozen SOURCE occurrence
    ONLY — mutating ``candidate_payload`` / ``reference_payload`` (poison, wrong-locus decoy built
    from a DIFFERENT real page, or duplicate cross-page text) leaves the located crop byte-identical.
    Also self-consistency: re-locating the unchanged unit is deterministic, and the census is exactly
    44 with no drops.
    """
    cells = _real_rx_cells()
    assert len(cells) == _EXPECTED_RX_CELL_COUNT, (
        f"census drift: {len(cells)} real RX cells != {_EXPECTED_RX_CELL_COUNT}"
    )
    assert len({cid for cid, _u, _p in cells}) == _EXPECTED_RX_CELL_COUNT  # no duplicate claim ids

    moved: list[str] = []
    nondeterministic: list[str] = []
    for claim_id, unit, pdf_bytes in cells:
        base = pkt._select_source_crop_location(unit, pdf_bytes, dpi=_CENSUS_DPI)

        # Self-consistency: relocating the SAME frozen unit is deterministic (byte-stable loc).
        again = pkt._select_source_crop_location(unit, pdf_bytes, dpi=_CENSUS_DPI)
        if again != base:
            nondeterministic.append(claim_id)

        # A wrong-locus decoy drawn from a DIFFERENT real page of this same PDF: a candidate that
        # genuinely string-matches elsewhere. If the crop consulted the candidate it would move.
        page_texts = ir_compare._page_texts(pdf_bytes)
        decoy = ""
        for i, txt in enumerate(page_texts):
            if i != base.page_index and len(txt.strip()) >= 40:
                decoy = txt.strip()[:200]
                break

        poisons = [
            "POISONzz candidate op body pointing at a fabricated elsewhere locus",  # arbitrary poison
            decoy or "POISONzz duplicate fallback body",                            # wrong-locus decoy
            (decoy or "POISONzz") * 2,                                              # duplicate-ish text
            None,                                                                   # null candidate
        ]
        for poison in poisons:
            mutated = dataclasses.replace(
                unit, candidate_payload=poison, reference_payload=poison
            )
            loc = pkt._select_source_crop_location(mutated, pdf_bytes, dpi=_CENSUS_DPI)
            if loc != base:
                moved.append(f"{claim_id}: candidate poison moved crop {base} -> {loc}")

    assert nondeterministic == [], f"non-deterministic crop for: {nondeterministic}"
    assert moved == [], moved
