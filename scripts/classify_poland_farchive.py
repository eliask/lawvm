#!/usr/bin/env python3
"""Audit or backfill format-aware storage classes in ``poland.farchive``.

The archive's legal/source content is immutable; this maintenance command only
fills the farchive compression-policy column from the raw payload bytes.  It
never changes locators, spans, digests, or payloads.  The default is a dry-run;
``--apply`` takes the archive writer lock and updates only NULL classes.  Any
pre-existing class that disagrees with the byte classifier aborts before the
transaction, preserving an explicit conflict instead of silently widening a
policy.
"""

from __future__ import annotations

import argparse
import collections
import fcntl
import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sys
from typing import Final

from farchive import Farchive

# When this operational script is launched by ``systemd-run`` or directly by
# path, Python may put only ``scripts/`` on ``sys.path``.  Keep the repository
# root explicit so the classifier uses the same local frontend package as the
# tests and other Poland commands.
_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(_REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPOSITORY_ROOT))

from lawvm.poland.storage import classify_poland_payload


DEFAULT_ARCHIVE: Final[Path] = Path("data/poland.farchive")
DEFAULT_REPORT: Final[Path] = Path(".tmp/poland_storage_classification_20260813.json")


@dataclass(frozen=True, slots=True)
class _BlobClassification:
    digest: str
    storage_class: str
    rule_id: str
    raw_size: int
    stored_size: int
    existing_class: str | None


def _scan(path: Path) -> tuple[_BlobClassification, ...]:
    rows: list[_BlobClassification] = []
    with Farchive(path, readonly=True) as archive:
        for digest, raw_size, stored_size, existing_class in archive._conn.execute(
            "select digest, raw_size, stored_self_size, storage_class from blob order by digest"
        ):
            raw = archive._read_raw(digest)
            if raw is None:
                raise RuntimeError(f"blob {digest} has no readable payload")
            classification = classify_poland_payload(raw)
            rows.append(
                _BlobClassification(
                    digest=digest,
                    storage_class=classification.storage_class.value,
                    rule_id=classification.rule_id,
                    raw_size=raw_size,
                    stored_size=stored_size,
                    existing_class=existing_class,
                )
            )
    return tuple(rows)


def _report(
    path: Path,
    rows: tuple[_BlobClassification, ...],
    *,
    applied: bool,
    changed_count: int,
    mismatch_count: int,
) -> dict[str, object]:
    by_class: dict[str, dict[str, int]] = {}
    rules: collections.Counter[str] = collections.Counter()
    for row in rows:
        item = by_class.setdefault(row.storage_class, {"blobs": 0, "raw_bytes": 0, "stored_bytes": 0})
        item["blobs"] += 1
        item["raw_bytes"] += row.raw_size
        item["stored_bytes"] += row.stored_size
        rules[row.rule_id] += 1
    return {
        "schema": "lawvm.poland.storage_classification.v1",
        "archive": str(path),
        "observed_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "blob_count": len(rows),
        "applied": applied,
        "changed_count": changed_count,
        "mismatch_count": mismatch_count,
        "format_classes": by_class,
        "rule_counts": dict(sorted(rules.items())),
        "storage_class_is_compression_policy_only": True,
        "replay_authorized": False,
    }


def _apply(
    path: Path,
    rows: tuple[_BlobClassification, ...],
    *,
    batch_size: int,
) -> int:
    lock_path = path.with_name(path.name + ".writer.lock")
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        conn = sqlite3.connect(path, timeout=60)
        try:
            current = {
                digest: storage_class
                for digest, storage_class in conn.execute(
                    "select digest, storage_class from blob"
                )
            }
            missing = [row.digest for row in rows if row.digest not in current]
            if missing:
                raise RuntimeError(f"archive changed during scan; missing {len(missing)} digests")
            conflicts = [
                row
                for row in rows
                if current[row.digest] is not None
                and current[row.digest] != row.storage_class
            ]
            if conflicts:
                sample = ", ".join(
                    f"{row.digest[:16]}:{current[row.digest]}!={row.storage_class}"
                    for row in conflicts[:5]
                )
                raise RuntimeError(
                    f"{len(conflicts)} pre-existing storage-class conflicts; {sample}"
                )
            updates = [
                (row.storage_class, row.digest)
                for row in rows
                if current[row.digest] is None
            ]
            for offset in range(0, len(updates), batch_size):
                batch = updates[offset : offset + batch_size]
                with conn:
                    conn.executemany("update blob set storage_class=? where digest=?", batch)
                checkpoint = conn.execute("pragma wal_checkpoint(truncate)").fetchone()
                if checkpoint is not None and checkpoint[0] != 0:
                    raise RuntimeError(
                        "WAL checkpoint was busy while applying storage classes: "
                        f"{tuple(checkpoint)}"
                    )
            return len(updates)
        finally:
            conn.close()
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--apply", action="store_true", help="backfill NULL storage classes")
    parser.add_argument(
        "--batch-size",
        type=int,
        default=250,
        help="rows per commit/checkpoint when applying (default: 250)",
    )
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    rows = _scan(args.archive)
    conflicts = sum(
        row.existing_class is not None and row.existing_class != row.storage_class
        for row in rows
    )
    if conflicts:
        changed = 0
    elif args.apply:
        changed = _apply(args.archive, rows, batch_size=args.batch_size)
    else:
        changed = sum(row.existing_class is None for row in rows)
    payload = _report(
        args.archive,
        rows,
        applied=args.apply and not conflicts,
        changed_count=changed,
        mismatch_count=conflicts,
    )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 1 if conflicts else 0


if __name__ == "__main__":
    raise SystemExit(main())
