"""Typed per-unit disposition rows for a Finland benchmark run."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from lawvm.core.bench_contract import BenchStatus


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

    def to_dict(self) -> dict[str, Any]:
        return {
            "unit_id": self.unit_id,
            "amendment_count": self.amendment_count,
            "bench_status": self.bench_status.value,
            "raw_status": self.raw_status,
            "structural_similarity": self.structural_similarity,
            "text_similarity": self.text_similarity,
            "elapsed_seconds": self.elapsed_seconds,
            "replay_elapsed_seconds": self.replay_elapsed_seconds,
        }


__all__ = ("FinlandBenchRunDisposition",)
