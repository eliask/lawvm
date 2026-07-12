'Deterministic PDF *semantic-split* screen — is a page\'s text layer TRUSTWORTHY?\n\nA born-digital PDF\'s embedded text layer is the ground truth of its own reading. But a\nPDF can be a **scan+hidden-OCR sandwich**: its visible content is a page RASTER (an image\nXObject) and its "text layer" is a bank of *render-mode-invisible* text objects painted by\nan OCR pass. Extracting that text layer looks exactly like reading a born-digital doc — the\nbytes come back as plausible prose — but they are an UNVERIFIED OCR transcription of the\nraster, not the document\'s own glyphs. (Confirmed live case: FI HE 91/1998, whose page 0 is\n1 image XObject + 370 text objects ALL drawn render-mode 3 (invisible); the OCR byte\n``Karvaus`` is a misread of the raster ``Korvaus``.)\n\nThis module TYPES that split so a downstream reader never *silently trusts* the sandwich\ntext layer.\n\nDetectors, in priority order:\n\n1. **Sandwich** (implemented, the confirmed live case): a page whose visible content is an\n   image XObject AND whose text objects are drawn render-mode INVISIBLE (non-painting). The\n   text layer is an OCR pass → tag its language prior (an :func:`lm_prior`), NEVER\n   :data:`NO_PRIOR`, and route it to the vision/escalation lane rather than trusting it.\n2. ``/ActualText`` vs ``/ToUnicode`` vs painted-glyph disagreement (a typed TODO hook —\n   :data:`SemanticSplitKind.ACTUALTEXT_TOUNICODE_DISAGREE`).\n3. Multi-parser differential (pdfium vs pdfminer extracted text) (a typed TODO hook —\n   :data:`SemanticSplitKind.PARSER_DIFFERENTIAL`).\n\nThe screen returns a typed :class:`SemanticSplitFinding` (or ``None`` when the doc\'s text\nlayer is trustworthy); the caller decides what to do with a finding.\n'

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import List, Optional

from lawvm.ingest.text_layer_repair import LM_PRIOR_UNKNOWN
from lawvm.ingest.visual import PDFIUM_LOCK

# --------------------------------------------------------------------------- #
# pdfium page-object constants (mirrors the values pypdfium2 re-exports).       #
# --------------------------------------------------------------------------- #
#: ``FPDF_PAGEOBJ_TEXT`` — a text page object.
_TEXT_OBJ_TYPE = 1
#: ``FPDF_PAGEOBJ_IMAGE`` — an image XObject (a raster painted onto the page).
_IMAGE_OBJ_TYPE = 3
#: Text render modes that paint NO visible glyphs: 3 = ``INVISIBLE``, 7 = ``CLIP`` (add to
#: clip path only). A text object in any OTHER mode (0/1/2 fill/stroke, 4/5/6 fill|stroke +
#: clip) DOES paint visible ink. A hidden-OCR sandwich draws its whole text layer in mode 3.
_NONPAINTING_RENDER_MODES = frozenset({3, 7})

# --------------------------------------------------------------------------- #
# Sandwich decision thresholds (deterministic; documented, not magic).         #
# --------------------------------------------------------------------------- #
#: A sandwich PAGE needs at least this many hidden text objects — a real hidden OCR text
#: layer, not one stray invisible glyph (e.g. an accessibility tag) over a figure.
_MIN_HIDDEN_TEXT_OBJECTS = 5
#: ...and the hidden fraction of the page's text objects must be at least this — the visible
#: reading content is the RASTER, not the (near-absent) painted text. A born-digital prose
#: page has a hidden fraction of ~0.0 (all text painted), so this is miles from tripping it;
#: the tolerance below 1.0 absorbs a stray visible stamp (a page-number header) on a scan.
_HIDDEN_TEXT_DOMINANCE = 0.9
#: A DOCUMENT is typed a sandwich when at least this fraction of its screened pages are
#: sandwich pages — so one scanned insert page in an otherwise born-digital doc does NOT
#: escalate the whole document (its per-page finding is still available for finer routing).
_DOC_SANDWICH_PAGE_FRACTION = 0.5
#: Cap on pages screened for the doc-level decision. A scan-sandwich is uniform, so a bounded
#: sample is decisive; this bounds the cost on giant (1000+ page) born-digital documents.
_MAX_SCREEN_PAGES = 60


class SemanticSplitKind(StrEnum):
    """The CLOSED vocabulary of PDF semantic-split findings (why a text layer is untrusted).

    Serialization-stable lowercase slugs. Extend as detectors 2/3 land; a new member is a
    new *kind of* split, never a bare string.
    """

    #: The visible content is an image XObject and the text layer is drawn render-mode
    #: invisible — a scan+hidden-OCR sandwich. The text layer is an OCR pass, not the
    #: document's own glyphs.
    SANDWICH_INVISIBLE_TEXT = "sandwich_invisible_text"
    #: TODO hook: ``/ActualText`` vs ``/ToUnicode`` vs painted-glyph disagreement for the
    #: same glyph run (a semantic split WITHOUT a raster). Not yet implemented.
    ACTUALTEXT_TOUNICODE_DISAGREE = "actualtext_tounicode_disagree"
    #: TODO hook: two independent parsers (pdfium vs pdfminer) extract materially different
    #: text / glyph positions. Type-deferred. Not yet implemented.
    PARSER_DIFFERENTIAL = "parser_differential"


@dataclass(frozen=True, slots=True)
class SemanticSplitFinding:
    """A typed PDF semantic-split: the text layer is NOT the document's trustworthy glyphs.

    ``kind`` is the closed :class:`SemanticSplitKind`. ``page`` is the 0-based page index the
    finding concerns, or ``-1`` for a document-level aggregate. ``evidence`` is a
    human-readable descriptor of the signature (never parsed). The counts describe the
    triggering signature (per-page counts for a page finding; sums over the sandwich pages
    for a doc aggregate). ``text_layer_prior`` is the semantic-prior tag the extracted text
    layer must carry when it is later used as a witness: a sandwich text layer is an OCR pass,
    so it is NEVER :data:`~lawvm.ingest.text_layer_repair.NO_PRIOR` — the substrate cannot
    know the language, so it defaults to
    :data:`~lawvm.ingest.text_layer_repair.LM_PRIOR_UNKNOWN` and a jurisdiction caller
    refines it to the doc's :func:`~lawvm.ingest.text_layer_repair.lm_prior`.
    """

    kind: SemanticSplitKind
    page: int
    evidence: str
    image_count: int = 0
    hidden_text_count: int = 0
    visible_text_count: int = 0
    sandwich_page_count: int = 0
    screened_page_count: int = 0
    text_layer_prior: str = LM_PRIOR_UNKNOWN

    def to_json(self) -> dict[str, object]:
        return {
            "kind": str(self.kind),
            "page": self.page,
            "evidence": self.evidence,
            "image_count": self.image_count,
            "hidden_text_count": self.hidden_text_count,
            "visible_text_count": self.visible_text_count,
            "sandwich_page_count": self.sandwich_page_count,
            "screened_page_count": self.screened_page_count,
            "text_layer_prior": self.text_layer_prior,
        }


def _PdfiumError() -> type[BaseException]:
    """The pypdfium2 C-layer error type, or a never-raised sentinel if the lib is absent."""
    try:
        import pypdfium2

        return pypdfium2.PdfiumError
    except ImportError:
        return _NeverRaised


class _NeverRaised(BaseException):
    """Sentinel exception that is never raised (stands in for an absent optional dep)."""


def _text_render_mode(obj: object) -> Optional[int]:
    """The text render mode of a text page object, or ``None`` if it cannot be read.

    Reads ``FPDFTextObj_GetTextRenderMode`` from ``pypdfium2.raw`` over the object's raw
    handle. Degrades to ``None`` (treated as "unknown / assume painting") rather than crash
    when the optional dep or the raw symbol is unavailable, so a screen never fabricates a
    false sandwich from a missing API.
    """
    try:
        import pypdfium2.raw as pdfium_raw
    except ImportError:
        return None
    try:
        return int(pdfium_raw.FPDFTextObj_GetTextRenderMode(obj.raw))  # ty: ignore[unresolved-attribute]
    except (AttributeError, TypeError, ValueError, _PdfiumError()):
        return None


def screen_page(page: object, page_index: int) -> Optional[SemanticSplitFinding]:
    """Screen a single pdfium page for the sandwich signature (``None`` if trustworthy).

    A page is a sandwich when: at least one image XObject is present (the visible content is
    a raster), the page carries at least :data:`_MIN_HIDDEN_TEXT_OBJECTS` non-painting text
    objects (a real hidden OCR text layer), and the hidden fraction of its text objects is at
    least :data:`_HIDDEN_TEXT_DOMINANCE` (the painted text is near-absent — the reading
    content is the raster, not the text). ``page_index`` is recorded on the finding.
    """
    try:
        objects = list(page.get_objects())  # ty: ignore[unresolved-attribute]
    except (AttributeError, _PdfiumError()):
        return None
    image_count = 0
    hidden_text = 0
    visible_text = 0
    for obj in objects:
        obj_type = getattr(obj, "type", None)
        if obj_type == _IMAGE_OBJ_TYPE:
            image_count += 1
        elif obj_type == _TEXT_OBJ_TYPE:
            mode = _text_render_mode(obj)
            # A text object whose render mode we cannot read is conservatively counted as
            # VISIBLE (painting) — an unknown mode must never manufacture a sandwich.
            if mode is not None and mode in _NONPAINTING_RENDER_MODES:
                hidden_text += 1
            else:
                visible_text += 1
    total_text = hidden_text + visible_text
    if image_count < 1 or hidden_text < _MIN_HIDDEN_TEXT_OBJECTS or total_text == 0:
        return None
    if (hidden_text / total_text) < _HIDDEN_TEXT_DOMINANCE:
        return None
    return SemanticSplitFinding(
        kind=SemanticSplitKind.SANDWICH_INVISIBLE_TEXT,
        page=page_index,
        evidence=(
            f"page {page_index}: {image_count} image XObject(s) + {hidden_text} "
            f"render-invisible text object(s) ({visible_text} visible) — the visible "
            "content is a raster and the text layer is a hidden OCR pass"
        ),
        image_count=image_count,
        hidden_text_count=hidden_text,
        visible_text_count=visible_text,
    )


def detect_semantic_split(
    pdf_bytes: bytes, *, max_pages: int = _MAX_SCREEN_PAGES
) -> Optional[SemanticSplitFinding]:
    """Screen a whole PDF for a semantic split; return a doc-level finding or ``None``.

    Opens the PDF under the shared :data:`~lawvm.ingest.visual.PDFIUM_LOCK`, screens up to
    ``max_pages`` pages for the sandwich signature (:func:`screen_page`), and returns a
    DOCUMENT-level :class:`SemanticSplitFinding` (``page == -1``) when at least
    :data:`_DOC_SANDWICH_PAGE_FRACTION` of the screened pages are sandwich pages — so a
    uniformly-scanned sandwich (every page) is typed while one scanned insert in an otherwise
    born-digital doc is not. Returns ``None`` when the text layer is trustworthy, when the PDF
    is unreadable, or when the pdfium backend is unavailable (a missing backend is NOT a
    false "no split"; the caller's own read lane surfaces the absent backend).
    """
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return None
    page_findings: List[SemanticSplitFinding] = []
    screened = 0
    with PDFIUM_LOCK:
        try:
            pdf = pdfium.PdfDocument(pdf_bytes)
        except (_PdfiumError(), ValueError, TypeError):
            return None
        try:
            n = min(len(pdf), max_pages)
            for i in range(n):
                try:
                    page = pdf[i]
                except (_PdfiumError(), IndexError):
                    continue
                try:
                    finding = screen_page(page, i)
                finally:
                    page.close()
                screened += 1
                if finding is not None:
                    page_findings.append(finding)
        finally:
            pdf.close()
    if screened == 0 or not page_findings:
        return None
    if (len(page_findings) / screened) < _DOC_SANDWICH_PAGE_FRACTION:
        return None
    return SemanticSplitFinding(
        kind=SemanticSplitKind.SANDWICH_INVISIBLE_TEXT,
        page=-1,
        evidence=(
            f"{len(page_findings)}/{screened} screened pages are scan+hidden-OCR sandwiches "
            "(image XObject + render-invisible text layer) — the extracted text layer is an "
            "OCR pass, not the document's own glyphs; do not trust it silently"
        ),
        image_count=sum(f.image_count for f in page_findings),
        hidden_text_count=sum(f.hidden_text_count for f in page_findings),
        visible_text_count=sum(f.visible_text_count for f in page_findings),
        sandwich_page_count=len(page_findings),
        screened_page_count=screened,
    )
