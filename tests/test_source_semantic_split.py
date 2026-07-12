"""Deterministic PDF semantic-split screen (``ingest.source_semantic_split``).

A scan+hidden-OCR SANDWICH — visible content is a page raster (image XObject) and the
"text layer" is a bank of render-mode-INVISIBLE OCR text objects — must be TYPED, never
silently read as if the extracted text were the document's own glyphs. These tests exercise
the detector on hand-built minimal PDFs (a hermetic sandwich signature, a clean visible-text
page, a logo-plus-visible-text page, an image-only page with no OCR layer) and on the real
confirmed live fixture (HE 91/1998), and assert the FI HE reading lane re-types a sandwich as
``source_semantic_split`` (escalation-pending) while leaving a born-digital HE untouched.
"""

from __future__ import annotations

import os

import pytest

from lawvm.ingest.source_semantic_split import (
    SemanticSplitKind,
    detect_semantic_split,
)
from lawvm.ingest.text_layer_repair import NO_PRIOR

pytest.importorskip("pypdfium2")

_FA = "data/fi_government_proposal.farchive"


# --------------------------------------------------------------------------- #
# Minimal-PDF builder (hermetic — no authoring library, no model).             #
# --------------------------------------------------------------------------- #
def _build_pdf(*, n_text: int, render_mode: int, with_image: bool) -> bytes:
    """A one-page PDF with ``n_text`` text objects at ``render_mode`` (+ an optional image).

    ``render_mode`` 3 = INVISIBLE (the sandwich OCR layer); 0 = FILL (visible). Each text
    line is its OWN ``BT``/``ET`` block so pdfium reports it as a distinct text object.
    """
    xobj_res = "/XObject << /Im0 6 0 R >>" if with_image else ""
    parts = []
    if with_image:
        parts.append("q 100 0 0 100 0 0 cm /Im0 Do Q")
    y = 700
    for i in range(n_text):
        parts.append(f"BT /F1 10 Tf {render_mode} Tr 10 {y} Td (line {i}) Tj ET")
        y -= 20
    content = "\n".join(parts).encode("latin-1")

    objs: dict[int, bytes] = {}
    objs[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objs[2] = b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"
    res = f"<< /Font << /F1 5 0 R >> {xobj_res} >>".encode("latin-1")
    objs[3] = (
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources "
        + res
        + b" /Contents 4 0 R >>"
    )
    objs[4] = (
        b"<< /Length "
        + str(len(content)).encode()
        + b" >>\nstream\n"
        + content
        + b"\nendstream"
    )
    objs[5] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    if with_image:
        objs[6] = (
            b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace "
            b"/DeviceGray /BitsPerComponent 8 /Length 1 >>\nstream\n\x80\nendstream"
        )

    out = b"%PDF-1.7\n"
    offsets: dict[int, int] = {}
    for i in sorted(objs):
        offsets[i] = len(out)
        out += str(i).encode() + b" 0 obj\n" + objs[i] + b"\nendobj\n"
    xref_pos = len(out)
    size = max(objs) + 1
    out += b"xref\n0 " + str(size).encode() + b"\n0000000000 65535 f \n"
    for i in range(1, size):
        out += ("%010d 00000 n \n" % offsets[i]).encode()
    out += (
        b"trailer\n<< /Size "
        + str(size).encode()
        + b" /Root 1 0 R >>\nstartxref\n"
        + str(xref_pos).encode()
        + b"\n%%EOF"
    )
    return out


# --------------------------------------------------------------------------- #
# Detector — hermetic synthetic signatures.                                    #
# --------------------------------------------------------------------------- #
def test_sandwich_signature_is_typed() -> None:
    """Image XObject + a dominant render-invisible text layer → a SANDWICH finding."""
    pdf = _build_pdf(n_text=8, render_mode=3, with_image=True)
    finding = detect_semantic_split(pdf)
    assert finding is not None
    assert finding.kind is SemanticSplitKind.SANDWICH_INVISIBLE_TEXT
    assert finding.image_count >= 1
    assert finding.hidden_text_count >= 5
    assert finding.visible_text_count == 0
    assert finding.sandwich_page_count == 1
    assert finding.screened_page_count == 1


def test_clean_visible_text_page_is_not_flagged() -> None:
    """A born-digital-style page (visible text, no image) is NOT a semantic split."""
    pdf = _build_pdf(n_text=8, render_mode=0, with_image=False)
    assert detect_semantic_split(pdf) is None


def test_logo_over_visible_text_is_not_flagged() -> None:
    """An image PLUS visible text (a logo/figure on a born-digital page) is NOT a sandwich.

    The discriminator is that the visible reading content is the RASTER: the text must be
    (dominantly) invisible. A page whose text is painted fails the dominance gate.
    """
    pdf = _build_pdf(n_text=8, render_mode=0, with_image=True)
    assert detect_semantic_split(pdf) is None


def test_image_only_page_without_ocr_layer_is_not_a_sandwich() -> None:
    """A plain image page with NO hidden text layer is not a *sandwich* (nothing to trust).

    The danger the screen guards is a DECEPTIVE hidden OCR text layer; a bare scan with no
    text objects has no text layer to silently trust, so it is not typed here.
    """
    pdf = _build_pdf(n_text=0, render_mode=3, with_image=True)
    assert detect_semantic_split(pdf) is None


def test_default_prior_is_not_no_prior() -> None:
    """A sandwich text layer is an OCR pass — its prior tag is never ``no_prior``."""
    finding = detect_semantic_split(_build_pdf(n_text=8, render_mode=3, with_image=True))
    assert finding is not None
    assert finding.text_layer_prior != NO_PRIOR


def test_finding_serializes() -> None:
    """The finding round-trips to a JSON-safe dict with its closed kind slug."""
    finding = detect_semantic_split(_build_pdf(n_text=8, render_mode=3, with_image=True))
    assert finding is not None
    js = finding.to_json()
    assert js["kind"] == "sandwich_invisible_text"
    assert js["page"] == -1  # a document-level aggregate


# --------------------------------------------------------------------------- #
# Real fixture — the confirmed live sandwich (HE 91/1998).                      #
# --------------------------------------------------------------------------- #
@pytest.mark.skipif(
    not os.path.exists(_FA), reason="fi_government_proposal.farchive not present"
)
def test_he_91_1998_is_a_real_sandwich() -> None:
    """HE 91/1998 = 1 image XObject + render-invisible OCR text per page (the live case)."""
    from farchive import Farchive

    fa = Farchive(_FA)
    try:
        data = fa.get("akn/fi/doc/government-proposal/1998/91/fin@/main.pdf")
    finally:
        fa.close()
    assert data, "HE 91/1998 main.pdf must be in the farchive"
    finding = detect_semantic_split(data)
    assert finding is not None
    assert finding.kind is SemanticSplitKind.SANDWICH_INVISIBLE_TEXT
    assert finding.sandwich_page_count >= 1
    # every sandwich page contributes an image + a hidden OCR text layer
    assert finding.image_count >= finding.sandwich_page_count
    assert finding.hidden_text_count > 0


# --------------------------------------------------------------------------- #
# Wiring — the FI HE reading lane re-types a sandwich, spares born-digital.     #
# --------------------------------------------------------------------------- #
@pytest.mark.skipif(
    not os.path.exists(_FA), reason="fi_government_proposal.farchive not present"
)
def test_he_reading_lane_types_source_semantic_split() -> None:
    """A sandwich HE is typed ``source_semantic_split`` (escalation-pending, not trusted)."""
    from lawvm.tools.fi_he_ir_compare import (
        _ESCALATION_PENDING_STATUSES,
        _ESCALATION_STATUS_TO_KIND,
        compare_he_from_farchive,
    )

    result = compare_he_from_farchive(_FA, 1998, 91)
    assert result.compare_status == "source_semantic_split"
    assert result.compare_status in _ESCALATION_PENDING_STATUSES
    # honest escalation status carries a resolution edge (1:1 with the pending tuple)
    assert result.compare_status in _ESCALATION_STATUS_TO_KIND
    # the OCR text layer's prior is recorded as a language prior (an lm_prior), NOT no_prior
    assert "prior=lm_prior:fin" in result.detail


@pytest.mark.skipif(
    not os.path.exists(_FA), reason="fi_government_proposal.farchive not present"
)
def test_born_digital_he_is_not_flagged() -> None:
    """A recent born-digital HE (visible embedded-font text) is NOT re-typed a split."""
    from lawvm.tools.fi_he_ir_compare import compare_he_from_farchive

    result = compare_he_from_farchive(_FA, 2018, 61)
    assert result.compare_status != "source_semantic_split"
