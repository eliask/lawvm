"""Typed metadata invariants for passive potential-operation accounting."""

from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.contracts import WireEncodingError
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.potential_operation import (
    POTENTIAL_OPERATION_COMPILED,
    PotentialOperation,
    potential_operation_evidence_report,
)

def _operation(
    *,
    action: str = "REPLACE",
    target: str = "chapter:4/section:5",
    refs: tuple[str, ...] = ("2020/1",),
    required_proofs: tuple[str, ...] = ("source_text_operation_cue_detector",),
    safe_default: str = "accounting_only",
    forbidden_shortcuts: tuple[str, ...] = ("as_replay_authorization",),
) -> PotentialOperation:
    return PotentialOperation(
        potential_operation_id="potential-op:1",
        jurisdiction="fi",
        source_artifact_id="2020/1",
        source_unit_id="chapter:4/section:5",
        owner_phase="canonical_operation_lowering",
        classification=POTENTIAL_OPERATION_COMPILED,
        operation_family="fi_canonical_operation",
        action=action,
        target=target,
        refs=refs,
        required_proofs=required_proofs,
        safe_default=safe_default,
        forbidden_shortcuts=forbidden_shortcuts,
    )


def test_potential_operation_rejects_untyped_strings() -> None:
    with pytest.raises(TypeError, match="action.*string"):
        _operation(action=cast(Any, 1))
    with pytest.raises(TypeError, match="target.*string"):
        _operation(target=cast(Any, 1))
    with pytest.raises(TypeError, match="safe_default.*string"):
        _operation(safe_default=cast(Any, 1))


def test_potential_operation_rejects_untyped_sequences() -> None:
    with pytest.raises(TypeError, match="refs.*tuple"):
        _operation(refs=cast(Any, "2020/1"))
    with pytest.raises(TypeError, match="required_proofs.*strings"):
        _operation(required_proofs=cast(Any, (1,)))
    with pytest.raises(TypeError, match="forbidden_shortcuts.*tuple"):
        _operation(forbidden_shortcuts=cast(Any, ["as_replay_authorization"]))


def test_potential_operation_rejects_malformed_nested_mappings() -> None:
    operation = _operation()
    valid = replace(operation, detail={"witness": "valid"})
    assert valid.detail["witness"] == "valid"

    with pytest.raises(TypeError, match=r"potential_operation\.typed_source_anchor_mapping"):
        replace(operation, source_anchor=cast(Any, {1: "malformed witness"}))
    with pytest.raises(TypeError, match=r"potential_operation\.typed_detail_mapping"):
        replace(operation, detail=cast(Any, {1: "malformed witness"}))

    base = operation.to_dict()
    with pytest.raises(TypeError, match=r"potential_operation\.typed_source_anchor_mapping"):
        potential_operation_evidence_report(
            cast(Any, {**base, "source_anchor": None}),
            jurisdiction="fi",
        )
    with pytest.raises(TypeError, match=r"potential_operation\.typed_detail_mapping"):
        potential_operation_evidence_report(
            cast(Any, {**base, "detail": None}),
            jurisdiction="fi",
        )


def test_potential_operation_mapping_adapter_keeps_projection_normalization() -> None:
    report = cast(
        dict[str, Any],
        potential_operation_evidence_report(
            {
                "potential_operation_id": "potential-op:1",
                "jurisdiction": "fi",
                "source_artifact_id": "2020/1",
                "source_unit_id": "chapter:4/section:5",
                "owner_phase": "canonical_operation_lowering",
                "classification": POTENTIAL_OPERATION_COMPILED,
                "operation_family": "fi_canonical_operation",
                "refs": ["2020/1"],
                "required_proofs": ["source_text_operation_cue_detector"],
                "safe_default": "accounting_only",
            },
            jurisdiction="fi",
        ).to_dict(),
    )

    assert report["rows"][0]["refs"] == ["2020/1"]
    assert report["rows"][0]["required_proofs"] == [
        "source_text_operation_cue_detector"
    ]


def test_potential_operation_wire_projection_rejects_unsupported_metadata() -> None:
    operation = replace(
        _operation(),
        detail={"unsupported": object()},
    )

    with pytest.raises(
        WireEncodingError,
        match=r"PotentialOperation\.detail\.unsupported",
    ):
        operation.to_dict()


def test_potential_operation_mapping_rejects_untyped_required_fields() -> None:
    base = {
        "potential_operation_id": "potential-op:1",
        "jurisdiction": "fi",
        "source_artifact_id": "2020/1",
        "source_unit_id": "chapter:4/section:5",
        "owner_phase": "canonical_operation_lowering",
        "classification": POTENTIAL_OPERATION_COMPILED,
        "operation_family": "fi_canonical_operation",
        "safe_default": "accounting_only",
    }

    with pytest.raises(
        TypeError,
        match=r"PotentialOperation\.potential_operation_id must be a string",
    ):
        potential_operation_evidence_report(
            {**base, "potential_operation_id": 1},
            jurisdiction="fi",
        )
    with pytest.raises(
        TypeError,
        match=r"PotentialOperation\.classification must be a string",
    ):
        potential_operation_evidence_report(
            {**base, "classification": 1},
            jurisdiction="fi",
        )


def test_potential_operation_mapping_rejects_untyped_optional_and_sequence_fields() -> None:
    base = {
        "potential_operation_id": "potential-op:1",
        "jurisdiction": "fi",
        "source_artifact_id": "2020/1",
        "source_unit_id": "chapter:4/section:5",
        "owner_phase": "canonical_operation_lowering",
        "classification": POTENTIAL_OPERATION_COMPILED,
        "operation_family": "fi_canonical_operation",
        "safe_default": "accounting_only",
    }

    with pytest.raises(
        TypeError,
        match=r"PotentialOperation\.action must be a string",
    ):
        potential_operation_evidence_report(
            {**base, "action": 1},
            jurisdiction="fi",
        )
    with pytest.raises(
        TypeError,
        match=r"PotentialOperation\.refs\[0\] must be a string",
    ):
        potential_operation_evidence_report(
            {**base, "refs": [object()]},
            jurisdiction="fi",
        )
    with pytest.raises(
        TypeError,
        match=r"PotentialOperation\.refs must be a list/tuple of strings",
    ):
        potential_operation_evidence_report(
            {**base, "refs": "2020/1"},
            jurisdiction="fi",
        )
    with pytest.raises(
        TypeError,
        match=r"PotentialOperation\.required_proofs\[0\] must be a string",
    ):
        potential_operation_evidence_report(
            {**base, "required_proofs": [1]},
            jurisdiction="fi",
        )


def test_potential_operation_report_rejects_malformed_row_collections() -> None:
    operation = _operation()
    with pytest.raises(
        TypeError,
        match=r"PotentialOperation\.operations\[1\].*potential operation or mapping",
    ):
        potential_operation_evidence_report(
            cast(Any, (operation, object())),
            jurisdiction="fi",
        )

    with pytest.raises(TypeError, match="PotentialOperation.operations.*list/tuple"):
        potential_operation_evidence_report(
            cast(Any, "not-a-potential-operation-collection"),
            jurisdiction="fi",
        )


def test_potential_operation_keeps_valid_metadata_typed() -> None:
    operation = _operation()
    assert operation.action == "REPLACE"
    assert operation.target == "chapter:4/section:5"
    assert operation.refs == ("2020/1",)
    assert operation.required_proofs == ("source_text_operation_cue_detector",)
    assert operation.safe_default == "accounting_only"


def test_potential_operation_map_defaults_are_frozen_dicts() -> None:
    """Empty potential-operation maps must start as FrozenDict, not shared mutable dicts."""
    operation = _operation()
    assert type(operation.source_anchor) is FrozenDict
    assert operation.source_anchor == FrozenDict()
    assert type(operation.detail) is FrozenDict
    assert operation.detail == FrozenDict()


def test_potential_operation_maps_survive_caller_dict_mutation_after_construct() -> None:
    """Potential-operation maps must not alias caller-owned mutable dicts (deep-ownership falsifier)."""
    source_anchor: dict[str, object] = {
        "span": "1:2",
        "nested": {"locator": "a"},
    }
    detail: dict[str, object] = {"reason": "compiled", "nested": {"status": "open"}}
    operation = replace(
        _operation(),
        source_anchor=cast(Any, source_anchor),
        detail=cast(Any, detail),
    )
    expected_anchor = dict(operation.source_anchor)
    expected_detail = dict(operation.detail)
    source_anchor["span"] = "mutated"
    source_anchor["injected"] = True
    cast(dict[str, object], source_anchor["nested"])["locator"] = "mutated"
    detail["reason"] = "mutated"
    detail["injected"] = True
    cast(dict[str, object], detail["nested"])["status"] = "mutated"
    assert dict(operation.source_anchor) == expected_anchor
    assert dict(operation.detail) == expected_detail
    assert isinstance(operation.source_anchor, FrozenDict)
    assert isinstance(operation.detail, FrozenDict)


def test_potential_operation_map_direct_assignment_is_blocked() -> None:
    operation = replace(
        _operation(),
        source_anchor={"span": "1:2"},
        detail={"reason": "compiled"},
    )
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, operation.source_anchor)["span"] = "mutated"
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, operation.detail)["reason"] = "mutated"
