"""Correction-isolation utility for selected compiler-source consumption.

Bound process injects verified handoff bytes into ProcessAcquisitionContext
directly. This module retains only the non-None StrictProfile isolation used
by that owner (raw selected bytes; no source-correction disposition).
"""

from dataclasses import replace

from lawvm.core.compile_result import StrictProfile


def isolate_raw_source_correction_disposition(profile: StrictProfile) -> StrictProfile:
    """Keep caller policy; force raw selected bytes retained for the handoff."""
    if profile is None:
        raise TypeError("isolate_raw_source_correction_disposition requires StrictProfile")
    return replace(
        profile,
        name=f"{profile.name}+raw_selected_source_v0",
        allows_source_correction_rules=False,
    )
