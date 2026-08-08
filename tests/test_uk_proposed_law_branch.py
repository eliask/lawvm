from __future__ import annotations

import json
import types
from typing import Any, Mapping, cast

import pytest

from lawvm.core.branch_authority import PROPOSAL_AUTHORITY
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.tools import cli
from lawvm.tools.uk_branch_import import build_uk_branch_import_payload
from lawvm.tools.uk_branch_demo import build_uk_branch_demo_payload, main
from lawvm.uk_legislation.proposed_law_branch import (
    UKProposedLawOperationSpec,
    build_uk_proposed_law_branch_payload,
    build_uk_proposed_law_branch_payload_from_dict,
)


def _object_dict(value: object) -> dict[str, Any]:
    assert isinstance(value, dict)
    return cast(dict[str, Any], value)


def _dict_sequence(value: object) -> tuple[dict[str, Any], ...]:
    assert isinstance(value, (list, tuple))
    return tuple(_object_dict(item) for item in value)


def _field(row: Mapping[str, object], key: str) -> object:
    return row[key]


def _structured_operation(**overrides: object) -> dict[str, object]:
    operation: dict[str, object] = {
        "operation_id": "uk-structured-op-1",
        "source_unit_id": "clause:4",
        "target_statute_id": "ukpga/1978/30",
        "target_path": [["section", "4"]],
        "action": "replace",
        "proposed_node": {
            "kind": "section",
            "label": "4",
            "text": "Structured proposed section text.",
        },
        "current_text": "Current section text.",
        "proposed_text": "Structured proposed section text.",
    }
    operation.update(overrides)
    return operation


def _structured_payload(operation: dict[str, object]) -> dict[str, object]:
    return {
        "source_artifact_id": "uk/bill/2026/structured-bill",
        "title": "Structured Bill",
        "introduced_date": "2026-02-01",
        "operations": [operation],
    }


def test_uk_proposed_law_branch_payload_is_graph_only_and_non_enacted() -> None:
    payload = build_uk_proposed_law_branch_payload(
        source_artifact_id="uk/bill/2026/test-bill",
        title="Test Bill",
        specs=(
            UKProposedLawOperationSpec(
                operation_id="uk-test-proposal-op-1",
                source_unit_id="clause:2",
                target_statute_id="ukpga/1978/30",
                target=LegalAddress(path=(("section", "2"),)),
                action=StructuralAction.INSERT,
                proposed_node=IRNode(kind=IRNodeKind.SECTION, label="2", text="Proposed section."),
                current_text="Current text.",
                proposed_text="Proposed section.",
            ),
        ),
    )

    exported = payload.to_dict()
    assert exported["default_enacted_operation_ids"] == ()
    assert exported["branch_operation_ids"] == ("uk-test-proposal-op-1",)
    assert exported["branch_overlay_operation_ids"] == ("uk-test-proposal-op-1",)
    assert payload.branch.authority_layer == PROPOSAL_AUTHORITY
    assert payload.branch_edges[0].edge_kind == "would_insert"
    assert payload.branch_edges[0].source_unit_id == "clause:2"
    assert payload.branch_edges[0].target_statute_id == "ukpga/1978/30"
    assert payload.lifecycle_events[0].event_kind == "introduced"

    row = payload.impact_projection.rows[0]
    assert row.current_text == "Current text."
    assert row.branch_text == "Proposed section."
    graph_counts = _object_dict(exported["graph_counts"])
    assert graph_counts["branches"] == 1
    assert graph_counts["branch_edges"] == 1
    assert graph_counts["branch_lifecycle_events"] == 1


def test_uk_proposed_law_branch_payload_can_record_failed_lifecycle() -> None:
    payload = build_uk_proposed_law_branch_payload(
        source_artifact_id="uk/bill/2026/failed-bill",
        title="Failed Bill",
        legal_status="failed",
        failed_event_id="uk-failed-bill:event:failed",
        failed_date="2026-04-01",
        specs=(
            UKProposedLawOperationSpec(
                operation_id="uk-failed-proposal-op-1",
                source_unit_id="clause:3",
                target_statute_id="ukpga/1978/30",
                target=LegalAddress(path=(("section", "3"),)),
                action=StructuralAction.REPEAL,
            ),
        ),
    )

    assert payload.branch.legal_status == "failed"
    assert payload.branch.terminated_by == "uk-failed-bill:event:failed"
    assert [event.event_kind for event in payload.lifecycle_events] == ["introduced", "failed"]


def test_uk_proposed_law_branch_payload_rejects_empty_spec_list() -> None:
    with pytest.raises(ValueError, match="at least one proposed-law operation spec"):
        build_uk_proposed_law_branch_payload(
            source_artifact_id="uk/bill/2026/empty",
            title="Empty Bill",
            specs=(),
        )


def test_uk_proposed_law_branch_payload_imports_structured_claim_dict() -> None:
    payload = build_uk_proposed_law_branch_payload_from_dict(
        _structured_payload(_structured_operation())
    )

    exported = payload.to_dict()
    assert exported["default_enacted_operation_ids"] == ()
    assert exported["branch_operation_ids"] == ("uk-structured-op-1",)
    assert _dict_sequence(exported["branch_edges"])[0]["edge_kind"] == "would_replace"
    impact_projection = _object_dict(exported["impact_projection"])
    assert _dict_sequence(impact_projection["rows"])[0]["branch_text"] == "Structured proposed section text."


def test_uk_proposed_law_import_preserves_root_and_duplicate_ordinal() -> None:
    operation = _structured_operation(
        target_path=[["section", "1"]],
        target_root="supplements",
        target_ordinals=[[0, 2]],
        current_text="Current duplicate schedule section.",
        proposed_text="Proposed duplicate schedule section.",
    )

    payload = build_uk_proposed_law_branch_payload_from_dict(
        _structured_payload(operation)
    )

    target = payload.operations[0].target
    assert target.root == "supplements"
    assert target.ordinals == ((0, 2),)
    assert payload.branch_edges[0].target_address == (
        "@supplements section:1[ordinals:0=2]"
    )
    row = payload.impact_projection.rows[0]
    assert row.target_address == payload.branch_edges[0].target_address
    assert row.current_text == "Current duplicate schedule section."
    assert row.branch_text == "Proposed duplicate schedule section."


def test_uk_proposed_law_branch_projection_keeps_duplicate_targets_distinct() -> None:
    def spec(ordinal: int) -> UKProposedLawOperationSpec:
        return UKProposedLawOperationSpec(
            operation_id=f"uk-duplicate-op-{ordinal}",
            source_unit_id=f"clause:{ordinal}",
            target_statute_id="ukpga/1978/30",
            target=LegalAddress(
                path=(("section", "1"),),
                root="supplements",
                ordinals=((0, ordinal),),
            ),
            action=StructuralAction.REPLACE,
            current_text=f"Current occurrence {ordinal}.",
            proposed_text=f"Proposed occurrence {ordinal}.",
        )

    payload = build_uk_proposed_law_branch_payload(
        source_artifact_id="uk/bill/2026/duplicate-targets",
        title="Duplicate target proposal",
        specs=(spec(1), spec(2)),
    )

    assert [edge.target_address for edge in payload.branch_edges] == [
        "@supplements section:1[ordinals:0=1]",
        "@supplements section:1[ordinals:0=2]",
    ]
    assert [(row.current_text, row.branch_text) for row in payload.impact_projection.rows] == [
        ("Current occurrence 1.", "Proposed occurrence 1."),
        ("Current occurrence 2.", "Proposed occurrence 2."),
    ]


@pytest.mark.parametrize(
    ("operation", "message"),
    [
        ({"target_path": [[1, "4"]]}, "target_path pair members"),
        ({"target_path": [["section", 4]]}, "target_path pair members"),
        ({"target_root": 1}, "target_root must be a non-empty string"),
        ({"target_ordinals": [[0, "2"]]}, "target_ordinals pair members"),
        ({"target_ordinals": [[False, 2]]}, "target_ordinals pair members"),
        ({"current_text": {"text": "not a string"}}, "current_text must be a string"),
        (
            {"proposed_node": {"kind": "section", "label": 4}},
            "label must be a string",
        ),
        ({"proposed_node": {}}, "kind must be a non-empty string"),
        ({"proposed_node": False}, "proposed_node must be an object"),
    ],
)
def test_uk_proposed_law_import_rejects_coercive_structured_carriers(
    operation: dict[str, object], message: str
) -> None:
    row = _structured_operation(**operation)

    with pytest.raises(ValueError, match=message):
        build_uk_proposed_law_branch_payload_from_dict(_structured_payload(row))


def test_uk_branch_import_tool_reads_structured_json(tmp_path) -> None:
    path = tmp_path / "proposal.json"
    path.write_text(
        json.dumps(
            {
                "source_artifact_id": "uk/bill/2026/imported-bill",
                "title": "Imported Bill",
                "operations": [
                    {
                        "operation_id": "uk-imported-op-1",
                        "source_unit_id": "clause:5",
                        "target_statute_id": "ukpga/1978/30",
                        "target_path": [["section", "5"]],
                        "action": "insert",
                        "proposed_node": {
                            "kind": "section",
                            "label": "5",
                            "text": "Imported proposed text.",
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    payload = build_uk_branch_import_payload(str(path))

    assert payload["default_enacted_operation_ids"] == ()
    assert _dict_sequence(_field(payload, "branch_edges"))[0]["source_unit_id"] == "clause:5"
    assert _object_dict(_field(payload, "graph_counts"))["branch_edges"] == 1


def test_uk_branch_demo_payload_uses_uk_ids_and_proposal_layer() -> None:
    payload = build_uk_branch_demo_payload()

    branch = _object_dict(payload["branch"])
    assert branch["branch_id"] == "proposal:uk:uk-bill-2026-example-bill"
    assert branch["authority_layer"] == "proposal"
    assert _dict_sequence(payload["branch_edges"])[0]["target_statute_id"] == "ukpga/1978/30"
    impact_projection = _object_dict(payload["impact_projection"])
    assert _dict_sequence(impact_projection["rows"])[0]["source_unit_id"] == "clause:1"


def test_uk_branch_demo_main_outputs_json(capsys) -> None:
    main(types.SimpleNamespace(pretty=False))

    data = json.loads(capsys.readouterr().out)
    assert data["branch"]["authority_layer"] == "proposal"
    assert data["default_enacted_operation_ids"] == []


def test_uk_branch_demo_cli_parser_accepts_pretty_flag() -> None:
    parser = cli._build_parser()

    args = parser.parse_args(["uk-branch-demo", "--pretty"])

    assert args.command == "uk-branch-demo"
    assert args.pretty is True


def test_uk_branch_import_cli_parser_accepts_input_and_pretty_flag() -> None:
    parser = cli._build_parser()

    args = parser.parse_args(["uk-branch-import", "proposal.json", "--pretty"])

    assert args.command == "uk-branch-import"
    assert args.input == "proposal.json"
    assert args.pretty is True
