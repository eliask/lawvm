"""Typed metadata invariants for non-executable frontier work items."""

from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.contracts import WireEncodingError
from lawvm.core import frontier_work_item as frontier_work_item_module
from lawvm.core.frontier_work_item import (
    FrontierWorkItem,
    frontier_work_item_evidence_report,
    frontier_work_item_claim_template,
    frontier_work_item_with_claim_template,
)
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.manual_claims.kind_registry import ClaimKindSpec

def _item(
    *,
    work_item_id: str = "fi-frontier-1",
    candidate_targets: tuple[str, ...] = ("section:2",),
    required_proofs: tuple[str, ...] = ("mutation_boundary_proof",),
    forbidden_shortcuts: tuple[str, ...] = ("manual_claim_as_replay_authorization",),
) -> FrontierWorkItem:
    return FrontierWorkItem(
        work_item_id=work_item_id,
        jurisdiction="fi",
        source_artifact_id="2020/1",
        source_unit_id="section:2",
        owner_phase="typed_elaboration",
        frontier_family="fi_manual_frontier",
        frontier_status="manual_claim_needed",
        required_claim_kind="fi.v1.SPARSE_SLOT_PAYLOAD_RESOLUTION",
        safe_default="block_until_validated_claim_authorizes_replay",
        candidate_targets=candidate_targets,
        required_proofs=required_proofs,
        forbidden_shortcuts=forbidden_shortcuts,
        authorization_status="blocked_manual_claim_required",
    )


def test_frontier_work_item_rejects_untyped_strings() -> None:
    with pytest.raises(TypeError, match="work_item_id.*string"):
        _item(work_item_id=cast(Any, 1))
    with pytest.raises(TypeError, match="safe_default.*string"):
        FrontierWorkItem(
            work_item_id="fi-frontier-1",
            jurisdiction="fi",
            source_artifact_id="2020/1",
            source_unit_id="section:2",
            owner_phase="typed_elaboration",
            frontier_family="fi_manual_frontier",
            frontier_status="manual_claim_needed",
            required_claim_kind="claim",
            safe_default=cast(Any, 1),
            required_proofs=("proof",),
            forbidden_shortcuts=("shortcut",),
            authorization_status="blocked",
        )


def test_frontier_work_item_rejects_untyped_sequences() -> None:
    with pytest.raises(TypeError, match="candidate_targets.*tuple"):
        _item(candidate_targets=cast(Any, ["section:2"]))
    with pytest.raises(TypeError, match="required_proofs.*strings"):
        _item(required_proofs=cast(Any, (1,)))


def test_frontier_work_item_rejects_blank_sequence_entries() -> None:
    with pytest.raises(ValueError, match=r"frontier_work_item\.string_sequence"):
        _item(required_proofs=("  ",))


def test_frontier_work_item_mapping_boundary_normalizes_wire_lists() -> None:
    item = frontier_work_item_with_claim_template(
        {
            "work_item_id": "fi-frontier-1",
            "jurisdiction": "fi",
            "source_artifact_id": "2020/1",
            "source_unit_id": "section:2",
            "owner_phase": "typed_elaboration",
            "frontier_family": "fi_manual_frontier",
            "frontier_status": "manual_claim_needed",
            "required_claim_kind": "fi.v1.SPARSE_SLOT_PAYLOAD_RESOLUTION",
            "safe_default": "block_until_validated_claim_authorizes_replay",
            "candidate_targets": ["section:2"],
            "required_proofs": ["mutation_boundary_proof"],
            "forbidden_shortcuts": ["manual_claim_as_replay_authorization"],
            "executable": False,
            "effect_execution_authorization": False,
            "authorization_status": "blocked_manual_claim_required",
        }
    )

    assert item.candidate_targets == ("section:2",)
    assert item.required_proofs == ("mutation_boundary_proof",)
    assert item.forbidden_shortcuts == ("manual_claim_as_replay_authorization",)


def test_frontier_claim_template_reads_registered_spec_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = ClaimKindSpec(
        claim_kind="fi.v1.TEST_FRONTIER",
        jurisdiction="fi",
        layer="extraction",
        description="test frontier claim",
        target_fields=("section",),
        value_fields=("payload",),
        span_validator=None,
        entailment_validator=None,
        is_semantic_compilation_claim=True,
    )
    monkeypatch.setattr(
        frontier_work_item_module,
        "_registered_claim_kind_spec",
        lambda _claim_kind: spec,
    )

    template = frontier_work_item_claim_template(_item())

    assert template["required_target_fields"] == ["section"]
    assert template["required_value_fields"] == ["payload"]
    assert template["claim_layer"] == "extraction"
    assert template["claim_description"] == "test frontier claim"
    assert template["semantic_compilation_claim"] is True


@pytest.mark.parametrize(
    ("field_name", "field_value", "diagnostic"),
    (
        ("authorization_status", 1, "authorization_status must be a string"),
        ("candidate_operation_family", object(), "candidate_operation_family must be a string"),
        ("candidate_targets", [1], "candidate_targets must contain strings"),
        ("required_proofs", [object()], "required_proofs must contain strings"),
        ("required_proofs", ["  "], r"required_proofs\[0\] must be non-blank"),
        ("forbidden_shortcuts", [2], "forbidden_shortcuts must contain strings"),
    ),
)
def test_frontier_mapping_boundary_rejects_untyped_report_fields(
    field_name: str,
    field_value: Any,
    diagnostic: str,
) -> None:
    row: dict[str, Any] = {
        "work_item_id": "fi-frontier-1",
        "jurisdiction": "fi",
        "source_artifact_id": "2020/1",
        "source_unit_id": "section:2",
        "owner_phase": "typed_elaboration",
        "frontier_family": "fi_manual_frontier",
        "frontier_status": "manual_claim_needed",
        "required_claim_kind": "fi.v1.SPARSE_SLOT_PAYLOAD_RESOLUTION",
        "safe_default": "block_until_validated_claim_authorizes_replay",
        "required_proofs": ["mutation_boundary_proof"],
        "forbidden_shortcuts": ["manual_claim_as_replay_authorization"],
        "authorization_status": "blocked_manual_claim_required",
    }
    row[field_name] = field_value

    with pytest.raises(ValueError, match=diagnostic):
        frontier_work_item_evidence_report(row, jurisdiction="fi")


def test_frontier_work_item_keeps_valid_metadata_typed() -> None:
    item = _item()
    assert item.work_item_id == "fi-frontier-1"
    assert item.candidate_targets == ("section:2",)
    assert item.authorization_status == "blocked_manual_claim_required"


def test_frontier_work_item_rejects_unsupported_wire_detail_values() -> None:
    item = _item()

    with pytest.raises(TypeError, match=r"FrontierWorkItem\.detail\.unsupported"):
        replace(item, detail=cast(Any, {"unsupported": object()})).to_dict()



def test_frontier_work_item_maps_survive_caller_dict_mutation_after_construct() -> None:
    """Witness/detail maps must not alias caller-owned mutable dicts (deep-ownership falsifier)."""
    source_witness: dict[str, object] = {"artifact_id": "2020/1"}
    target_witness: dict[str, object] = {"target": "section:2"}
    compare_witness: dict[str, object] = {"oracle": "missing"}
    suggested_claim_template: dict[str, object] = {"claim_kind": "fi.v1.TEST"}
    detail: dict[str, object] = {"reason": "manual"}
    item = FrontierWorkItem(
        work_item_id="fi-frontier-1",
        jurisdiction="fi",
        source_artifact_id="2020/1",
        source_unit_id="section:2",
        owner_phase="typed_elaboration",
        frontier_family="fi_manual_frontier",
        frontier_status="manual_claim_needed",
        required_claim_kind="fi.v1.SPARSE_SLOT_PAYLOAD_RESOLUTION",
        safe_default="block_until_validated_claim_authorizes_replay",
        source_witness=cast(Any, source_witness),
        target_witness=cast(Any, target_witness),
        compare_witness=cast(Any, compare_witness),
        suggested_claim_template=cast(Any, suggested_claim_template),
        detail=cast(Any, detail),
        required_proofs=("mutation_boundary_proof",),
        forbidden_shortcuts=("manual_claim_as_replay_authorization",),
        authorization_status="blocked_manual_claim_required",
    )
    expected_source = dict(item.source_witness)
    expected_target = dict(item.target_witness)
    expected_compare = dict(item.compare_witness)
    expected_template = dict(item.suggested_claim_template)
    expected_detail = dict(item.detail)
    source_witness["artifact_id"] = "mutated"
    source_witness["injected"] = True
    target_witness["target"] = "mutated"
    compare_witness["oracle"] = "mutated"
    suggested_claim_template["claim_kind"] = "mutated"
    detail["reason"] = "mutated"
    assert dict(item.source_witness) == expected_source
    assert dict(item.target_witness) == expected_target
    assert dict(item.compare_witness) == expected_compare
    assert dict(item.suggested_claim_template) == expected_template
    assert dict(item.detail) == expected_detail
    assert isinstance(item.source_witness, FrozenDict)
    assert isinstance(item.target_witness, FrozenDict)
    assert isinstance(item.compare_witness, FrozenDict)
    assert isinstance(item.suggested_claim_template, FrozenDict)
    assert isinstance(item.detail, FrozenDict)


def test_frontier_work_item_map_nested_mutation_is_blocked() -> None:
    item = FrontierWorkItem(
        work_item_id="fi-frontier-1",
        jurisdiction="fi",
        source_artifact_id="2020/1",
        source_unit_id="section:2",
        owner_phase="typed_elaboration",
        frontier_family="fi_manual_frontier",
        frontier_status="manual_claim_needed",
        required_claim_kind="fi.v1.SPARSE_SLOT_PAYLOAD_RESOLUTION",
        safe_default="block_until_validated_claim_authorizes_replay",
        source_witness=cast(Any, {"artifact_id": "2020/1"}),
        detail=cast(Any, {"reason": "manual"}),
        required_proofs=("mutation_boundary_proof",),
        forbidden_shortcuts=("manual_claim_as_replay_authorization",),
        authorization_status="blocked_manual_claim_required",
    )
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, item.source_witness)["artifact_id"] = "mutated"
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, item.detail)["reason"] = "mutated"


def test_frontier_claim_template_rejects_unsupported_wire_witness_values() -> None:
    row = dict(cast(dict[str, object], _item().to_dict()))
    row["source_witness"] = {"unsupported": object()}

    with pytest.raises(
        WireEncodingError,
        match=r"FrontierWorkItem\.claim_template\.source_witness\.unsupported",
    ):
        frontier_work_item_claim_template(row)
