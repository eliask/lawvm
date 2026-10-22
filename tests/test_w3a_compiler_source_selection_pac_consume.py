"""Retired demonstration PAC-consume scaffold pins (W3A C1 M1).

The acquire helpers ``process_acquisition_context_from_selected_input`` and
``consume_selected_compiler_source_input`` were deleted in the process WAIST #1
cutover. Positive consume and hostile pins now live on the public process path
in ``tests/test_w3a_compiler_source_selection_process_handoff.py``. This module
keeps only the surviving correction-isolation utility contract.
"""

from lawvm.core.compile_result import StrictProfile
from lawvm.finland.compiler_source_selection import (
    isolate_raw_source_correction_disposition,
)


def test_demo_pac_consume_helpers_removed_from_package() -> None:
    import lawvm.finland.compiler_source_selection as pkg

    assert not hasattr(pkg, "consume_selected_compiler_source_input")
    assert not hasattr(pkg, "process_acquisition_context_from_selected_input")
    assert not hasattr(pkg, "SelectedCompilerSourceConsumeResult")
    assert not hasattr(pkg, "check_selected_compiler_source_consume")


def test_isolate_utility_survives_for_process_owner() -> None:
    profile = StrictProfile(
        name="pac_consume_residual",
        allows_source_correction_rules=True,
    )
    isolated = isolate_raw_source_correction_disposition(profile)
    assert isolated.allows_source_correction_rules is False
    assert isolated.name.endswith("+w3a_raw_selected_source_v0")
