"""Small, deterministic conservation checks for Poland evidence reports."""

from __future__ import annotations

from dataclasses import dataclass

from lawvm.poland.amendment_census import PLAmendmentCensusReport
from lawvm.poland.census import PLSourceCensusReport


@dataclass(frozen=True, slots=True)
class PLSelfConsistencyReport:
    source_units_accounted: bool
    amendment_units_accounted: bool
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if self.replay_authorized:
            raise ValueError("self-consistency reports cannot authorize replay")

    @property
    def passed(self) -> bool:
        return self.source_units_accounted and self.amendment_units_accounted


def check_poland_self_consistency(
    source: PLSourceCensusReport,
    amendments: PLAmendmentCensusReport,
) -> PLSelfConsistencyReport:
    amendment_units = len(amendments.observations) + len(amendments.residuals)
    return PLSelfConsistencyReport(
        source_units_accounted=(
            source.parsed_detail_locators == source.total_detail_locators
            and len(source.selected_publications) == len(source.rows)
        ),
        amendment_units_accounted=amendment_units == amendments.html_units_scanned,
    )


__all__ = ["PLSelfConsistencyReport", "check_poland_self_consistency"]
