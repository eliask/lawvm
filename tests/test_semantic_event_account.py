from dataclasses import replace

import pytest
from typing import Any, cast

from lawvm.core.semantic_event_account import account_semantic_event
from lawvm.semantic.model import SemanticDiffEvent, SemanticPath

def _event(**overrides: object) -> SemanticDiffEvent:
    fields: dict[str, Any] = {
        "kind": "wording_text_changed",
        "semantic_path": SemanticPath.from_tokens(("section:1", "subsection:1")),
        "match_basis": "exact_label",
        "unit_kind": "subsection",
        "unit_label": "1",
        "facet_kind": "wording",
        "left_text": "1. Vanha sanamuoto",
        "right_text": "Vanha sanamuoto",
    }
    fields.update(overrides)
    return SemanticDiffEvent(**fields)  # type: ignore[arg-type]


def test_finlex_event_accounts_for_its_printed_ordinal() -> None:
    from lawvm.finland.ctsf_fi_rules import FinlexSemanticEventAccount

    literal = account_semantic_event(_event())
    assert literal.left_ctsf_text == "1. Vanha sanamuoto"
    assert literal.ctsf_edit_mass == 3
    account = FinlexSemanticEventAccount.from_event(_event())
    assert account.rule_id != literal.rule_id
    with pytest.raises(ValueError, match="canonical CTSF witness"):
        replace(account, left_ctsf_text="forged")

    assert account.raw_edit_mass > 0
    assert account.ctsf_edit_mass == 0
    assert account.ctsf_equal is True
    assert account.semantic_path.to_tokens() == ["section:1", "subsection:1"]
    assert account.replay_authorized is False


def test_heading_lane_comes_from_typed_event_subject_not_kind_label() -> None:
    # ``kind`` is an evidence label and may be stale or malformed.  The typed
    # unit/facet subject is the only authority for the CTSF normalization lane.
    mislabeled = _event(kind="heading_text_changed")
    assert mislabeled.is_heading is False

    typed_unit = _event(
        kind="wording_text_changed",
        unit_kind="heading",
        facet_kind="",
    )
    assert typed_unit.is_heading is True

    typed_facet = _event(
        kind="wording_text_changed",
        unit_kind="subsection",
        facet_kind="heading",
    )
    assert typed_facet.is_heading is True


def test_serialized_event_mapping_is_decoded_to_typed_account() -> None:
    event = _event()
    account = account_semantic_event(
        SemanticDiffEvent.from_mapping(event.to_dict())
    )

    assert account.to_dict()["event_kind"] == "wording_text_changed"
    assert account.to_dict()["ctsf_edit_mass"] == account.ctsf_edit_mass


def test_serialized_event_mapping_rejects_missing_semantic_path() -> None:
    with pytest.raises(TypeError, match="semantic_path"):
        SemanticDiffEvent.from_mapping(
            {
                "kind": "wording_text_changed",
                "match_basis": "exact_label",
                "unit_kind": "subsection",
            }
        )


def test_shared_event_account_rejects_non_typed_input() -> None:
    with pytest.raises(TypeError, match="SemanticDiffEvent"):
        account_semantic_event(cast(Any, {}))


def test_shared_event_account_rejects_forged_raw_edit_mass() -> None:
    account = account_semantic_event(_event())

    with pytest.raises(ValueError, match="raw_edit_mass"):
        replace(account, raw_edit_mass=account.raw_edit_mass + 1)


def test_shared_event_account_rejects_forged_ctsf_accounting() -> None:
    account = account_semantic_event(_event())

    with pytest.raises(ValueError, match="canonical CTSF witness"):
        replace(account, left_ctsf_text="forged")

    with pytest.raises(ValueError, match="ctsf_equal"):
        replace(account, ctsf_equal=not account.ctsf_equal)

    with pytest.raises(ValueError, match="ctsf_edit_mass"):
        replace(account, ctsf_edit_mass=account.ctsf_edit_mass + 1)


def test_shared_event_account_rejects_another_readers_rule_id() -> None:
    account = account_semantic_event(_event())

    with pytest.raises(TypeError, match="rule_id"):
        replace(account, rule_id="core.semantic_event_account.ctsf.v1")
