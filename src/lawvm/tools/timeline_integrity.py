"""Compatibility shim — canonical owner is :mod:`lawvm.timeline_integrity`."""

from lawvm.timeline_integrity import (
    DISJOINT_INSERT_KIND,
    FAILED_OPERATION_KIND,
    OCCUPANCY_VIOLATION_KIND,
    WINDOW_UNMATERIALIZED_CODE,
    TimelineBreak,
    attach_effective_dates,
    break_governs_as_of,
    break_matches_section,
    sorted_breaks,
    timeline_breaks_from_findings,
)

__all__ = [
    "DISJOINT_INSERT_KIND",
    "FAILED_OPERATION_KIND",
    "OCCUPANCY_VIOLATION_KIND",
    "WINDOW_UNMATERIALIZED_CODE",
    "TimelineBreak",
    "attach_effective_dates",
    "break_governs_as_of",
    "break_matches_section",
    "sorted_breaks",
    "timeline_breaks_from_findings",
]
