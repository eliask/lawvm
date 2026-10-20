"""Focused UK effect_text_fragment_lowering typed-until-nest pins."""

from lawvm.core.ir import LegalAddress
from lawvm.core.target_resolution import TARGET_RECOVERED, TargetResolutionCoverage
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.effect_text_fragment_lowering import (
    _uk_effect_source_carried_child_text_target_resolution_coverage,
)


def test_uk_effect_source_carried_child_text_target_resolution_stays_typed_until_nest() -> None:
    target = LegalAddress(path=(("section", "1"), ("subsection", "2")))
    refined = LegalAddress(
        path=(("section", "1"), ("subsection", "2"), ("paragraph", "a"))
    )
    target_ref = "s. 1(2)"

    typed = _uk_effect_source_carried_child_text_target_resolution_coverage(
        target_ref=target_ref,
        target=target,
        refined=refined,
        child_kind="paragraph",
        child_label="a",
        leaf_kind="subsection",
        source_rule_id="uk_source_carried_child_text",
    )
    assert type(typed) is TargetResolutionCoverage

    expected_wire = typed.to_diagnostic_detail()
    nest = {
        "target_ref": target_ref,
        "original_target": legal_address_identity_token(target),
        "refined_target": legal_address_identity_token(refined),
        "target_resolution": typed.to_diagnostic_detail(),
    }
    assert nest["target_resolution"] == expected_wire
    assert nest["target_resolution"]["target_resolution_status"] == TARGET_RECOVERED
    assert nest["target_resolution"]["selected_target"] == legal_address_identity_token(
        refined
    )
    assert nest["target_resolution"]["scope_confidence"] == "inferred_from_payload"
