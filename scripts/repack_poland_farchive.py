#!/usr/bin/env python3
"""Train format-specific zstd dictionaries and safely repack Poland blobs.

This is compression maintenance only.  It does not alter locators, spans,
digests, source metadata, or replay authority.  Each class is trained and
repacked in bounded batches; a WAL checkpoint follows every batch so a large
PDF lane cannot create an unbounded SQLite WAL.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from farchive import CompressionPolicy, Farchive

from lawvm.poland.storage import PLStorageClass


DEFAULT_ARCHIVE = Path("data/poland.farchive")
DEFAULT_CLASSES = (
    PLStorageClass.JSON.value,
    PLStorageClass.HTML.value,
    PLStorageClass.PDF.value,
    PLStorageClass.ZIP.value,
    PLStorageClass.TEXT.value,
)


def _checkpoint(archive: Farchive) -> tuple[int, int, int]:
    row = archive._conn.execute("pragma wal_checkpoint(truncate)").fetchone()
    return tuple(row) if row is not None else (0, 0, 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument("--sample-size", type=int, default=500)
    parser.add_argument("--batch-size", type=int, default=250)
    parser.add_argument("--storage-class", action="append", dest="storage_classes")
    parser.add_argument("--report", type=Path, default=Path(".tmp/poland_repack_20260813.json"))
    args = parser.parse_args()
    if args.sample_size < 10:
        parser.error("--sample-size must be at least 10")
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    classes = tuple(args.storage_classes or DEFAULT_CLASSES)
    policy = CompressionPolicy(
        auto_train_thresholds={},
        dict_target_sizes={"pdf": 64 * 1024, "html": 112 * 1024, "json": 112 * 1024, "zip": 64 * 1024, "text": 112 * 1024},
        compression_level=3,
    )
    report: dict[str, object] = {
        "schema": "lawvm.poland.repack.v1",
        "archive": str(args.archive),
        "sample_size": args.sample_size,
        "batch_size": args.batch_size,
        "storage_classes": classes,
        "replay_authorized": False,
        "classes": {},
    }
    with Farchive(args.archive, compression=policy) as archive:
        for storage_class in classes:
            started = time.monotonic()
            dict_id = archive._get_latest_dict_id(storage_class)
            trained = False
            if dict_id is None:
                dict_id = archive.train_dict(storage_class=storage_class, sample_size=args.sample_size)
                trained = True
            repacked = 0
            bytes_saved = 0
            calls = 0
            while True:
                stats = archive.repack(
                    dict_id=dict_id,
                    storage_class=storage_class,
                    batch_size=args.batch_size,
                )
                calls += 1
                repacked += stats.blobs_repacked
                bytes_saved += stats.bytes_saved
                checkpoint = _checkpoint(archive)
                if stats.blobs_repacked == 0:
                    break
                if checkpoint[0] != 0:
                    raise RuntimeError(
                        f"WAL checkpoint busy after {storage_class} batch: {checkpoint}"
                    )
            report["classes"][storage_class] = {
                "dict_id": dict_id,
                "trained": trained,
                "repack_calls": calls,
                "blobs_repacked": repacked,
                "bytes_saved": bytes_saved,
                "seconds": round(time.monotonic() - started, 3),
            }
            print(storage_class, report["classes"][storage_class], flush=True)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
