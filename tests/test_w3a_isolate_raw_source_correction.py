"""StrictProfile isolation for W3A selected-source consume (P6)."""

import pytest

from lawvm.core.compile_result import StrictProfile
from lawvm.finland.compiler_source_selection.consume_selected_input import (
    isolate_raw_source_correction_disposition,
)


def test_isolate_raw_source_correction_disposition_rejects_none() -> None:
    from typing import cast

    with pytest.raises(TypeError, match="StrictProfile"):
        isolate_raw_source_correction_disposition(cast(StrictProfile, None))


def test_isolate_preserves_policy_fields_and_disables_source_correction() -> None:
    base = StrictProfile(
        name="w3a_test_profile",
        requires_explicit_effective_date=True,
        allows_word_substitution=True,
        allows_source_correction_rules=True,
    )
    isolated = isolate_raw_source_correction_disposition(base)
    assert isolated.requires_explicit_effective_date is True
    assert isolated.allows_word_substitution is True
    assert isolated.allows_source_correction_rules is False
    assert isolated.name == "w3a_test_profile+w3a_raw_selected_source_v0"


def test_isolate_same_name_different_settings_yield_distinct_fingerprints() -> None:
    shared_name = "shared_label_v0"
    a = StrictProfile(
        name=shared_name,
        requires_explicit_effective_date=False,
        allows_source_correction_rules=True,
    )
    b = StrictProfile(
        name=shared_name,
        requires_explicit_effective_date=True,
        allows_source_correction_rules=True,
    )
    fp_a = isolate_raw_source_correction_disposition(a).fingerprint_payload()
    fp_b = isolate_raw_source_correction_disposition(b).fingerprint_payload()
    assert fp_a != fp_b
    assert fp_a["allows_source_correction_rules"] is False
    assert fp_b["allows_source_correction_rules"] is False
