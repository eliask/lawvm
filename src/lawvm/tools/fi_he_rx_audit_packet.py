'``fi-he-rx-audit-packet`` — the RX blind-audit PACKET GENERATOR (task #22b, lawvm side).\n\nIt is the MACHINERY only — it consumes per-cell packet MATERIAL that lawvm\nmust produce. This tool is that producer. It renders the source pixels for the 44 reliance-grade\nREFERENCE_EXACT HE op-cells (:mod:`lawvm.tools.fi_he_op_census`) and assembles, per cell, the blind\nStageA packet + the StageB envelope material + the sealed unit map — so the blind audit becomes\nEXECUTABLE the moment an adjudicator is arranged. It generates MATERIAL only; no human executes it.\n\nTHE AUDITED PROPOSITION (the packet is framed around this)\n    "From the visibly RENDERED source locus ALONE, an independent Finnish legal editor derives this\n    SAME material operation tuple." Pixel-only, claim-hidden. So each blind StageA packet lets a human\n    READ THE PDF REGION and derive the operation WITHOUT seeing the XML reference, the RX status, the\n    census, the candidate op, or the cell\'s real identity.\n\nTHE FIREWALL (structural, not procedural)\n    LawVM does not import the downstream compiler. The packet material matches the compiler\'s schema BY SHAPE\n    (canonical JSON + PNG pixels); the downstream compiler constructs its own typed records from it. Blindness is\n    STRUCTURAL: the StageA packet exposes neither the candidate op nor the reference, and the real\n    claim id (which names the HE) lives ONLY in the sealed unit map. The candidate op tuple (StageB)\n    and the unit map are PRIVATE artifacts, revealed only after the StageA commitment.\n\nINDEPENDENT RENDERER (Sol: cut shared-library exposure)\n    The pixels are rasterized with **poppler** (``pdftocairo``), a renderer INDEPENDENT of the pdfium\n    text layer the lawvm reading path uses. pdfium is used ONLY to DERIVE the region locator (which\n    page + the provision\'s vertical band from the text-layer geometry) — a derivation, never the\n    rendered witness. The rendered witness is poppler pixels.\n\nOUTPUT (a gitignored artifact dir — NO real HE text ever committed)\n    The draft-HE / farchive PDFs are read IN-PLACE; the rendered pages + the candidate op tuples (which\n    carry real HE payload text) land in a gitignored output dir, never in the repo. A manifest JSON\n    records what was generated (locators + digests + counts, NO payload text).\n\n    ``<out>/``\n      ``manifest.json``                 locators + digests + counts (NO payload text)\n      ``stage_a/<audit_id>/``           the BLIND packet shown to the editor\n          ``packet.json``               audit_id, packet_root, region ids, blind access manifest,\n                                        renderer ids, render provenance, the 15-field StageA template\n          ``page-*.png`` / ``region-*.png``  the poppler pixels\n      ``private/stage_b/<audit_id>.json``  the neutral candidate operation tuple (revealed post-commit)\n      ``private/unit_map.json``         the SEALED opaque audit_id -> real claim id map + salts +\n                                        the post-seal presentation order (the ONLY place the mapping exists)\n\nDomain-neutral op tuple (matches the compiler\'s ``MATERIAL_FIELDS``): operation_present / action /\ngoverning_instrument / target_address_and_granularity / payload_or_null / qualifiers_and_scope.\n'
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from lawvm.core.assessment_bundle import Occurrence, ReferenceExact
from lawvm.finland import he_seqA_slice as slice_mod
from lawvm.tools.fi_he_assessment_bundle import run_from_farchive
from lawvm.tools.fi_he_ir_compare import split_locus_key

# The six domain-neutral MATERIAL FIELDS the compiler's Stage-B comparison ranges over (matched by

MATERIAL_FIELDS: tuple[str, ...] = (
    "operation_present",
    "action",
    "governing_instrument",
    "target_address_and_granularity",
    "payload_or_null",
    "qualifiers_and_scope",
)


#: ``StageAResponse``). The producer pre-fills the packet-bound fields; the editor fills the rest.
STAGE_A_TEMPLATE_FIELDS: tuple[str, ...] = (
    "audit_id",
    "packet_root",
    "readability",
    "literal_visible_transcription",
    "operation_present",
    "action",
    "governing_instrument",
    "target_address_and_granularity",
    "payload_or_null",
    "qualifiers_and_scope",
    "source_region_ids",
    "editor_notes",
    "adjudicator_credential_ref",
    "signed_at",
    "signature",
)

#: Default render resolution (DPI). Legible for a human editor, small enough to be cheap.
DEFAULT_DPI: int = 200

#: The blind access-manifest grant: source-only (no candidate/reference capability). The compiler
#: refuses a StageA packet whose manifest is not blind; this is that grant, matched by shape.
BLIND_GRANTED_CONTEXTS: tuple[str, ...] = ("source",)

#: Neutral opaque handle prefix. The audit_id NEVER encodes the he-id / locus (blindness).
_AUDIT_ID_PREFIX = "rxa-"


class RxAuditPacketError(RuntimeError):
    """A packet could not be generated (missing renderer, unlocatable locus, or a cell mismatch)."""


@dataclass(frozen=True, slots=True)
class RxAuditPacketFailure:
    """Bounded witness for a best-effort geometry/rendering boundary failure."""

    stage: str
    detail: str
    page_index: Optional[int] = None
    rule_id: str = "lawvm_fi_he_rx_audit_packet_failure"

    def __post_init__(self) -> None:
        object.__setattr__(self, "stage", self.stage[:120])
        object.__setattr__(self, "detail", self.detail[:400])
        object.__setattr__(self, "rule_id", self.rule_id[:120])

    def to_dict(self) -> dict[str, object]:
        return {
            "rule_id": self.rule_id,
            "stage": self.stage,
            "detail": self.detail,
            "page_index": self.page_index,
        }


def _canon(obj: object) -> bytes:
    """Canonical, deterministic JSON bytes (sorted keys, compact, UTF-8) for content-addressing."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def poppler_pdftocairo_version() -> str:
    """The installed ``pdftocairo`` version string (for the render-provenance toolchain id)."""
    try:
        proc = subprocess.run(
            ["pdftocairo", "-v"], capture_output=True, text=True, check=False
        )
    except FileNotFoundError as exc:  # pragma: no cover - environment guard
        raise RxAuditPacketError(
            "poppler 'pdftocairo' is not installed — the independent renderer is required"
        ) from exc
    blob = (proc.stderr or "") + (proc.stdout or "")
    for line in blob.splitlines():
        if "pdftocairo version" in line:
            return line.split("version", 1)[1].strip()
    return "unknown"


@dataclass(frozen=True, slots=True)
class RenderedImage:
    """One rendered witness image (poppler pixels) + its content address + geometry."""

    region_id: str
    filename: str
    kind: str  # "page" | "region_band"
    page_number: int  # 1-based
    dpi: int
    width_px: int
    height_px: int
    image_sha256: str
    png_bytes: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class ProvisionLocation:
    """Where a provision body sits in the PDF, DERIVED from the pdfium text-layer geometry.

    ``page_index`` is 0-based. ``top_fraction`` / ``bottom_fraction`` are the provision band's
    vertical extent as a fraction from the page top (``None`` if the geometry was unrecoverable —
    then only full-page granularity is offered, recorded honestly). ``granularity`` is the honest
    achieved granularity: ``region_band`` (a genuine geometric crop) or ``full_page_with_hint``.
    """

    page_index: int
    granularity: str
    top_fraction: Optional[float]
    bottom_fraction: Optional[float]
    also_page_index: Optional[int]


def _payload_anchors(payload: str, min_len: int = 10) -> list[str]:
    """Distinctive alphabetic tokens of a payload (>= ``min_len`` chars) — the page-location anchors.

    Purely PDF-witness-side; mirrors the reading path's own anchor rule (never reads the XML). A
    SHORT provision body (e.g. a one-line definition) may yield no >=10-char token; the caller falls
    back to a shorter anchor length so every provision still locates.
    """
    # A FIXED pattern (maximal letter runs) + explicit length filter — never an f-string pattern,
    # so `min_len` is plain data, not compiled into the regex (FW-08 per_op_fstring_regex residue-free).
    seen: dict[str, None] = {}
    # lawvm-regex: witness_only PDF-witness anchor tokens for page location; never reads XML.
    for t in re.findall(r"[^\W\d]+", payload):
        if len(t) >= min_len:
            seen.setdefault(t, None)
    return list(seen)


def _best_page(page_texts: list[str], anchors: list[str]) -> tuple[int, int]:
    """(page_index, hit_count) of the page containing the most anchors (-1, 0 if none hit)."""
    best_page, best_hits = -1, 0
    for i, txt in enumerate(page_texts):
        hits = sum(1 for a in anchors if a in txt)
        if hits > best_hits:
            best_page, best_hits = i, hits
    return best_page, best_hits


def _norm_ws(text: str) -> str:
    # lawvm-regex: witness_only PDF-witness whitespace flatten for page location; never reads XML.
    return re.sub(r"\s+", " ", text)


def _robust_anchors(payload: str) -> list[str]:
    """Page-location anchors that degrade gracefully for short bodies (>=10 -> >=6 -> >=4 chars)."""
    for min_len in (10, 6, 4):
        anchors = _payload_anchors(payload, min_len)
        if anchors:
            return anchors
    return []


def _locate_provision(
    pdf_bytes: bytes,
    payload: str,
    dpi: int,
    *,
    failure_sink: Optional[list[RxAuditPacketFailure]] = None,
) -> ProvisionLocation:
    """Locate a provision body in the PDF via the pdfium text-layer geometry (derivation only).

    Returns the covering page (0-based) and, best-effort, the provision's vertical band as page-top
    fractions. pdfium here DERIVES the region locator; the rendered witness itself is poppler pixels.
    """
    from lawvm.tools.fi_he_ir_compare import _page_texts

    page_texts = _page_texts(pdf_bytes)
    anchors = _robust_anchors(payload)
    page_index, hits = _best_page(page_texts, anchors)
    if page_index < 0:
        # Last resort: a normalized contiguous slice of the body as a page substring.
        norm_payload = _norm_ws(payload).strip()
        probe = norm_payload[:40]
        if len(probe) >= 8:
            for i, txt in enumerate(page_texts):
                if probe in _norm_ws(txt):
                    page_index = i
                    break
    if page_index < 0:
        raise RxAuditPacketError("provision body could not be located on any PDF page")
    # Best-effort second page: if the located page misses many anchors that the NEXT page carries,
    # the body straddles the boundary — offer the next page too (full-page granularity for it).
    also_index: Optional[int] = None
    if anchors and page_index + 1 < len(page_texts):
        here = sum(1 for a in anchors if a in page_texts[page_index])
        nxt = sum(1 for a in anchors if a in page_texts[page_index + 1])
        if nxt > 0 and here < len(anchors):
            also_index = page_index + 1

    top_frac, bot_frac, granularity = _band_fractions(
        pdf_bytes, page_index, anchors, failure_sink=failure_sink
    )
    return ProvisionLocation(
        page_index=page_index,
        granularity=granularity,
        top_fraction=top_frac,
        bottom_fraction=bot_frac,
        also_page_index=also_index,
    )


def _frozen_source_region(
    pdf_bytes: bytes,
    source_occ: Optional[Occurrence],
    dpi: int,
    *,
    failure_sink: Optional[list[RxAuditPacketFailure]] = None,
) -> ProvisionLocation:
    """Locate the Stage-A crop band from the FROZEN SOURCE occurrence ALONE (task #57).

    The source :class:`~lawvm.core.assessment_bundle.Occurrence` is the op lowered from the PDF
    SOURCE reading BEFORE any candidate/reference comparison: its ``payload`` (the source-side op
    body) is derived from the source reading alone, never from the op-equality comparison or the XML
    reference. Anchoring the crop to THAT source body — instead of ``candidate_payload`` (a
    comparison OUTPUT) — makes the blind source crop source/reference-INDEPENDENT: mutating the
    candidate op tuple or the reference leaves the located page/band byte-identical.

    The source occurrence carries its OWN independent locator (``payload`` + ``raw_ref`` are the
    source reading's material), so the region is genuinely recoverable from the source alone. When
    the frozen occurrence carries no independent body at all (no ``payload``), there is NO
    source-derived locus to bind and the ONLY remaining locator would be comparison-derived — we
    REFUSE rather than fabricate independence (task #57 STOP condition).
    """
    if source_occ is None or not source_occ.payload:
        raise RxAuditPacketError(
            "frozen source occurrence carries no independent body — refusing to bind the blind "
            "Stage-A crop to comparison-derived material (task #57: no fabricated independence)"
        )
    # The located band is derived purely from the SOURCE occurrence's own body text.
    return _locate_provision(
        pdf_bytes, source_occ.payload, dpi, failure_sink=failure_sink
    )


def _select_source_crop_location(
    unit,
    pdf_bytes: bytes,
    dpi: int,
    *,
    failure_sink: Optional[list[RxAuditPacketFailure]] = None,
) -> ProvisionLocation:
    """The Stage-A crop locus for a matched unit — bound to its FROZEN SOURCE occurrence (task #57).

    This is the ONLY place the packet generator chooses the blind source crop. It consumes
    ``unit.source_occ`` (the source-side reading, frozen before comparison) and NEVER
    ``unit.candidate_payload`` (a resolver OUTPUT of the candidate/reference comparison), so the
    crop cannot leak the candidate/reference into the blind source packet.
    """
    return _frozen_source_region(
        pdf_bytes, unit.source_occ, dpi, failure_sink=failure_sink
    )


def _band_fractions(
    pdf_bytes: bytes,
    page_index: int,
    anchors: list[str],
    *,
    failure_sink: Optional[list[RxAuditPacketFailure]] = None,
) -> tuple[Optional[float], Optional[float], str]:
    """The provision band's page-top fractions from pdfium char boxes (best-effort geometry).

    Returns ``(top_fraction, bottom_fraction, granularity)``. Falls back to ``(None, None,
    'full_page_with_hint')`` when the char-box geometry is unrecoverable — recorded honestly.
    """
    if not anchors:
        return None, None, "full_page_with_hint"
    try:
        import pypdfium2 as pdfium

        from lawvm.ingest.visual import PDFIUM_LOCK

        with PDFIUM_LOCK:
            pdf = pdfium.PdfDocument(pdf_bytes)
            try:
                page = pdf[page_index]
                _w, height = page.get_size()
                tp = page.get_textpage()
                try:
                    txt = tp.get_text_range()
                    tops: list[float] = []
                    bots: list[float] = []
                    for a in anchors:
                        i = txt.find(a)
                        if i < 0:
                            continue
                        _l, b, _r, t = tp.get_charbox(i)  # points, origin bottom-left
                        tops.append(t)
                        bots.append(b)
                finally:
                    tp.close()
            finally:
                pdf.close()
    except Exception as exc:  # pragma: no cover - geometry backend is best-effort
        if failure_sink is not None:
            failure_sink.append(
                RxAuditPacketFailure(
                    stage="pdfium_band_geometry",
                    detail=f"{type(exc).__name__}: {exc}",
                    page_index=page_index,
                    rule_id="lawvm_fi_he_rx_band_geometry_failed",
                )
            )
        return None, None, "full_page_with_hint"
    if not tops or height <= 0:
        return None, None, "full_page_with_hint"
    top_frac = max(0.0, (height - max(tops)) / height)
    bot_frac = min(1.0, (height - min(bots)) / height)
    if bot_frac <= top_frac:
        return None, None, "full_page_with_hint"
    return top_frac, bot_frac, "region_band"


def _render_poppler(
    pdf_path: Path,
    page_1based: int,
    dpi: int,
    *,
    crop: Optional[tuple[int, int, int, int]] = None,
) -> bytes:
    """Rasterize one page (or a crop band) to PNG bytes with poppler ``pdftocairo`` (independent renderer).

    ``crop`` is ``(x_px, y_px, w_px, h_px)`` in device pixels at ``dpi`` (top-left origin). The
    ``pdftocairo`` output filename is fixed by the tool (``<base>-<page>.png``); we read the single
    produced file.
    """
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        base = str(Path(td) / "out")
        cmd = [
            "pdftocairo", "-png", "-r", str(dpi),
            "-f", str(page_1based), "-l", str(page_1based),
        ]
        if crop is not None:
            x_px, y_px, w_px, h_px = crop
            cmd += ["-x", str(x_px), "-y", str(y_px), "-W", str(w_px), "-H", str(h_px)]
        cmd += [str(pdf_path), base]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RxAuditPacketError(
                f"pdftocairo failed (rc={proc.returncode}) on page {page_1based}: {proc.stderr[:200]}"
            )
        pngs = sorted(Path(td).glob("*.png"))
        if not pngs:
            raise RxAuditPacketError(f"pdftocairo produced no PNG for page {page_1based}")
        return pngs[0].read_bytes()


def _page_size_pts(
    pdf_bytes: bytes,
    page_index: int,
    *,
    failure_sink: Optional[list[RxAuditPacketFailure]] = None,
) -> tuple[float, float]:
    """(width_pts, height_pts) of a page (0.0, 0.0 if the backend is unavailable)."""
    try:
        import pypdfium2 as pdfium

        from lawvm.ingest.visual import PDFIUM_LOCK

        with PDFIUM_LOCK:
            pdf = pdfium.PdfDocument(pdf_bytes)
            try:
                w, h = pdf[page_index].get_size()
                return float(w), float(h)
            finally:
                pdf.close()
    except Exception as exc:  # pragma: no cover
        if failure_sink is not None:
            failure_sink.append(
                RxAuditPacketFailure(
                    stage="pdfium_page_geometry",
                    detail=f"{type(exc).__name__}: {exc}",
                    page_index=page_index,
                    rule_id="lawvm_fi_he_rx_page_geometry_failed",
                )
            )
        return 0.0, 0.0


def _render_cell_images(
    pdf_bytes: bytes,
    pdf_path: Path,
    loc: ProvisionLocation,
    dpi: int,
    *,
    failure_sink: Optional[list[RxAuditPacketFailure]] = None,
) -> list[RenderedImage]:
    """Render the poppler witness images for one cell: the covering page(s) + a best-effort band crop."""
    images: list[RenderedImage] = []
    scale = dpi / 72.0

    def _page_image(page_index: int, ordinal: int) -> RenderedImage:
        png = _render_poppler(pdf_path, page_index + 1, dpi)
        return RenderedImage(
            region_id=f"region-{ordinal:03d}-page",
            filename=f"page-{ordinal:03d}.png",
            kind="page",
            page_number=page_index + 1,
            dpi=dpi,
            width_px=_png_dims(png)[0],
            height_px=_png_dims(png)[1],
            image_sha256=_sha256_hex(png),
            png_bytes=png,
        )

    ordinal = 0
    images.append(_page_image(loc.page_index, ordinal))
    ordinal += 1
    if loc.also_page_index is not None:
        images.append(_page_image(loc.also_page_index, ordinal))
        ordinal += 1

    # Best-effort region-band crop (disambiguates co-page provisions without revealing the candidate).
    top_frac, bot_frac = loc.top_fraction, loc.bottom_fraction
    if loc.granularity == "region_band" and top_frac is not None and bot_frac is not None:
        w_pts, h_pts = _page_size_pts(
            pdf_bytes, loc.page_index, failure_sink=failure_sink
        )
        if w_pts > 0 and h_pts > 0:
            margin_px = int(0.10 * (bot_frac - top_frac) * h_pts * scale) + 12
            y_px = max(0, int(top_frac * h_pts * scale) - margin_px)
            h_px = int((bot_frac - top_frac) * h_pts * scale) + 2 * margin_px
            w_px = int(w_pts * scale)
            try:
                png = _render_poppler(
                    pdf_path, loc.page_index + 1, dpi, crop=(0, y_px, w_px, h_px)
                )
                images.append(
                    RenderedImage(
                        region_id=f"region-{ordinal:03d}-band",
                        filename=f"region-{ordinal:03d}.png",
                        kind="region_band",
                        page_number=loc.page_index + 1,
                        dpi=dpi,
                        width_px=_png_dims(png)[0],
                        height_px=_png_dims(png)[1],
                        image_sha256=_sha256_hex(png),
                        png_bytes=png,
                    )
                )
            except RxAuditPacketError:
                pass  # keep the full-page witness; band is best-effort
    return images


def _png_dims(png: bytes) -> tuple[int, int]:
    """(width, height) of a PNG from its IHDR (no image library needed)."""
    if len(png) >= 24 and png[12:16] == b"IHDR":
        return (
            int.from_bytes(png[16:20], "big"),
            int.from_bytes(png[20:24], "big"),
        )
    return (0, 0)


def _build_candidate_operation(unit, structural_address: str, locus_family: str, dest: str) -> dict:
    """The NEUTRAL canonical candidate operation tuple the RX cell asserts (the StageB payload).

    Fields are exactly :data:`MATERIAL_FIELDS`. ``action`` is the source op verb; the governing
    instrument is the amended statute id; the target carries its address + granularity family;
    the payload is the independently-read op body (real HE text — a PRIVATE, post-commit artifact).
    """
    parts = structural_address.split("/")
    statute_id = "/".join(parts[:2]) if len(parts) >= 3 else structural_address
    section = parts[-1] if len(parts) >= 3 else structural_address
    granularity = _GRANULARITY_BY_FAMILY.get(locus_family, "provision")
    target = f"{statute_id} § {section} ({granularity})"
    if dest:
        target += f" -> {dest}"
    action = unit.source_occ.action if unit.source_occ is not None else ""
    payload = unit.candidate_payload
    return {
        "operation_present": True,
        "action": action,
        "governing_instrument": statute_id,
        "target_address_and_granularity": target,
        "payload_or_null": payload,
        "qualifiers_and_scope": [],
    }


#: Honest granularity words for the op-locus families (matches ``operation_locus_family``).
_GRANULARITY_BY_FAMILY: dict[str, str] = {
    "mod": "amended section",
    "ins": "inserted section",
    "rel": "relocated section",
    "tmp": "temporary provision",
    "hdg": "heading",
}


def _audit_id(salt: str, claim_id: str) -> str:
    """The opaque blind handle for a cell — a salted digest of the (private) claim id.

    Non-invertible without the salt (which lives ONLY in the sealed unit map), and it NEVER encodes
    the he-id / locus, so the StageA packet stays claim-hidden.
    """
    return _AUDIT_ID_PREFIX + _sha256_hex(_canon([salt, claim_id]))[:20]


def _stage_a_template(audit_id: str, packet_root: str, region_ids: list[str]) -> dict:
    """The 15-field blind StageA derivation template (packet-bound fields pre-filled, rest blank)."""
    return {
        "audit_id": audit_id,
        "packet_root": packet_root,
        "readability": None,  # editor: "readable" | "unreadable" | "ambiguous"
        "literal_visible_transcription": "",
        "operation_present": None,
        "action": "",
        "governing_instrument": "",
        "target_address_and_granularity": "",
        "payload_or_null": None,
        "qualifiers_and_scope": [],
        "source_region_ids": region_ids,
        "editor_notes": "",
        "adjudicator_credential_ref": "",
        "signed_at": "",
        "signature": "",
        "_instructions": (
            "From the RENDERED source page(s) ALONE, derive the material operation this provision "
            "enacts: the action verb, the governing (amended) instrument, the target address + "
            "granularity, the enacted body text (or null), and any scope qualifiers. Do NOT consult "
            "any external reference. Set readability=unreadable/ambiguous if you cannot settle it."
        ),
    }


@dataclass
class PacketGenerationResult:
    """The outcome of a generation run (counts + the manifest path; no payload text)."""

    out_dir: Path
    packet_count: int
    manifest_path: Path
    unit_map_path: Path
    failures: tuple[RxAuditPacketFailure, ...] = ()


def generate_packets(
    farchive_path: str,
    out_dir: Path,
    *,
    salt: str,
    presentation_salt: str,
    dpi: int = DEFAULT_DPI,
    verify_rx: bool = True,
) -> PacketGenerationResult:
    """Generate the 44 blind-audit packets from the frozen reliance-grade RX cells.

    One assessment run per distinct RX HE; for each frozen RX cell: build the neutral candidate op
    tuple, locate the provision via the pdfium text-layer geometry, render the covering page(s) + a
    best-effort band with poppler, and emit the blind StageA packet + the private StageB envelope
    material. Finally seal the opaque->claim unit map + the post-seal presentation order.
    """
    from lawvm.tools.fi_he_op_census import assess_slice

    census = assess_slice(farchive_path, verify_rx=verify_rx)
    frozen_cells = list(census.rx_cells)
    if not frozen_cells:
        raise RxAuditPacketError("no reliance-grade RX cells discovered — refusing an empty audit")

    renderer_version = poppler_pdftocairo_version()
    renderer_id = f"renderer:poppler-pdftocairo@{renderer_version}"

    stage_a_dir = out_dir / "stage_a"
    private_dir = out_dir / "private"
    stage_b_dir = private_dir / "stage_b"
    for d in (stage_a_dir, stage_b_dir):
        d.mkdir(parents=True, exist_ok=True)

    # Group frozen cells by HE number so each PDF is read + assessed once.
    by_he: dict[int, list] = {}
    for cell in frozen_cells:
        n = int(cell.he_id.split()[1].split("/")[0])
        by_he.setdefault(n, []).append(cell)

    from farchive import Farchive

    manifest_cells: list[dict] = []
    failures: list[RxAuditPacketFailure] = []
    unit_map: dict[str, str] = {}
    audit_ids_ordered: list[str] = []
    import tempfile

    for n in sorted(by_he):
        pdf_loc = slice_mod.pdf_locator(n)
        xml_loc = slice_mod.xml_locator(n)
        he_id = slice_mod.he_id(n)
        fa = Farchive(farchive_path)
        try:
            pdf_bytes = fa.get(pdf_loc)
        finally:
            fa.close()
        if not pdf_bytes:
            raise RxAuditPacketError(f"{he_id}: source PDF {pdf_loc!r} is absent/empty in the farchive")
        report, identity = run_from_farchive(
            farchive_path=farchive_path,
            pdf_locator=pdf_loc,
            xml_locator=xml_loc,
            he_year=slice_mod.SLICE_YEAR,
            he_number=n,
            he_id=he_id,
        )
        units_by_id = {u.unit_id: u for u in report.account.units}

        with tempfile.TemporaryDirectory() as td:
            pdf_path = Path(td) / "source.pdf"
            pdf_path.write_bytes(pdf_bytes)

            for cell in by_he[n]:
                unit_id = f"unit:{cell.unit_locus}"
                unit = units_by_id.get(unit_id)
                if unit is None or not isinstance(unit.disposition, ReferenceExact):
                    raise RxAuditPacketError(
                        f"{he_id}: frozen RX cell {cell.unit_locus!r} not found as a ReferenceExact "
                        "unit in the fresh assessment (census drift)"
                    )
                if unit.candidate_payload is None:
                    raise RxAuditPacketError(
                        f"{he_id}: RX cell {cell.unit_locus!r} has no candidate payload (unexpected)"
                    )
                structural_address, locus_family, dest = split_locus_key(cell.unit_locus)
                candidate = _build_candidate_operation(
                    unit, structural_address, locus_family, dest
                )
                # The globally-unique, HE-qualified real claim id (names the HE -> PRIVATE only).
                claim_id = f"{he_id}|{unit_id}"
                audit_id = _audit_id(salt, claim_id)

                # The blind Stage-A crop is bound to the FROZEN SOURCE occurrence's own region
                # (task #57), NEVER to the candidate/reference comparison output — so mutating the
                # candidate op or the reference cannot move the source crop.
                loc = _select_source_crop_location(
                    unit, pdf_bytes, dpi, failure_sink=failures
                )
                images = _render_cell_images(
                    pdf_bytes, pdf_path, loc, dpi, failure_sink=failures
                )

                w_pts, h_pts = _page_size_pts(
                    pdf_bytes, loc.page_index, failure_sink=failures
                )
                provenance = {
                    "renderer": "poppler-pdftocairo",
                    "renderer_version": renderer_version,
                    "renderer_independent_of_reading_backend": True,
                    "dpi": dpi,
                    "raw_pdf_sha256": identity.pdf_sha256,
                    "page_geometry_pts": {"width": round(w_pts, 2), "height": round(h_pts, 2)},
                    "rendered_pages_1based": [img.page_number for img in images],
                    "granularity": loc.granularity,
                    "region_band_top_fraction": loc.top_fraction,
                    "region_band_bottom_fraction": loc.bottom_fraction,
                    "images": [
                        {
                            "region_id": img.region_id,
                            "filename": img.filename,
                            "kind": img.kind,
                            "page_number": img.page_number,
                            "width_px": img.width_px,
                            "height_px": img.height_px,
                            "image_sha256": img.image_sha256,
                        }
                        for img in images
                    ],
                }
                region_ids = [img.region_id for img in images]
                # The packet root content-addresses the rendered locus material + provenance.
                packet_root = _sha256_hex(
                    _canon(
                        {
                            "images": provenance["images"],
                            "raw_pdf_sha256": identity.pdf_sha256,
                            "dpi": dpi,
                            "granularity": loc.granularity,
                            "region_ids": region_ids,
                        }
                    )
                )

                region_hint = _region_hint(loc, len(by_he[n]))
                packet = {
                    "audit_id": audit_id,
                    "packet_root": packet_root,
                    "access_manifest": {
                        "granted_contexts": list(BLIND_GRANTED_CONTEXTS),
                        "blind": True,
                    },
                    "source_region_ids": region_ids,
                    "region_hint": region_hint,
                    "renderer_toolchain_ids": [renderer_id],
                    "render_provenance": provenance,
                    "stage_a_response_template": _stage_a_template(
                        audit_id, packet_root, region_ids
                    ),
                }

                cell_dir = stage_a_dir / audit_id
                cell_dir.mkdir(parents=True, exist_ok=True)
                for img in images:
                    (cell_dir / img.filename).write_bytes(img.png_bytes)
                (cell_dir / "packet.json").write_text(
                    json.dumps(packet, indent=2, ensure_ascii=False, sort_keys=True),
                    encoding="utf-8",
                )

                # PRIVATE StageB envelope material (neutral candidate op; carries real payload text).
                envelope = {
                    "audit_id": audit_id,
                    "candidate_operation": candidate,
                    "material_fields": list(MATERIAL_FIELDS),
                    "envelope_pre_seal_id": _sha256_hex(_canon(candidate)),
                }
                (stage_b_dir / f"{audit_id}.json").write_text(
                    json.dumps(envelope, indent=2, ensure_ascii=False, sort_keys=True),
                    encoding="utf-8",
                )

                unit_map[audit_id] = claim_id
                audit_ids_ordered.append(audit_id)

                manifest_cells.append(
                    {
                        "audit_id": audit_id,
                        "packet_root": packet_root,
                        "he_number": n,
                        "structural_address": structural_address,
                        "locus_family": locus_family,
                        "dimension": cell.dimension,
                        "raw_pdf_sha256": identity.pdf_sha256,
                        "raw_xml_sha256": identity.xml_sha256,
                        "granularity": loc.granularity,
                        "rendered_pages_1based": [img.page_number for img in images],
                        "image_sha256": [img.image_sha256 for img in images],
                        "image_count": len(images),
                    }
                )

    if len(manifest_cells) != len(frozen_cells):
        raise RxAuditPacketError(
            f"generated {len(manifest_cells)} packets != {len(frozen_cells)} frozen RX cells"
        )

    presentation_order = _presentation_order(audit_ids_ordered, presentation_salt)

    unit_map_record = {
        "note": (
            "SEALED PRIVATE artifact — the ONLY place the opaque audit_id <-> real claim id mapping "
            "exists. Withheld from every StageA packet (blindness)."
        ),
        "audit_id_salt": salt,
        "presentation_order_salt": presentation_salt,
        "mapping": dict(sorted(unit_map.items())),
        "presentation_order": presentation_order,
    }
    unit_map_path = private_dir / "unit_map.json"
    unit_map_path.write_text(
        json.dumps(unit_map_record, indent=2, ensure_ascii=False, sort_keys=True),
        encoding="utf-8",
    )

    manifest = {
        "schema": "lawvm.rx_audit_packet_manifest/v1",
        "audited_proposition": (
            "From the visibly rendered source locus alone, an independent Finnish legal editor "
            "derives this same material operation tuple (pixel-only, claim-hidden)."
        ),
        "slice_year": slice_mod.SLICE_YEAR,
        "packet_count": len(manifest_cells),
        "expected_rx_cell_count": len(frozen_cells),
        "dpi": dpi,
        "renderer_toolchain_id": renderer_id,
        "material_fields": list(MATERIAL_FIELDS),
        "blind_access_manifest": {
            "granted_contexts": list(BLIND_GRANTED_CONTEXTS),
            "blind": True,
        },
        "granularity_distribution": _count_by(
            [c["granularity"] for c in manifest_cells]
        ),
        "failures": [failure.to_dict() for failure in failures],
        "cells": sorted(manifest_cells, key=lambda c: c["audit_id"]),
    }
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, sort_keys=True),
        encoding="utf-8",
    )

    return PacketGenerationResult(
        out_dir=out_dir,
        packet_count=len(manifest_cells),
        manifest_path=manifest_path,
        unit_map_path=unit_map_path,
        failures=tuple(failures),
    )


def _region_hint(loc: ProvisionLocation, cells_on_he: int) -> str:
    """A NEUTRAL region hint — locates the provision WITHOUT naming it or revealing the candidate."""
    if loc.granularity == "region_band" and loc.top_fraction is not None:
        pct = round(loc.top_fraction * 100)
        base = (
            f"The target provision's enacted body begins at approximately {pct}% down the rendered "
            "page; a cropped band image marks the region."
        )
    else:
        base = (
            "The target provision appears on the rendered page(s); identify the enacting provision "
            "and transcribe its enacted body."
        )
    if cells_on_he > 1:
        base += " (Multiple provisions may be visible on this page; use the marked region.)"
    return base


def _presentation_order(audit_ids: list[str], salt: str) -> list[str]:
    """A deterministic, salt-shuffled presentation order (a post-seal permutation of the handles)."""
    return [aid for _, aid in sorted((_sha256_hex(_canon([salt, aid])), aid) for aid in audit_ids)]


def _count_by(items: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for it in items:
        out[it] = out.get(it, 0) + 1
    return out


#: The default gitignored output dir (never committed; the PDFs are read in-place).
DEFAULT_OUT_DIR = "rx_audit_packets"


def main(args: argparse.Namespace) -> None:
    import secrets

    farchive = getattr(args, "farchive", None) or slice_mod.FARCHIVE_REL
    out_dir = Path(getattr(args, "out_dir", None) or DEFAULT_OUT_DIR)
    salt = getattr(args, "salt", None) or secrets.token_hex(16)
    presentation_salt = getattr(args, "presentation_salt", None) or secrets.token_hex(16)
    dpi = int(getattr(args, "dpi", None) or DEFAULT_DPI)
    result = generate_packets(
        str(farchive),
        out_dir,
        salt=salt,
        presentation_salt=presentation_salt,
        dpi=dpi,
        verify_rx=not bool(getattr(args, "no_verify_rx", False)),
    )
    print(f"generated {result.packet_count} blind-audit packets -> {result.out_dir}")
    print(f"  manifest:  {result.manifest_path}")
    print(f"  unit map:  {result.unit_map_path}  (PRIVATE — sealed opaque<->claim mapping)")
