"""Finland oracle-check classify result carrier (semantic owner)."""
from dataclasses import dataclass, field
from typing import Any

@dataclass
class ClassifyResult:
    """Return type of _classify_statute.

    Not frozen because section_results items are mutated in-place during
    the classification pass (diagnosis field updated by heuristics).
    """

    sid: str
    error: str | None = None
    title: str = ""
    mode: str = ""
    overall_score: float = 0.0
    section_score: float = 0.0
    section_results: list[dict] = field(default_factory=list)
    source_pathologies: list[dict] = field(default_factory=list)
    html_topology: dict[str, Any] = field(default_factory=dict)
    contingent_effective_sources: list[str] = field(default_factory=list)
    # Fingerprint of the ingestion profile the compared replay ran under.
    ingestion_profile_fingerprint: str = ""
    # Private fields so callers can reuse already-computed objects
    replay_result: Any = field(default=None, repr=False)
    compiled_ops: list = field(default_factory=list, repr=False)
    lo_ops: list = field(default_factory=list, repr=False)
    # Cached per-statute data to avoid redundant calls in build_evidence_bundle
    oracle_version_amendment_id: str = field(default="", repr=False)
    oracle_sections: Any = field(default=None, repr=False)

    @property
    def has_error(self) -> bool:
        return self.error is not None

    def to_dict(self) -> dict[str, Any]:
        """Convert to plain dict for backward-compat with JSON serialization."""
        return {
            "sid": self.sid,
            "title": self.title,
            "mode": self.mode,
            "overall_score": self.overall_score,
            "section_score": self.section_score,
            "section_results": self.section_results,
            "source_pathologies": self.source_pathologies,
            "html_topology": self.html_topology,
            "contingent_effective_sources": self.contingent_effective_sources,
            "ingestion_profile_fingerprint": self.ingestion_profile_fingerprint,
            "error": self.error,
        }
