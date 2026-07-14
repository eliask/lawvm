'``fi-he-assessment-bundle`` — emit an HE op-disposition AssessmentBundle from two witnesses.\n\nAll logic lives in the adapter; this file only wires\nargv → inputs → output.\n'
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

from lawvm.finland.he_disposition_adapter import (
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
    report = run(
        xml_path=Path(args.xml),
        reading_text_path=Path(args.reading_text),
        he_year=int(args.he_year),
        he_number=int(args.he_number),
        he_id=str(args.he_id) if args.he_id else None,
    )
    if bool(args.json):
        print(report.canonical_json())
    else:
        print(_census_text(report))
