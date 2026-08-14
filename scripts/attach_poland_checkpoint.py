#!/usr/bin/env python3
"""Attach one archived Polish official consolidated checkpoint.

The report is a source/evidence artifact.  It never changes replay state and
does not choose between the official T/U attachment lanes unless
``--text-type`` is supplied explicitly.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lawvm.poland.acquisition import POLAND_DEFAULT_ARCHIVE
from lawvm.poland.checkpoints import (
    PLCheckpointAttachmentReport,
    index_poland_checkpoints_farchive,
    load_poland_checkpoint_attachment_farchive,
)


def _summary(report: PLCheckpointAttachmentReport, out_path: Path) -> dict[str, object]:
    return {
        "archive_path": report.archive_path,
        "notice_publication_id": report.candidate.notice_publication_id,
        "target_publication_id": report.candidate.target_publication_id,
        "disposition": report.disposition.value,
        "legal_as_of": report.legal_as_of,
        "notice_html_lane": report.notice_html_lane.value if report.notice_html_lane is not None else None,
        "attachment_candidates": len(report.attachment_candidates),
        "selected_attachment": report.selected_attachment.text_type_code
        if report.selected_attachment is not None
        else None,
        "residuals": len(report.residuals),
        "out": str(out_path),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=POLAND_DEFAULT_ARCHIVE)
    parser.add_argument("--notice", required=True, help="checkpoint notice publication, e.g. DU/2013/1450")
    parser.add_argument("--target", required=True, help="target normative publication, e.g. DU/2012/855")
    parser.add_argument("--text-type", choices=("T", "U"), help="explicitly select one official attachment lane")
    parser.add_argument("--out", type=Path, default=Path("/tmp/poland-checkpoint-attachment.json"))
    args = parser.parse_args()

    index = index_poland_checkpoints_farchive(args.archive)
    matches = tuple(
        candidate
        for candidate in index.candidates
        if candidate.notice_publication_id == args.notice
        and candidate.target_publication_id == args.target
    )
    if len(matches) != 1:
        raise SystemExit(
            f"expected one checkpoint candidate for {args.notice} -> {args.target}, found {len(matches)}"
        )
    report = load_poland_checkpoint_attachment_farchive(
        args.archive,
        matches[0],
        attachment_text_type_code=args.text_type,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report.to_jsonable(), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(_summary(report, args.out), ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
