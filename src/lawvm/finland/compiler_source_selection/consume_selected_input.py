"""Correction-isolation utility for selected compiler-source consumption (W3A).

The demonstration PAC acquire helpers were deleted in the C1 process cutover.
Bound process injects verified handoff bytes into ProcessAcquisitionContext
directly. This module retains only the non-None StrictProfile isolation used
by that owner.
"""

from dataclasses import replace

from lawvm.core.compile_result import StrictProfile


def isolate_raw_source_correction_disposition(profile: StrictProfile) -> StrictProfile:
    """Keep caller policy; force raw selected bytes retained for first cutover."""
    if profile is None:
        raise TypeError("isolate_raw_source_correction_disposition requires StrictProfile")
    return replace(
        profile,
        name=f"{profile.name}+w3a_raw_selected_source_v0",
        allows_source_correction_rules=False,
    )
