from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.core.target_scope import (
    matching_sections_for_scope,
    normalize_target_unit_kind,
    ResolvedTargetScope,
    resolve_internal_target_scope,
)
from lawvm.finland.ops import (
    SectionPathResolutionReason,
    ScopeConfidence,
    ScopeResolutionConfidence,
    ScopeResolutionSource,
    runtime_scope_confidence,
    scope_resolution_witness_from_tags,
)


def test_normalize_target_unit_kind_is_strict_neutral() -> None:
    assert normalize_target_unit_kind("SECTION") == "section"
    assert normalize_target_unit_kind("chapter") == "chapter"
    assert normalize_target_unit_kind("part") == "part"
    assert normalize_target_unit_kind("annex") == ""
    assert normalize_target_unit_kind("schedule") == ""
    assert normalize_target_unit_kind("unknown-kind") == ""


def test_normalize_target_unit_kind_rejects_foreign_dynamic_values() -> None:
    with pytest.raises(TypeError, match="string or None"):
        normalize_target_unit_kind(cast(Any, 7))

    with pytest.raises(TypeError, match="target_unit_kind must be a string or None"):
        resolve_internal_target_scope(cast(Any, {"target_unit_kind": 7}))


def test_resolved_target_scope_rejects_malformed_direct_construction() -> None:
    with pytest.raises(ValueError, match="target_unit_kind"):
        ResolvedTargetScope(target_unit_kind=cast(Any, "annex"))

    with pytest.raises(TypeError, match="target_norm"):
        ResolvedTargetScope(target_norm=cast(Any, 5))


def test_infer_target_unit_kind_from_scope_keeps_section() -> None:
    scope = resolve_internal_target_scope(
        {
            "target_section": "5",
            "target_chapter": "3",
        }
    )
    assert scope.target_unit_kind == "section"
    assert scope.target_norm == "5"


def test_resolve_internal_target_scope_ignores_legacy_top_level_chapter_alias() -> None:
    scope = resolve_internal_target_scope(
        {
            "target_unit_kind": "chapter",
            "chapter": "3",
        }
    )
    assert scope.target_unit_kind == "chapter"
    assert scope.target_chapter == ""
    assert scope.target_norm == ""


def test_matching_sections_for_chapter_scope_does_not_expand_from_target_section_surrogate() -> None:
    matched = matching_sections_for_scope(
        scope=ResolvedTargetScope(
            target_unit_kind="chapter",
            target_section="3",
        ),
        section_labels=[
            "chapter:3/section:21",
            "chapter:4/section:21",
        ],
    )
    assert matched == []


def test_matching_sections_for_part_scope_does_not_expand_from_target_section_surrogate() -> None:
    matched = matching_sections_for_scope(
        scope=ResolvedTargetScope(
            target_unit_kind="part",
            target_section="II",
        ),
        section_labels=[
            "part:I/chapter:3/section:21",
            "part:II/chapter:3/section:21",
        ],
    )
    assert matched == []


def test_scope_resolution_witness_from_tags_classifies_explicit_chunk() -> None:
    witness = scope_resolution_witness_from_tags(
        ("chapter_scope_from_explicit_chunk",),
        resolved_chapter="5",
    )
    assert witness is not None
    assert witness.tag == "chapter_scope_from_explicit_chunk"
    assert witness.source == "explicit_chunk"
    assert witness.confidence == "explicit"
    assert witness.resolved_chapter == "5"


def test_scope_resolution_witness_from_tags_prefers_rewrite_over_carry() -> None:
    witness = scope_resolution_witness_from_tags(
        (
            "chapter_scope_carry_forward",
            "chapter_scope_stripped_unique_section",
        ),
        resolved_chapter="6",
    )
    assert witness is not None
    assert witness.tag == "chapter_scope_stripped_unique_section"
    assert witness.source == "explicit_scope_rewrite"
    assert witness.confidence == "rewritten"
    assert witness.resolved_chapter == "6"


def test_scope_resolution_witness_from_tags_classifies_grouped_part_scope() -> None:
    witness = scope_resolution_witness_from_tags(
        ("grouped_part_scope",),
        resolved_chapter="3",
    )
    assert witness is not None
    assert witness.tag == "grouped_part_scope"
    assert witness.source == "grouped_part"
    assert witness.confidence == "inferred"
    assert witness.resolved_chapter == "3"


def test_runtime_scope_confidence_classifies_unique_live_section_as_inferred() -> None:
    witness = runtime_scope_confidence(
        scope_provenance_tags=("chapter_scope_from_unique_live_section",),
        resolved_chapter="1",
    )

    assert witness is not None
    assert witness.source is ScopeResolutionSource.LIVE_UNIQUE_SECTION
    assert witness.confidence is ScopeResolutionConfidence.INFERRED
    assert witness.rung_id == "inferred_from_live_unique"
    assert (
        witness.fallback_reason
        is SectionPathResolutionReason.LIVE_UNIQUE_GLOBAL_FALLBACK
    )


def test_scope_confidence_rails_are_typed_strenum_members() -> None:
    witness = scope_resolution_witness_from_tags(
        ("chapter_scope_from_explicit_chunk",),
        resolved_chapter="5",
    )
    assert witness is not None
    # Rails are StrEnum members (rename-safe identity), not bare strings.
    assert witness.confidence is ScopeResolutionConfidence.EXPLICIT
    assert witness.source is ScopeResolutionSource.EXPLICIT_CHUNK
    # StrEnum keeps backward-compatible string equality for serialized rows.
    assert witness.confidence == "explicit"
    assert witness.source == "explicit_chunk"


def test_scope_confidence_is_explicit_compares_enum_members() -> None:
    explicit = ScopeConfidence(
        tag="t",
        source=ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=ScopeResolutionConfidence.EXPLICIT,
    )
    rewritten = ScopeConfidence(
        tag="t",
        source=ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
        confidence=ScopeResolutionConfidence.REWRITTEN,
    )
    inferred = ScopeConfidence(
        tag="t",
        source=ScopeResolutionSource.CARRY_FORWARD,
        confidence=ScopeResolutionConfidence.INFERRED,
    )
    assert explicit.is_explicit and not explicit.is_rewritten
    assert rewritten.is_rewritten and not rewritten.is_explicit
    assert not inferred.is_explicit and not inferred.is_rewritten


def test_scope_resolution_witness_from_tags_classifies_section_facet_insert_scope_rewrite() -> None:
    witness = scope_resolution_witness_from_tags(
        ("chapter_scope_stripped_section_facet_insert",),
        resolved_chapter="7",
    )
    assert witness is not None
    assert witness.tag == "chapter_scope_stripped_section_facet_insert"
    assert witness.source == "explicit_scope_rewrite"
    assert witness.confidence == "rewritten"
    assert witness.resolved_chapter == "7"
