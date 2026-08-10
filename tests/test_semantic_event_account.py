from __future__ import annotations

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


def test_shared_event_account_uses_ctsf_label_elision() -> None:
    account = account_semantic_event(_event())

    assert account.raw_edit_mass > 0
    assert account.ctsf_edit_mass == 0
    assert account.ctsf_equal is True
    assert account.semantic_path.to_tokens() == ["section:1", "subsection:1"]
    assert account.replay_authorized is False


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
        replace(account, ctsf_equal=False)

    with pytest.raises(ValueError, match="ctsf_edit_mass"):
        replace(account, ctsf_edit_mass=account.ctsf_edit_mass + 1)


def test_shared_event_account_rejects_blank_rule_id() -> None:
    account = account_semantic_event(_event())

    with pytest.raises(ValueError, match="rule_id"):
        replace(account, rule_id=" ")
