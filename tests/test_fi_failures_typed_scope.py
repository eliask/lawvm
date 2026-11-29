"""`lawvm failures` reads verb and descendant scope from typed FailedOp fields.

The rendered ``description`` is display text.  These tests give the
description and the typed fields different values, so a consumer that still
re-parsed the description would produce a different observable result.
"""

import json
from types import SimpleNamespace
from typing import Any, cast

import pytest

from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.ops import FailedOp, OpType
from lawvm.tools import failures


def _failure(**overrides: Any) -> FailedOp:
    fields: dict[str, Any] = {
        "amendment_id": "2024/2",
        "description": "REPLACE 3 § 1 mom 3 a kohta",
        "action_type": OpType.REPLACE,
        "reason": "no deterministic path",
        "reason_code": "no_deterministic_path",
        "target_section": "3",
        "target_unit_kind": "section",
        "target_subsection": "1",
        "target_item": "3 a",
        "target_statute_id": "2024/1",
    }
    fields.update(overrides)
    return FailedOp(**fields)


def _master_with_items(*labels: str) -> Any:
    paragraphs = [SimpleNamespace(kind=IRNodeKind.PARAGRAPH, label=label) for label in labels]
    subsection = SimpleNamespace(kind=IRNodeKind.SUBSECTION, children=paragraphs)
    return SimpleNamespace(find_section=lambda section, chapter=None: SimpleNamespace(children=[subsection]))


def test_spaced_item_label_round_trips_into_the_pathology_key() -> None:
    # The description regex split "3 a kohta" into item "a"; the typed label
    # keeps "3 a", which is the label the source pathology was keyed with.
    failure = _failure()
    master = SimpleNamespace(find_section=lambda section, chapter=None: SimpleNamespace(children=[]))

    assert failures._failure_target_label(failure) == "3 § 1 mom 3 a kohta"
    assert (
        failures._categorize_failure(
            failure,
            cast(Any, master),
            {("2024/2", "ITEM_TARGET_STRUCTURE_ABSENT", "3 § 1 mom 3 a kohta")},
        )
        == "source_pathology:ITEM_TARGET_STRUCTURE_ABSENT"
    )


def test_spaced_item_label_is_found_in_the_final_tree() -> None:
    probe = failures._materialization_probe_for_failure(_failure(), _master_with_items("3 a"))

    assert probe.probe_status == "target_item_present"
    assert probe.target_present is True


def test_scope_comes_from_typed_fields_not_description() -> None:
    # Description names a different momentti and kohta; the typed scope wins.
    failure = _failure(description="REPLACE 3 § 9 mom 9 kohta", target_item="2")

    got = failures._categorize_failure(failure, _master_with_items("1"))

    assert got == "kohta_label_gap(max=1,want=2)"


def test_section_level_failure_ignores_mom_text_in_description() -> None:
    failure = _failure(description="REPLACE 3 § 2 mom", target_subsection=None, target_item=None)

    probe = failures._materialization_probe_for_failure(failure, _master_with_items())

    assert probe.probe_status == "target_section_present"


def test_lettered_subsection_label_is_its_own_category() -> None:
    failure = _failure(description="REPLACE 3 §", target_subsection="3a", target_item=None)
    master = _master_with_items("1")

    assert failures._categorize_failure(failure, master) == "mom_label_not_ordinal(label=3a)"
    probe = failures._materialization_probe_for_failure(failure, master)
    assert probe.probe_status == "target_subsection_label_not_ordinal"
    assert probe.target_present is False


def test_renumber_category_reads_typed_verb() -> None:
    master = _master_with_items("1")
    renumber = _failure(description="REPLACE 3 §", action_type=OpType.RENUMBER)
    replace = _failure(description="RENUMBER 3 §", action_type=OpType.REPLACE, target_item="1")

    assert failures._categorize_failure(renumber, master) == "renumber"
    assert failures._categorize_failure(replace, master) == "kohta_amend_extract_fail"


def test_reason_text_without_code_is_not_categorized() -> None:
    failure = _failure(reason="master §3 not found", reason_code="")

    assert failures._failure_reason_category(failure) is None


def test_summary_groups_by_typed_target_shape(capsys: pytest.CaptureFixture[str]) -> None:
    rows = [
        _failure(target_chapter="2"),
        _failure(target_chapter="4", target_subsection="2", target_item="7"),
        _failure(description="item shift 3 § 1 mom 1→2", action_type=None, target_item=None),
    ]

    failures._print_summary(rows, pattern=None, top=5)

    out = capsys.readouterr().out
    assert "=== Target shapes (top 5) ===" in out
    assert "    2  REPLACE X luku X § X mom X kohta" in out
    assert "    1  (no operation) X § X mom" in out


def test_failure_cache_round_trips_typed_scope(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    cache_path = tmp_path / "failures_demo.json"
    monkeypatch.setattr(failures, "_cache_path", lambda _label: cache_path)
    original = [_failure(action_type=OpType.RENUMBER), _failure(action_type=None)]

    failures._save_failure_cache("demo", original)
    loaded = failures._load_failure_cache("demo")

    assert loaded == original
    assert json.loads(cache_path.read_text())[0]["action_type"] == "RENUMBER"


def test_failure_cache_without_action_type_fails_loud(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    cache_path = tmp_path / "failures_demo.json"
    monkeypatch.setattr(failures, "_cache_path", lambda _label: cache_path)
    cache_path.write_text(
        json.dumps(
            [
                {
                    "amendment_id": "2024/1",
                    "description": "REPEAL 3 §",
                    "reason": "missing target",
                    "target_unit_kind": "section",
                    "target_section": "3",
                }
            ]
        )
    )

    with pytest.raises(ValueError, match="action_type"):
        failures._load_failure_cache("demo")


def test_failed_op_rejects_empty_verb() -> None:
    with pytest.raises(ValueError, match="action_type"):
        _failure(action_type="")
