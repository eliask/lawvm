'``fi-he-assessment-bundle`` — emit an HE op-disposition AssessmentBundle from two witnesses.\n\nAll logic lives in the adapter; this file only wires\nargv → inputs → output.\n'
from __future__ import annotations

import argparse
import hashlib
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from lawvm.finland.he_disposition_adapter import (
    PRODUCER_ID,
    HEAssessmentInputs,
    HEOpDispositionReport,
    assess_he_operations,
)

_MAX_INPUT_BYTES = 16 * 1024 * 1024


def _read(path: Path) -> bytes:
    raw = path.read_bytes()
    if len(raw) > _MAX_INPUT_BYTES:
        raise ValueError(f"input exceeds {_MAX_INPUT_BYTES} bytes: {path}")
    return raw


def _content_ref(prefix: str, raw: bytes) -> str:
    """A CONTENT-ADDRESSED source-package ref: a stable digest of the bytes, NOT a basename.

    A basename identifies nothing verifiable (two different files can share a name; a rename hides
    a content change). The SHA-256 of the actual bytes binds the ref to WHAT was read, so the
    assessment's source packages are tamper-evident (soundness hole #7).
    """
    return f"{prefix}:sha256:{hashlib.sha256(raw).hexdigest()}"


def run(
    *, xml_path: Path, reading_text_path: Path, he_year: int, he_number: int, he_id: str | None
) -> HEOpDispositionReport:
    """Assemble the inputs and run the assessment (pure over the two files)."""
    xml_raw = _read(xml_path)
    reading_raw = _read(reading_text_path)
    reading_text = reading_raw.decode("utf-8")
    inputs = HEAssessmentInputs(
        xml_bytes=xml_raw,
        reading_text=reading_text,
        he_year=he_year,
        he_number=he_number,
        he_id=he_id,
        source_package_refs=(
            _content_ref("xml", xml_raw),
            _content_ref("pdf_reading", reading_raw),
        ),
        pdf_locator=str(reading_text_path),
    )
    return assess_he_operations(inputs)


def _code_revision() -> str:
    """The lawvm git revision the assessment was produced at (empty if not a git checkout).

    Recorded in the frozen integration identity so a re-emitted bundle is bound to a REVIEWABLE
    code state (task #25 item 1: record the code revision alongside the parser/lowerer ids).
    """
    try:
        return (
            subprocess.check_output(
                ["git", "rev-parse", "HEAD"], stderr=subprocess.DEVNULL
            )
            .decode()
            .strip()
        )
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return ""


@dataclass(frozen=True, slots=True)
class FrozenIntegrationIdentity:
    """The reproducible identity of ONE real-HE assessment run — the frozen integration artifact.

    Binds the emitted bundle to (a) the exact SOURCE BYTES it was computed over (content-addressed
    sha256 of the PDF + XML pulled from the farchive), (b) the CODE revision, and (c) the
    toolchain identities (production PDF-reader-derived parser id, independent AKN lowerer id, and
    the strict byte-identity equivalence-implementation digest). An integrator re-emitting the
    bundle on the same farchive bytes reproduces this identity exactly — the honest cross-check
    handle for the downstream consumer.
    """

    pdf_locator: str
    xml_locator: str
    pdf_sha256: str
    xml_sha256: str
    code_revision: str
    parser_id: str
    lowerer_id: str
    equivalence_impl_digest: str
    producer_id: str


def run_from_farchive(
    *,
    farchive_path: str,
    pdf_locator: str,
    xml_locator: str,
    he_year: int,
    he_number: int,
    he_id: Optional[str] = None,
    out_path: Optional[Path] = None,
    reading_text: Optional[str] = None,
) -> tuple[HEOpDispositionReport, FrozenIntegrationIdentity]:
    """Assess one REAL HE straight from the farchive via the PRODUCTION reader, freeze its identity.

    Reads the PDF + XML bytes for ``pdf_locator`` / ``xml_locator`` from ``farchive_path``, extracts
    the PDF reading through the SAME production reader the comparator uses
    (:func:`lawvm.tools.fi_he_ir_compare.he_pdf_reading_text` — native pdfium text layer for a
    born-digital HE), runs :func:`assess_he_operations`, and (if ``out_path`` is given) writes the
    canonical-JSON v1 assessment bundle there. Returns the report + the
    :class:`FrozenIntegrationIdentity` recording the frozen source hashes + toolchain ids.

    The integration test and downstream cross-validation use this entry point
    to reproduce identical bundle bytes from archived inputs.
    """
    from farchive import Farchive

    from lawvm.finland.he_independent_lowering import (
        LOWERING_ID,
        NON_MASKING_FOLD_SET_FINGERPRINT,
    )
    from lawvm.tools.fi_he_ir_compare import PARSER_ID, he_pdf_reading_text

    fa = Farchive(farchive_path)
    try:
        pdf_bytes = fa.get(pdf_locator)
        xml_bytes = fa.get(xml_locator)
    finally:
        fa.close()
    if not pdf_bytes:
        raise ValueError(f"HE main.pdf not found in farchive: {pdf_locator}")
    if not xml_bytes:
        raise ValueError(f"HE main.xml not found in farchive: {xml_locator}")
    # The PRODUCTION reading path (native pdfium text layer, geom fallback only for scanned HEs).
    # A caller (the Sequence-A census runner) may pass a precomputed reading of the SAME locator to
    # avoid a second pdfium parse; it is byte-identical to extracting it here.
    if reading_text is None:
        reading_text = he_pdf_reading_text(farchive_path, pdf_locator)

    inputs = HEAssessmentInputs(
        xml_bytes=xml_bytes,
        reading_text=reading_text,
        he_year=he_year,
        he_number=he_number,
        he_id=he_id,
        source_package_refs=(
            _content_ref("pdf", pdf_bytes),
            _content_ref("xml", xml_bytes),
        ),
        pdf_locator=pdf_locator,
    )
    report = assess_he_operations(inputs)
    identity = FrozenIntegrationIdentity(
        pdf_locator=pdf_locator,
        xml_locator=xml_locator,
        pdf_sha256=hashlib.sha256(pdf_bytes).hexdigest(),
        xml_sha256=hashlib.sha256(xml_bytes).hexdigest(),
        code_revision=_code_revision(),
        parser_id=PARSER_ID,
        lowerer_id=LOWERING_ID,
        equivalence_impl_digest=(
            f"strict_byte_identity:{NON_MASKING_FOLD_SET_FINGERPRINT}:{LOWERING_ID}"
        ),
        producer_id=PRODUCER_ID,
    )
    if out_path is not None:
        Path(out_path).write_text(report.canonical_json(), encoding="utf-8")
    return report, identity


def _census_text(report: HEOpDispositionReport) -> str:
    lines = [
        f"{report.he_id} HE op-disposition census",
        f"  universe units: {report.unit_count}",
        "  by disposition (lawvm-native headline):",
    ]
    for key, count in sorted(report.lawvm_census.items()):
        lines.append(f"    {key}: {count}")
    lines.append(
        f"  reference_exact: {report.reference_exact_count} "
        f"({report.percent_reference_exact:.1f}% — SECONDARY diagnostic only)"
    )
    return "\n".join(lines)


def main(args: argparse.Namespace) -> None:
    farchive = getattr(args, "farchive", None)
    if farchive:
        # Real-HE farchive mode: read PDF + XML by locator, run the PRODUCTION reader, assess, and
        
        report, identity = run_from_farchive(
            farchive_path=str(farchive),
            pdf_locator=str(args.pdf_locator),
            xml_locator=str(args.xml_locator),
            he_year=int(args.he_year),
            he_number=int(args.he_number),
            he_id=str(args.he_id) if args.he_id else None,
            out_path=Path(args.out) if getattr(args, "out", None) else None,
        )
        if getattr(args, "overlay_out", None):
            Path(args.overlay_out).write_text(
                report.operation_overlay_json(), encoding="utf-8"
            )
        if bool(args.json):
            print(report.canonical_json())
        else:
            print(_census_text(report))
            print(f"  code_revision: {identity.code_revision}")
            print(f"  pdf sha256: {identity.pdf_sha256}")
            print(f"  xml sha256: {identity.xml_sha256}")
            if getattr(args, "out", None):
                print(f"  bundle re-emitted to: {args.out}")
        return
    if not args.xml or not args.reading_text:
        raise SystemExit(
            "fi-he-assessment-bundle: pass either --farchive/--pdf-locator/--xml-locator "
            "(farchive mode) or --xml/--reading-text (file mode)"
        )
    report = run(
        xml_path=Path(args.xml),
        reading_text_path=Path(args.reading_text),
        he_year=int(args.he_year),
        he_number=int(args.he_number),
        he_id=str(args.he_id) if args.he_id else None,
    )
    if getattr(args, "overlay_out", None):
        Path(args.overlay_out).write_text(report.operation_overlay_json(), encoding="utf-8")
    if bool(args.json):
        print(report.canonical_json())
    else:
        print(_census_text(report))
