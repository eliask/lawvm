"""Focused executable witnesses for every typed-carrier registry seam.

The ratchet registry is an accounting surface.  These tests are deliberately
small direct calls (or a named production-path call where a callback is
private), so a registry row cannot be kept alive by an unrelated source-string
mention.
"""

from dataclasses import FrozenInstanceError
from datetime import date
from types import SimpleNamespace
from typing import Any, cast

import pytest
from lxml import etree

from lawvm.core.determinism_matrix import (
    AmbientDimension,
    DeterminismMatrixError,
    PATH_STAGE_CAS_IDENTITY,
    assert_metamorphic_irrelevance,
)
from lawvm.core.compile_result import CompileFailure
from lawvm.core.exact_node_replace_check import check_exact_node_replace_transition
from lawvm.core.exact_node_replace_check import InvalidInput
from lawvm.core.exact_node_replace_translation import (
    match_transition_to_closed_replace_reference,
    translation_validate_exact_node_replace_transition,
)
from lawvm.core.projection_rows import (
    require_mapping_rows,
    require_mapping_string,
    require_string_key_mapping,
    require_string_tuple,
    require_typed_rows,
    require_typed_sequence,
)
from lawvm.finland.divergence_heuristics import replay_section_has_future_effective_version
from lawvm.finland.amendment_member_effect import (
    FinlandMemberPayloadBindingObservation,
    FinlandMemberPayloadBindingResult,
)
from lawvm.finland.he_branch_parser import BranchProposedOp, BranchTargetResolution
from lawvm.finland.exact_node_replace_seal_adapter import ExactNodeReplaceSealRejected
from lawvm.finland.he_proposed_effect_reading import (
    LocusKeyParts,
    partition_branch_ops,
    split_locus_key,
)
from lawvm.finland.he_johtolause_tagger import TagRow
from lawvm.finland.he_payload_verdict_store import VerdictRow
from lawvm.finland.johtolause.fallback_coverage_census import (
    FallbackParentReplayImpact,
    FallbackReplayImpactRow,
    FallbackReplayImpactStatus,
)
from lawvm.finland.johtolause.grammar.diff import (
    surface_clause_wire_dict,
    surface_node_wire_dict,
)
from lawvm.finland.johtolause.surface_model import (
    SurfaceClause,
    SurfaceTargetRef,
    SurfaceVerbGroup,
    TargetKind,
    VerbKind,
)
from lawvm.finland.oracle_classify_result import ClassifyResult
from lawvm.finland.group_ops import CompiledOpTargetScope
from lawvm.finland.section_keys import (
    SectionTargetScope,
    chapter_key_from_compiled_scope_row,
    extract_ir_sections,
    reconcile_unique_unscoped_aliases,
    section_key_from_compile_failure,
    section_key_from_compiled_scope,
    section_key_from_compiled_scope_row,
    section_key_from_target_scope,
    section_key_from_target_dict,
)
from lawvm.finland.source_formula_carriage import attach_source_formula_cleanup_note
from lawvm.finland.structural_section_comparison import is_oracle_content_absent


def _marker(value: str) -> str:
    """Return a marker whose call is checked by the registry manifest."""
    return value


def test_projection_boundary_adapters_are_executable() -> None:
    assert _marker("projection-boundary-adapters") == "projection-boundary-adapters"
    assert require_string_tuple(("source",), subject="witness") == ("source",)
    assert require_mapping_string("value", owner="witness", field_name="value", required=True) == "value"
    assert require_string_key_mapping({}, owner="witness", field_name="detail", rule_id="witness") == {}
    assert require_mapping_rows([], owner="witness", field_name="rows", allow_single_mapping=False) == ()
    assert require_typed_rows({}, owner="witness", field_name="rows", row_types=(str,), row_description="row") == ({},)
    assert require_typed_sequence((), owner="witness", field_name="rows", row_type=str, row_description="row") == ()


def test_wire_projection_adapters_are_executable() -> None:
    assert _marker("wire-projection-adapters") == "wire-projection-adapters"
    tag = TagRow("JOHTOLAUSE", True, "test", "prompt", "schema", "0" * 64, 1, "2026-01-01")
    verdict = VerdictRow("ORACLE_ARTIFACT", True, "test", "prompt", "schema", "0" * 64, "1" * 64, 1, 1, "2026-01-01")
    assert tag.to_wire()["tag"] == "JOHTOLAUSE"
    assert verdict.to_wire()["verdict"] == "ORACLE_ARTIFACT"
    parent = FallbackParentReplayImpact("2026/1", "2020/1", FallbackReplayImpactStatus.NOT_INDEXED)
    row = FallbackReplayImpactRow("2026/1", "witness", 0, FallbackReplayImpactStatus.NOT_INDEXED, (parent,))
    assert parent.to_coverage_report_dict()["status"] == "NOT_INDEXED"
    assert row.to_coverage_report_dict()["parent_impacts"]
    node = SurfaceTargetRef(kind=TargetKind.SECTION, label="1")
    clause = SurfaceClause(verb_groups=(SurfaceVerbGroup(verb=VerbKind.MUUTTAA, nodes=(node,)),))
    assert surface_node_wire_dict(node)["label"] == "1"
    assert surface_clause_wire_dict(clause)["verb_groups"]


def test_classification_result_wire_projection_is_executable() -> None:
    assert _marker("classification-result-projection") == "classification-result-projection"
    result = ClassifyResult(sid="2020/1")
    assert result.to_dict()["sid"] == "2020/1"


def test_source_formula_cleanup_adapter_is_executable() -> None:
    assert _marker("source-formula-cleanup-adapter") == "source-formula-cleanup-adapter"
    upstream = RuntimeError("upstream")
    attach_source_formula_cleanup_note(upstream, ValueError("cleanup"))
    assert upstream.__notes__ and "FI_SOURCE_FORMULA_CLEANUP_FAILURE" in upstream.__notes__[0]


def test_semantic_comparison_reflection_is_executable() -> None:
    assert _marker("semantic-comparison-reflection") == "semantic-comparison-reflection"
    with pytest.raises(DeterminismMatrixError, match="not proven_irrelevant"):
        assert_metamorphic_irrelevance(
            path_id=PATH_STAGE_CAS_IDENTITY,
            dimension=AmbientDimension.WORKER_COUNT,
            baseline="same",
            perturbed="same",
        )
    assert replay_section_has_future_effective_version(SimpleNamespace(timelines={}), "section:1", date(2026, 1, 1)) is False
    targetless = BranchProposedOp(
        op_index=0,
        operation_kind="replace",
        target_provision_ref="",
        target_statute_id="",
        payload_summary="",
        source_he_id="witness",
        branch_id="witness",
        source_span_text="",
        source_span_preamble="",
        target_resolution=BranchTargetResolution.UNRESOLVED,
    )
    assert partition_branch_ops((targetless,)) == ((), (targetless,))
    locus_parts = split_locus_key("1/2020/3")
    assert locus_parts == LocusKeyParts(
        structural_address="1/2020/3", family="mod"
    )
    assert not hasattr(locus_parts, "__getitem__")
    with pytest.raises(FrozenInstanceError):
        locus_parts.__setattr__("family", "insert")
    with pytest.raises(ValueError, match="exactly one"):
        FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=None,
            detail="witness",
        )
    with pytest.raises(TypeError, match="observation"):
        FinlandMemberPayloadBindingResult(
            observation=cast(Any, object()),
            disposition=None,
            detail="witness",
        )
    with pytest.raises(TypeError, match="disposition"):
        FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=cast(Any, object()),
            detail="witness",
        )

    class ObservationChild(FinlandMemberPayloadBindingObservation):
        pass

    with pytest.raises(TypeError, match="observation"):
        FinlandMemberPayloadBindingResult(
            observation=cast(Any, object.__new__(ObservationChild)),
            disposition=None,
            detail="witness",
        )
    assert ExactNodeReplaceSealRejected(result=InvalidInput(detail="witness")).detail_text()


def test_exact_replace_translation_boundaries_are_executable() -> None:
    assert _marker("exact-replace-translation-boundaries") == "exact-replace-translation-boundaries"
    assert type(check_exact_node_replace_transition(cast(Any, object()))).__name__ == "InvalidInput"
    assert type(match_transition_to_closed_replace_reference(cast(Any, object()))).__name__ == "ReferenceReject"
    with pytest.raises(TypeError, match="transition must be exactly"):
        translation_validate_exact_node_replace_transition(cast(Any, object()))


def test_section_identity_adapters_are_executable() -> None:
    assert _marker("section-identity-adapters") == "section-identity-adapters"
    assert section_key_from_target_scope(
        SectionTargetScope(container="section", chapter="2", section="1")
    ) == "chapter:2/section:1"
    assert section_key_from_target_dict({"container": "section", "section": "1"}) == "section:1"
    assert section_key_from_target_dict({"container": "chapter", "section": "1"}) == ""
    row = {"target_unit_kind": "section", "target_norm": "1", "target_chapter": "2"}
    assert section_key_from_compiled_scope_row(row) == "chapter:2/section:1"
    assert section_key_from_compiled_scope(
        CompiledOpTargetScope("section", "1", "2", "", "", "", "")
    ) == "chapter:2/section:1"
    assert chapter_key_from_compiled_scope_row({"target_unit_kind": "chapter", "target_norm": "2"}) == "chapter:2"
    assert section_key_from_compile_failure(
        CompileFailure(
            source_statute="witness",
            description="section 1",
            reason="witness",
            target_section="1",
            target_unit_kind="section",
            target_chapter="2",
        )
    ) == "chapter:2/section:1"
    with pytest.raises(TypeError, match="legacy input"):
        section_key_from_target_dict(cast(Any, object()))
    with pytest.raises(TypeError, match="CompileFailure or FailedOp"):
        section_key_from_compile_failure(cast(Any, object()))
    from lawvm.core.ir import IRNode
    from lawvm.core.semantic_types import IRNodeKind
    root = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1"),))
    assert extract_ir_sections(root)
    with pytest.raises(TypeError, match="IRNode root"):
        extract_ir_sections(cast(Any, object()))
    assert reconcile_unique_unscoped_aliases({}, {}) == ({}, {})


def test_oracle_presence_predicate_is_executable() -> None:
    assert _marker("oracle-presence-predicate") == "oracle-presence-predicate"
    assert is_oracle_content_absent(None) is False
    assert is_oracle_content_absent(etree.fromstring("<body><section/></body>")) is False
    assert is_oracle_content_absent(
        etree.fromstring('<body><hcontainer name="contentAbsent"/></body>')
    ) is True
    with pytest.raises(TypeError, match="etree element"):
        is_oracle_content_absent(cast(Any, object()))
