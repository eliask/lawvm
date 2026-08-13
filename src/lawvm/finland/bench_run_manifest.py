"""Typed per-unit disposition rows for a Finland benchmark run."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path

from lawvm.core.bench_contract import BenchStatus
from lawvm.contracts import WireValue, to_wire_jsonable


FINLAND_BENCH_RUN_MANIFEST_SCHEMA = "lawvm.finland_bench_manifest.v2"
FINLAND_BENCH_RUN_MANIFEST_RULE_ID = "fi.bench.run_manifest.v2"


@dataclass(frozen=True, slots=True)
class FinlandBenchRunDisposition:
    """One attempted corpus unit and its non-authoritative bench disposition."""

    unit_id: str
    amendment_count: int
    bench_status: BenchStatus
    raw_status: str
    structural_similarity: float | None
    text_similarity: float | None
    elapsed_seconds: float
    replay_elapsed_seconds: float | None = None
    commensurability_status: str = "UNJOINED"
    commensurability_proof_id: str = ""

    def __post_init__(self) -> None:
        if type(self.unit_id) is not str or not self.unit_id.strip():
            raise ValueError("unit_id must be non-empty text")
        if type(self.amendment_count) is not int or self.amendment_count < 0:
            raise ValueError("amendment_count must be a non-negative integer")
        if type(self.bench_status) is not BenchStatus:
            raise TypeError("bench_status must be BenchStatus")
        if type(self.raw_status) is not str or not self.raw_status.strip():
            raise ValueError("raw_status must be non-empty text")
        for field_name in ("structural_similarity", "text_similarity"):
            value = getattr(self, field_name)
            if value is not None and not 0.0 <= value <= 1.0:
                raise ValueError(f"{field_name} must be in [0, 1] or None")
        if self.elapsed_seconds < 0:
            raise ValueError("elapsed_seconds must be non-negative")
        if self.replay_elapsed_seconds is not None and self.replay_elapsed_seconds < 0:
            raise ValueError("replay_elapsed_seconds must be non-negative")
        for field_name in ("commensurability_status", "commensurability_proof_id"):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be text")
        if not self.commensurability_status.strip():
            raise ValueError("commensurability_status must be non-empty")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "unit_id": self.unit_id,
                "amendment_count": self.amendment_count,
                "bench_status": self.bench_status.value,
                "raw_status": self.raw_status,
                "structural_similarity": self.structural_similarity,
                "text_similarity": self.text_similarity,
                "elapsed_seconds": self.elapsed_seconds,
                "replay_elapsed_seconds": self.replay_elapsed_seconds,
                "commensurability_status": self.commensurability_status,
                "commensurability_proof_id": self.commensurability_proof_id,
            },
            path="FinlandBenchRunDisposition",
        )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _source_archive_fingerprint(path: Path) -> str:
    """Return a bounded archive identity without hashing a multi-GB database.

    The Finlex farchive is itself a content-addressed store and can exceed
    several GiB.  A full-byte hash on every benchmark run would turn the
    manifest into a new heavy phase.  The canonical lightweight fingerprint
    is the archive size plus nanosecond mtime, matching the projection
    freshness contract; the algorithm is named in the value so it cannot be
    mistaken for a content digest.
    """

    if not path.exists():
        return ""
    stat = path.stat()
    payload = f"{stat.st_size}:{stat.st_mtime_ns}".encode("ascii")
    return "size_mtime_ns:sha256:" + hashlib.sha256(payload).hexdigest()[:24]


@dataclass(frozen=True, slots=True)
class FinlandBenchRunManifest:
    """Typed identity and complete disposition account for one saved run."""

    label: str
    timestamp: str
    mode: str
    language: str
    corpus_path: str
    selection_as_of: str
    corpus_sha256: str
    lock_sha256: str
    source_archive_path: str
    source_archive_fingerprint: str
    dispositions: tuple[FinlandBenchRunDisposition, ...]

    def __post_init__(self) -> None:
        for field_name in (
            "label",
            "timestamp",
            "mode",
            "language",
            "corpus_path",
            "selection_as_of",
        ):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be text")
            if not getattr(self, field_name).strip():
                raise ValueError(f"{field_name} must be non-empty")
        if self.language not in {"fi", "sv"}:
            raise ValueError("language must be fi or sv")
        if type(self.corpus_sha256) is not str or type(self.lock_sha256) is not str:
            raise TypeError("manifest digests must be text")
        for field_name in ("source_archive_path", "source_archive_fingerprint"):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be text")
        if type(self.dispositions) is not tuple or any(
            type(row) is not FinlandBenchRunDisposition for row in self.dispositions
        ):
            raise TypeError("dispositions must be a tuple of typed rows")
        unit_ids = [row.unit_id for row in self.dispositions]
        if len(unit_ids) != len(set(unit_ids)):
            raise ValueError("benchmark manifest contains duplicate unit IDs")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "schema": FINLAND_BENCH_RUN_MANIFEST_SCHEMA,
                "rule_id": FINLAND_BENCH_RUN_MANIFEST_RULE_ID,
                "label": self.label,
                "timestamp": self.timestamp,
                "mode": self.mode,
                "language": self.language,
                "corpus_path": self.corpus_path,
                "selection_as_of": self.selection_as_of,
                "corpus_sha256": self.corpus_sha256,
                "lock_sha256": self.lock_sha256,
                "source_archive_path": self.source_archive_path,
                "source_archive_fingerprint": self.source_archive_fingerprint,
                "unit_count": len(self.dispositions),
                "dispositions": [row.to_dict() for row in self.dispositions],
            },
            path="FinlandBenchRunManifest",
        )


def _wire_mapping(value: object, *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if type(encoded) is not dict:
        raise TypeError(f"{path} must encode to a mapping")
    return encoded


def build_finland_bench_run_manifest(
    *,
    label: str,
    timestamp: str,
    mode: str,
    language: str,
    corpus_path: str,
    selection_as_of: str,
    source_archive_path: str,
    lock_path: str,
    dispositions: tuple[FinlandBenchRunDisposition, ...],
) -> FinlandBenchRunManifest:
    """Build a manifest while preserving explicit missing-file evidence."""

    corpus = Path(corpus_path)
    lock = Path(lock_path)
    archive = Path(source_archive_path)
    return FinlandBenchRunManifest(
        label=label,
        timestamp=timestamp,
        mode=mode,
        language=language,
        corpus_path=corpus_path,
        selection_as_of=selection_as_of,
        corpus_sha256=_sha256_file(corpus) if corpus.is_file() else "",
        lock_sha256=_sha256_file(lock) if lock.is_file() else "",
        source_archive_path=(str(archive.resolve()) if archive.exists() else source_archive_path),
        source_archive_fingerprint=_source_archive_fingerprint(archive),
        dispositions=dispositions,
    )


__all__ = (
    "FINLAND_BENCH_RUN_MANIFEST_RULE_ID",
    "FINLAND_BENCH_RUN_MANIFEST_SCHEMA",
    "FinlandBenchRunDisposition",
    "FinlandBenchRunManifest",
    "build_finland_bench_run_manifest",
)
