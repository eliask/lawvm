from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from types import SimpleNamespace
from typing import cast

import pytest

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.finland.cited_scope_artifact import (
    CITED_SCOPE_ARTIFACT_SCHEMA,
    CITED_SCOPE_COMPILED_LAYER_ID,
    CITED_SCOPE_DEPENDENCY_CERTIFICATE_SCHEMA,
    CitedScopeArtifactCodec,
    CitedScopeDependencyCertificate,
    CitedScopeFact,
    CitedScopeQueryBatch,
    CitedScopeQueryProduct,
    CitedScopeQueryProductCodec,
    CitedScopeSourceAccount,
    CitedScopeSourceAccountResidual,
    CitedScopeTopologyDigest,
    CitedVersionScopeArtifact,
    cited_scope_topology_digest,
    project_cited_scope_artifact,
)
from lawvm.finland.cited_scope_state_account import CitedScopeStateReadAccount
from lawvm.finland.ops import AmendmentOp, OpType
from lawvm.finland.johtolause.api import ClauseParseResult
from lawvm.finland.statute import ReplayState
from lawvm.finland.target_selector_codec import TargetSelectorCodecV1
from lawvm.finland.target_selector_facades import fi_section_target


def _master(*, chapter: str = "2", section: str = "9") -> ReplayState:
    return ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label=chapter,
                    children=(IRNode(kind=IRNodeKind.SECTION, label=section, children=()),),
                ),
            ),
        )
    )


def _op(
    *,
    section: str = "9",
    op_type: OpType = OpType.REPLACE,
    chapter: str | None = None,
) -> AmendmentOp:
    return AmendmentOp(
        op_id=f"{op_type.value}-{section}",
        op_type=op_type,
        target_unit_kind="section",
        target_section=section,
        target_chapter=chapter,
    )


def test_cited_scope_state_read_account_is_strict_and_preserves_missing_identity() -> None:
    account = CitedScopeStateReadAccount.from_observation(
        parent_id="1968/360",
        cited_id="2018/575",
        source_bytes=b"source",
        state_root="sha256:" + "a" * 64,
        topology_root="sha256:" + "b" * 64,
        parse_totality_policy_key="off",
        requested_sections=("9", "10"),
        resolved_sections=("9",),
        operation_count=2,
        operation_ids=("replace-9",),
        operation_actions=("replace",),
        parser_lane="grammar_owned",
        fallback_family="typed_recursive_compiler",
        read_domains=(
            "source_bytes",
            "source_parser",
            "typed_operations",
            "source_model",
            "live_topology",
            "recursive_compiler",
        ),
        result_scope_map={"9": (None, "2")},
    )

    assert account.operation_identity_status == "incomplete"
    assert CitedScopeStateReadAccount.from_bytes(account.canonical_bytes()) == account
    with pytest.raises(ValueError, match="duplicate JSON key"):
        CitedScopeStateReadAccount.from_bytes(b'{"schema":"x","schema":"y"}')


def test_cited_scope_from_operations_uses_typed_selector_without_legacy_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The compatibility artifact owns AmendmentOp scope on TargetSelector."""

    def _forbidden_legacy_projection(_: object) -> object:
        raise AssertionError("cited-scope artifact must not project target_cols")

    descendant = AmendmentOp(
        op_id="replace-9-item",
        op_type=OpType.REPLACE,
        **fi_section_target("9", chapter="2", subsection=1, item="3"),
    )
    artifact = CitedVersionScopeArtifact.from_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(descendant,),
    )
    assert artifact.complete
    assert artifact.facts == (
        CitedScopeFact(
            section="9",
            part=None,
            chapter="2",
            operation="REPLACE",
            dependence="source_explicit",
            source_span=None,
            rule_id="fi_cited_scope_source_explicit",
        ),
    )

    whole_insert = AmendmentOp(
        op_id="insert-10",
        op_type=OpType.INSERT,
        **fi_section_target("10"),
    )
    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    declined = CitedVersionScopeArtifact.from_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(whole_insert,),
    )
    assert declined.declined_reason == "whole-section insert scope is order/container dependent"


def test_cited_scope_artifact_projects_one_unique_live_chapter() -> None:
    artifact = CitedVersionScopeArtifact.from_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(_op(),),
    )

    projection = project_cited_scope_artifact(
        artifact,
        provision_index=_master().provision_index,
    )

    assert artifact.complete
    assert projection.status == "complete"
    assert projection.scope_map == {"9": (None, "2")}
    assert projection.topology_digest == cited_scope_topology_digest(
        _master().provision_index
    )


def test_complete_fi_scope_artifact_adapts_to_layered_source_manifest() -> None:
    source_bytes = b"source"
    artifact = CitedVersionScopeArtifact.from_legal_operations(
        cited_id="2018/575",
        source_bytes=source_bytes,
        operations=(
            LegalOperation(
                op_id="replace-9",
                sequence=1,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=(("section", "9"),)),
            ),
        ),
    )

    manifest = artifact.compiled_source_manifest(
        source_ref="fi:cited:2018/575",
        source_byte_length=len(source_bytes),
    )

    assert manifest.complete
    layer = manifest.layer(CITED_SCOPE_COMPILED_LAYER_ID)
    assert layer.source_sha256 == artifact.source_sha256
    assert layer.layer_schema == CITED_SCOPE_ARTIFACT_SCHEMA
    assert layer.payload_length == len(artifact.canonical_bytes())
    assert layer.payload_digest == f"sha256:{artifact.digest}"
    assert type(layer.semantic_root) is str
    assert manifest.from_bytes(manifest.canonical_bytes()) == manifest


def test_partial_fi_scope_artifact_cannot_be_promoted_to_required_layer() -> None:
    artifact = CitedVersionScopeArtifact.from_legal_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(
            LegalOperation(
                op_id="replace-9",
                sequence=1,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=(("section", "9"),)),
            ),
            LegalOperation(
                op_id="insert-10",
                sequence=2,
                action=StructuralAction.INSERT,
                target=LegalAddress(path=(("section", "10"),)),
            ),
        ),
    )
    assert artifact.partial
    with pytest.raises(ValueError, match="complete FI cited-scope artifact"):
        artifact.compiled_source_layer_ref()


def test_cited_scope_query_batch_accounts_for_resolved_and_missing_subjects() -> None:
    artifact = CitedVersionScopeArtifact.from_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(_op(),),
    )
    projection = project_cited_scope_artifact(
        artifact,
        provision_index=_master().provision_index,
    )

    batch = CitedScopeQueryBatch.from_projection(
        artifact,
        projection,
        ("9", "10"),
    )

    assert batch.all_resolved is False
    assert [row.status for row in batch.rows] == ["resolved", "missing"]
    assert batch.rows[0].dependence == "state_bound_live_unique"
    assert batch.scope_map == {"9": (None, "2")}
    assert batch.rows[1].reason
    assert batch.dependency_certificate is not None
    assert (
        batch.dependency_certificate.schema
        == CITED_SCOPE_DEPENDENCY_CERTIFICATE_SCHEMA
    )
    assert batch.dependency_certificate.requested_sections == ("9", "10")
    assert batch.dependency_certificate.resolved_sections == ("9",)
    assert batch.dependency_certificate.unresolved_sections == ("10",)
    assert CitedScopeDependencyCertificate.from_bytes(
        batch.dependency_certificate.canonical_bytes()
    ) == batch.dependency_certificate
    with pytest.raises(ValueError, match="duplicate JSON key"):
        CitedScopeDependencyCertificate.from_bytes(
            b'{"schema":"x","schema":"y"}'
        )

    duplicate_batch = CitedScopeQueryBatch.from_projection(
        artifact,
        projection,
        ("9", "9"),
    )
    assert [row.section for row in duplicate_batch.rows] == ["9", "9"]
    assert duplicate_batch.all_resolved


def test_cited_scope_dependency_digest_changes_with_exact_topology() -> None:
    first = cited_scope_topology_digest(_master(chapter="2").provision_index)
    second = cited_scope_topology_digest(_master(chapter="3").provision_index)
    assert first != second

    artifact = CitedVersionScopeArtifact.from_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(_op(),),
    )
    projection = project_cited_scope_artifact(
        artifact,
        provision_index=_master().provision_index,
    )
    assert projection.topology_digest == first


def test_cited_scope_projection_accepts_cached_exact_topology_digest() -> None:
    index = _master().provision_index
    entries = tuple(
        sorted(
            (
                key,
                tuple(sorted(tuple(path) for path in paths)),
            )
            for key, paths in index.items()
        )
    )
    digest = CitedScopeTopologyDigest.from_entries(
        entries,
        provision_index=index,
    )
    artifact = CitedVersionScopeArtifact.from_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(_op(),),
    )

    projection = project_cited_scope_artifact(
        artifact,
        provision_index=index,
        topology_digest=digest,
    )

    assert projection.status == "complete"
    assert projection.topology_digest == cited_scope_topology_digest(index)
    with pytest.raises(ValueError, match="topology_digest"):
        project_cited_scope_artifact(
            artifact,
            provision_index=index,
            topology_digest=CitedScopeTopologyDigest(
                digest="0" * 64,
                provision_index_identity=id(_master(chapter="3").provision_index),
            ),
        )


def test_cited_scope_query_batch_preserves_partial_residual_ownership() -> None:
    artifact = CitedVersionScopeArtifact.from_legal_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(
            LegalOperation(
                op_id="replace-9",
                sequence=1,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=(("section", "9"),)),
            ),
            LegalOperation(
                op_id="insert-10",
                sequence=2,
                action=StructuralAction.INSERT,
                target=LegalAddress(path=(("section", "10"),)),
            ),
        ),
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="9", children=()),
                        IRNode(kind=IRNodeKind.SECTION, label="10", children=()),
                    ),
                ),
            ),
        )
    )
    projection = project_cited_scope_artifact(
        artifact,
        provision_index=master.provision_index,
    )

    batch = CitedScopeQueryBatch.from_projection(
        artifact,
        projection,
        ("9", "10"),
    )

    assert [row.status for row in batch.rows] == ["resolved", "blocked"]
    assert batch.rows[1].reason == artifact.declined_reason
    assert batch.scope_map == {"9": (None, "2")}


def test_cited_scope_query_batch_distinguishes_topology_ambiguity_and_conflict() -> None:
    artifact = CitedVersionScopeArtifact.from_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(_op(chapter="2"),),
    )
    ambiguous_master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="9", children=()),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="9", children=()),),
                ),
            ),
        )
    )
    ambiguous = CitedScopeQueryBatch.from_projection(
        artifact,
        project_cited_scope_artifact(
            artifact,
            provision_index=ambiguous_master.provision_index,
        ),
        ("9",),
    )
    conflict = CitedScopeQueryBatch.from_projection(
        artifact,
        project_cited_scope_artifact(
            artifact,
            provision_index=_master(chapter="3").provision_index,
        ),
        ("9",),
    )

    assert ambiguous.rows[0].status == "ambiguous"
    assert conflict.rows[0].status == "conflicting"


def test_cited_scope_artifact_rejects_whole_section_insert_lane() -> None:
    artifact = CitedVersionScopeArtifact.from_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(_op(op_type=OpType.INSERT),),
    )

    projection = project_cited_scope_artifact(
        artifact,
        provision_index=_master().provision_index,
    )

    assert not artifact.complete
    assert projection.status == "declined"
    assert projection.reason is not None


def test_cited_scope_artifact_rejects_missing_or_ambiguous_state() -> None:
    artifact = CitedVersionScopeArtifact.from_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(_op(),),
    )
    missing = project_cited_scope_artifact(
        artifact,
        provision_index=_master(section="10").provision_index,
    )
    assert missing.status == "declined"

    ambiguous_master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="9", children=()),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="9", children=()),),
                ),
            ),
        )
    )
    ambiguous = project_cited_scope_artifact(
        artifact,
        provision_index=ambiguous_master.provision_index,
    )
    assert ambiguous.status == "declined"


def test_cited_scope_artifact_preserves_safe_facts_around_topology_residual() -> None:
    artifact = CitedVersionScopeArtifact.from_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(_op(section="9"), _op(section="10")),
    )

    missing_projection = project_cited_scope_artifact(
        artifact,
        provision_index=_master(section="9").provision_index,
    )
    assert missing_projection.status == "partial"
    assert missing_projection.scope_map == {"9": (None, "2")}
    assert missing_projection.unresolved_sections == ("10",)
    assert missing_projection.reason is not None

    ambiguous_master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="9", children=()),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="9", children=()),
                        IRNode(kind=IRNodeKind.SECTION, label="10", children=()),
                    ),
                ),
            ),
        )
    )
    ambiguous_projection = project_cited_scope_artifact(
        artifact,
        provision_index=ambiguous_master.provision_index,
    )
    assert ambiguous_projection.status == "partial"
    assert ambiguous_projection.scope_map == {"10": (None, "2")}
    assert ambiguous_projection.unresolved_sections == ("9",)


def test_cited_scope_artifact_preserves_explicit_source_scope() -> None:
    artifact = CitedVersionScopeArtifact.from_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(_op(chapter="2"),),
    )

    projection = project_cited_scope_artifact(
        artifact,
        provision_index=_master().provision_index,
    )

    assert projection.status == "complete"
    assert projection.scope_map == {"9": (None, "2")}

    conflict = project_cited_scope_artifact(
        artifact,
        provision_index=_master(chapter="3").provision_index,
    )
    assert conflict.status == "declined"


def test_cited_scope_artifact_reads_typed_legal_operations_without_shell_conversion() -> None:
    artifact = CitedVersionScopeArtifact.from_legal_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(
            LegalOperation(
                op_id="replace-9",
                sequence=1,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=(("chapter", "2"), ("section", "9"))),
            ),
        ),
    )

    projection = project_cited_scope_artifact(
        artifact,
        provision_index=_master().provision_index,
    )

    assert artifact.complete
    assert projection.status == "complete"
    assert projection.scope_map == {"9": (None, "2")}


def test_cited_scope_artifact_accepts_unique_source_body_scope_for_whole_insert() -> None:
    artifact = CitedVersionScopeArtifact.from_legal_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(
            LegalOperation(
                op_id="insert-9",
                sequence=1,
                action=StructuralAction.INSERT,
                target=LegalAddress(path=(("section", "9"),)),
            ),
        ),
        body_chapter_scopes={("9", None): "2"},
    )

    projection = project_cited_scope_artifact(
        artifact,
        provision_index=_master().provision_index,
    )

    assert artifact.complete
    assert artifact.facts[0].dependence == "source_body_unique"
    assert artifact.facts[0].rule_id == "fi_body_chapter_scope_from_source_body"
    assert projection.status == "complete"
    assert projection.scope_map == {"9": (None, "2")}


def test_cited_scope_artifact_declines_whole_insert_without_body_scope() -> None:
    artifact = CitedVersionScopeArtifact.from_legal_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(
            LegalOperation(
                op_id="insert-9",
                sequence=1,
                action=StructuralAction.INSERT,
                target=LegalAddress(path=(("section", "9"),)),
            ),
        ),
    )

    assert not artifact.complete
    assert artifact.declined_reason == "whole-section insert scope lacks source-body witness"


def test_cited_scope_artifact_preserves_safe_facts_around_blocked_insert() -> None:
    operations = tuple(
        LegalOperation(
            op_id=f"{action.value}-{section}",
            sequence=index,
            action=action,
            target=LegalAddress(path=(("section", section),)),
        )
        for index, (action, section) in enumerate(
            (
                (StructuralAction.REPLACE, "9"),
                (StructuralAction.INSERT, "10"),
                (StructuralAction.REPLACE, "11"),
            ),
            start=1,
        )
    )
    artifact = CitedVersionScopeArtifact.from_legal_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=operations,
    )

    assert artifact.partial
    assert tuple(fact.section for fact in artifact.facts) == ("9", "11")
    assert artifact.blocked_sections == ("10",)
    assert artifact.declined_reason == "whole-section insert scope lacks source-body witness"
    assert CitedVersionScopeArtifact.from_bytes(artifact.canonical_bytes()) == artifact

    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=tuple(
                        IRNode(kind=IRNodeKind.SECTION, label=section, children=())
                        for section in ("9", "11")
                    ),
                ),
            ),
        )
    )
    projection = project_cited_scope_artifact(
        artifact,
        provision_index=master.provision_index,
    )

    assert projection.status == "partial"
    assert projection.scope_map == {"9": (None, "2"), "11": (None, "2")}
    assert projection.unresolved_sections == ("10",)


def test_cited_scope_artifact_blocks_only_unsupported_section_operation() -> None:
    """An unrelated unsupported action must not erase safe section facts."""
    operations = (
        LegalOperation(
            op_id="replace-9",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "9"),)),
        ),
        LegalOperation(
            op_id="move-10",
            sequence=2,
            action=StructuralAction.MOVE,
            target=LegalAddress(path=(("section", "10"),)),
            destination=LegalAddress(path=(("chapter", "3"),)),
        ),
    )
    artifact = CitedVersionScopeArtifact.from_legal_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=operations,
    )

    assert artifact.partial
    assert tuple(fact.section for fact in artifact.facts) == ("9",)
    assert artifact.blocked_sections == ("10",)
    assert artifact.declined_reason == (
        "unsupported cited section operation requires full elaboration"
    )
    projection = project_cited_scope_artifact(
        artifact,
        provision_index=ReplayState(
            ir=IRNode(
                kind=IRNodeKind.BODY,
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="2",
                        children=(
                            IRNode(kind=IRNodeKind.SECTION, label="9", children=()),
                            IRNode(kind=IRNodeKind.SECTION, label="10", children=()),
                        ),
                    ),
                ),
            )
        ).provision_index,
    )
    assert projection.status == "partial"
    assert projection.scope_map == {"9": (None, "2")}
    assert projection.unresolved_sections == ("10",)


def test_cited_scope_artifact_declines_broad_unsupported_operation() -> None:
    """A residual without an exact section owner remains a global decline."""
    artifact = CitedVersionScopeArtifact.from_legal_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(
            LegalOperation(
                op_id="move-chapter-2",
                sequence=1,
                action=StructuralAction.MOVE,
                target=LegalAddress(path=(("chapter", "2"),)),
                destination=LegalAddress(path=(("chapter", "3"),)),
            ),
            LegalOperation(
                op_id="replace-9",
                sequence=2,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=(("section", "9"),)),
            ),
        ),
    )

    assert not artifact.partial
    assert artifact.declined_reason == "non-section cited operation requires full elaboration"


def test_cited_scope_artifact_blocked_label_cannot_be_reauthorized_by_later_fact() -> None:
    artifact = CitedVersionScopeArtifact.from_legal_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(
            LegalOperation(
                op_id="replace-9",
                sequence=0,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=(("section", "9"),)),
            ),
            LegalOperation(
                op_id="replace-10",
                sequence=1,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=(("section", "10"),)),
            ),
            LegalOperation(
                op_id="insert-10",
                sequence=2,
                action=StructuralAction.INSERT,
                target=LegalAddress(path=(("section", "10"),)),
            ),
        ),
    )

    assert artifact.partial
    assert tuple(fact.section for fact in artifact.facts) == ("9",)
    assert artifact.blocked_sections == ("10",)
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="9", children=()),
                        IRNode(kind=IRNodeKind.SECTION, label="10", children=()),
                    ),
                ),
            ),
        )
    )
    projection = project_cited_scope_artifact(
        artifact,
        provision_index=master.provision_index,
    )
    assert projection.status == "partial"
    assert projection.scope_map == {"9": (None, "2")}
    assert projection.unresolved_sections == ("10",)


def test_cited_scope_artifact_has_strict_canonical_detached_encoding() -> None:
    artifact = CitedVersionScopeArtifact(
        cited_id="2018/575",
        source_sha256="sha256:source",
        facts=(
            CitedScopeFact(
                section="9",
                part=None,
                chapter="2",
                operation="replace",
                dependence="source_explicit",
                source_span=(4, 12),
                rule_id="fi_cited_scope_source_explicit",
            ),
        ),
    )
    raw = artifact.canonical_bytes()
    restored = CitedVersionScopeArtifact.from_bytes(raw)
    assert restored == artifact
    assert restored.schema == CITED_SCOPE_ARTIFACT_SCHEMA
    assert len(artifact.digest) == 64

    noncanonical = json.dumps(artifact.to_wire()).encode("utf-8")
    with pytest.raises(ValueError, match="canonically encoded"):
        CitedVersionScopeArtifact.from_bytes(noncanonical)

    duplicate = raw[:-1] + b',"cited_id":"other"}'
    with pytest.raises(ValueError, match="duplicate JSON key"):
        CitedVersionScopeArtifact.from_bytes(duplicate)


def test_cited_scope_artifact_encoding_preserves_declined_reason_and_rejects_unknown_fields() -> None:
    artifact = CitedVersionScopeArtifact(
        cited_id="2018/575",
        source_sha256="",
        facts=(),
        declined_reason="unsupported cited operation requires full elaboration",
    )
    assert CitedVersionScopeArtifact.from_bytes(artifact.canonical_bytes()) == artifact

    wire = dict(artifact.to_wire())
    wire["unexpected"] = True
    with pytest.raises(ValueError, match="fields do not match"):
        CitedVersionScopeArtifact.from_bytes(
            json.dumps(wire, sort_keys=True, separators=(",", ":")).encode("utf-8")
        )

    fact_wire = dict(CitedScopeFact(
        section="9",
        part=None,
        chapter=None,
        operation="replace",
        dependence="state_bound_live_unique",
    ).to_wire())
    fact_wire["source_span"] = [True, 2]
    with pytest.raises(ValueError, match="source_span"):
        CitedScopeFact.from_wire(fact_wire)


def test_cited_scope_payload_codec_is_detached_and_canonical() -> None:
    artifact = CitedVersionScopeArtifact.from_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(_op(chapter="2"),),
    )
    codec = CitedScopeArtifactCodec()
    assert codec.decode(codec.encode(artifact)) == artifact
    codec.validate(artifact)


def test_direct_cited_scope_lane_reads_typed_address_without_shell_conversion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.finland import frontend_compile

    parse_result = SimpleNamespace(
        parse_error=None,
        used_legacy_fallback=False,
        residuals=(),
    )
    legal_op = LegalOperation(
        op_id="replace-9",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("part", "1"),
                ("chapter", "2"),
                ("section", "9"),
                ("subsection", "1"),
            )
        ),
    )
    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        lambda _result, diagnostics_out=None: (legal_op,),
    )
    monkeypatch.setattr(
        frontend_compile.AmendmentOp,
        "from_lo",
        lambda *_args, **_kwargs: pytest.fail(
            "direct cited scope must not construct an AmendmentOp shell"
        ),
    )

    assert frontend_compile._direct_cited_section_scopes_from_parse_result(
        cast(ClauseParseResult, parse_result)
    ) == {"9": ("1", "2")}


def test_production_cited_scope_lane_uses_artifact_before_recursive_compiler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Drive the real cited-scope resolver through the artifact seam."""
    from lawvm.finland import frontend_compile

    parse_result = SimpleNamespace(
        parse_error=None,
        used_legacy_fallback=False,
        residuals=(),
    )
    legal_op = LegalOperation(
        op_id="replace-9",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "2"), ("section", "9"))),
    )

    class _Corpus:
        def read_source(self, _statute_id: str) -> bytes:
            return b"<body><section><num>9</num></section></body>"

    monkeypatch.setattr(
        frontend_compile,
        "_direct_cited_section_scopes_from_parse_result",
        lambda _result, **_kwargs: None,
    )
    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        lambda _result, diagnostics_out=None: (legal_op,),
    )
    monkeypatch.setattr(frontend_compile, "get_corpus", lambda: _Corpus())
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_parse_result",
        lambda *_args, **_kwargs: parse_result,
    )
    monkeypatch.setattr(
        frontend_compile,
        "normalize_and_compile_ops",
        lambda *_args, **_kwargs: pytest.fail(
            "complete cited scope artifact must not recurse through the full compiler"
        ),
    )
    frontend_compile._cited_scope_cache.clear()
    frontend_compile._cited_scope_source_artifact_cache.clear()
    try:
        result = frontend_compile._compiled_cited_section_scopes(
            cited_id="2018/575",
            amendment_id="1993/1501",
            parent_id="1968/360",
            master=_master(),
        )
    finally:
        frontend_compile._cited_scope_cache.clear()
        frontend_compile._cited_scope_source_artifact_cache.clear()

    assert result == {"9": (None, "2")}


def test_production_cited_scope_lane_projects_exact_legacy_subject(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Legacy residuals may satisfy an exact typed query without recursion."""
    from lawvm.finland import frontend_compile

    parse_result = SimpleNamespace(
        parse_error=None,
        used_legacy_fallback=True,
        residuals=({"kind": "legacy_reference_fallback"},),
    )
    legal_op = LegalOperation(
        op_id="replace-9",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "2"), ("section", "9"))),
    )

    class _Corpus:
        def read_source(self, _statute_id: str) -> bytes:
            return b"<body><section><num>9</num></section></body>"

    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        lambda _result, diagnostics_out=None: (legal_op,),
    )
    monkeypatch.setattr(frontend_compile, "get_corpus", lambda: _Corpus())
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_parse_result",
        lambda *_args, **_kwargs: parse_result,
    )
    monkeypatch.setattr(
        frontend_compile,
        "normalize_and_compile_ops",
        lambda *_args, **_kwargs: pytest.fail(
            "an exact legacy typed scope must not recurse through the full compiler"
        ),
    )
    frontend_compile.clear_cited_scope_caches()
    frontend_compile._cited_scope_source_artifact_cache.clear()
    try:
        result = frontend_compile._compiled_cited_section_scopes(
            cited_id="2018/575",
            amendment_id="1993/1501",
            parent_id="1968/360",
            master=_master(),
            required_sections=("9",),
        )
    finally:
        frontend_compile.clear_cited_scope_caches()
        frontend_compile._cited_scope_source_artifact_cache.clear()

    assert result == {"9": (None, "2")}


def test_production_cited_scope_artifact_projects_legacy_live_unique_subject(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unscoped fallback op may use the exact live-unique artifact lane."""
    from lawvm.finland import frontend_compile

    parse_result = SimpleNamespace(
        parse_error=None,
        used_legacy_fallback=True,
        residuals=({"kind": "legacy_reference_fallback"},),
    )
    legal_op = LegalOperation(
        op_id="replace-9",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "9"),)),
    )

    class _Corpus:
        def read_source(self, _statute_id: str) -> bytes:
            return b"<body><section><num>9</num></section></body>"

    monkeypatch.setattr(
        frontend_compile,
        "_direct_cited_section_scopes_from_parse_result",
        lambda _result, **_kwargs: None,
    )
    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        lambda _result, diagnostics_out=None: (legal_op,),
    )
    monkeypatch.setattr(frontend_compile, "get_corpus", lambda: _Corpus())
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_parse_result",
        lambda *_args, **_kwargs: parse_result,
    )
    monkeypatch.setattr(
        frontend_compile,
        "normalize_and_compile_ops",
        lambda *_args, **_kwargs: pytest.fail(
            "the exact live-unique artifact must not recurse through the full compiler"
        ),
    )
    frontend_compile.clear_cited_scope_caches()
    frontend_compile._cited_scope_source_artifact_cache.clear()
    try:
        result = frontend_compile._compiled_cited_section_scopes(
            cited_id="2018/575",
            amendment_id="1993/1501",
            parent_id="1968/360",
            master=_master(),
            required_sections=("9",),
        )
    finally:
        frontend_compile.clear_cited_scope_caches()
        frontend_compile._cited_scope_source_artifact_cache.clear()

    assert result == {"9": (None, "2")}


def test_production_recursive_cited_scope_emits_state_read_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real fallback path must expose its typed dependency observation."""
    from lxml import etree

    from lawvm.finland import frontend_compile

    parse_result = SimpleNamespace(
        parse_error=None,
        used_legacy_fallback=False,
        residuals=(),
        parser_lane="grammar_owned",
    )
    legal_op = LegalOperation(
        op_id="replace-9",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "9"),)),
    )
    recursive_op = _op(section="9", chapter="2")

    class _Corpus:
        def read_source(self, _statute_id: str) -> bytes:
            return b"<body><section><num>9</num></section></body>"

    monkeypatch.setattr(frontend_compile, "get_corpus", lambda: _Corpus())
    monkeypatch.setattr(
        frontend_compile,
        "get_johtolause",
        lambda _source: "Muutetaan 9 § seuraavasti:",
    )
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_parse_result",
        lambda *_args, **_kwargs: parse_result,
    )
    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        lambda _result, diagnostics_out=None: (legal_op,),
    )
    monkeypatch.setattr(
        frontend_compile,
        "parse_corpus_xml",
        lambda _source: etree.fromstring(b"<body><section><num>9</num></section></body>"),
    )
    monkeypatch.setattr(frontend_compile, "_tree_title", lambda _tree: "")
    monkeypatch.setattr(
        "lawvm.finland.source_model.AmendmentSourceModel.from_tree",
        lambda *_args, **_kwargs: SimpleNamespace(),
    )
    monkeypatch.setattr(
        frontend_compile,
        "normalize_and_compile_ops",
        lambda *_args, **_kwargs: SimpleNamespace(output=(recursive_op,)),
    )

    accounts: list[CitedScopeStateReadAccount] = []
    frontend_compile.clear_cited_scope_caches()
    frontend_compile._cited_scope_source_artifact_cache.clear()
    try:
        with frontend_compile.cited_scope_reference_only():
            with frontend_compile.cited_scope_state_read_account_capture(accounts):
                result = frontend_compile._compiled_cited_section_scopes(
                    cited_id="2018/575",
                    amendment_id="1993/1501",
                    parent_id="1968/360",
                    master=_master(),
                    required_sections=("9",),
                )
    finally:
        frontend_compile.clear_cited_scope_caches()
        frontend_compile._cited_scope_source_artifact_cache.clear()

    assert result == {"9": (None, "2")}
    assert len(accounts) == 1
    account = accounts[0]
    assert account.fallback_family == "typed_recursive_compiler"
    assert account.request_scope == "exact"
    assert account.requested_sections == ("9",)
    assert account.resolved_sections == ("9",)
    assert account.operation_identity_status == "complete"
    assert set(account.read_domains) == {
        "live_topology",
        "recursive_compiler",
        "source_bytes",
        "source_model",
        "source_parser",
        "typed_operations",
    }
    assert CitedScopeStateReadAccount.from_bytes(account.canonical_bytes()) == account


def test_production_cited_scope_lane_keeps_safe_fact_around_unsupported_section(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The production query admits an exact safe subject, not the residual."""
    from lawvm.finland import frontend_compile

    parse_result = SimpleNamespace(
        parse_error=None,
        used_legacy_fallback=False,
        residuals=(),
    )
    legal_ops = (
        LegalOperation(
            op_id="replace-9",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "9"),)),
        ),
        LegalOperation(
            op_id="move-10",
            sequence=2,
            action=StructuralAction.MOVE,
            target=LegalAddress(path=(("section", "10"),)),
            destination=LegalAddress(path=(("chapter", "3"),)),
        ),
    )

    class _Corpus:
        def read_source(self, _statute_id: str) -> bytes:
            return b"<body><section><num>10</num></section></body>"

    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="9", children=()),
                        IRNode(kind=IRNodeKind.SECTION, label="10", children=()),
                    ),
                ),
            ),
        )
    )
    monkeypatch.setattr(
        frontend_compile,
        "_direct_cited_section_scopes_from_parse_result",
        lambda _result, **_kwargs: None,
    )
    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        lambda _result, diagnostics_out=None: legal_ops,
    )
    monkeypatch.setattr(frontend_compile, "get_corpus", lambda: _Corpus())
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_parse_result",
        lambda *_args, **_kwargs: parse_result,
    )
    monkeypatch.setattr(
        frontend_compile,
        "normalize_and_compile_ops",
        lambda *_args, **_kwargs: pytest.fail(
            "a safe requested section must not enter the residual compiler"
        ),
    )
    frontend_compile.clear_cited_scope_caches()
    frontend_compile._cited_scope_source_artifact_cache.clear()
    try:
        result = frontend_compile._compiled_cited_section_scopes(
            cited_id="2018/575",
            amendment_id="1993/1501",
            parent_id="1968/360",
            master=master,
            required_sections=("9",),
        )
    finally:
        frontend_compile.clear_cited_scope_caches()
        frontend_compile._cited_scope_source_artifact_cache.clear()

    assert result == {"9": (None, "2")}


def test_production_cited_scope_lane_keeps_safe_fact_around_topology_residual(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A missing cited subject does not poison a proven sibling subject."""
    from lawvm.finland import frontend_compile

    parse_result = SimpleNamespace(
        parse_error=None,
        used_legacy_fallback=False,
        residuals=(),
    )
    legal_ops = (
        LegalOperation(
            op_id="replace-9",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "9"),)),
        ),
        LegalOperation(
            op_id="replace-10",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "10"),)),
        ),
    )

    class _Corpus:
        def read_source(self, _statute_id: str) -> bytes:
            return b"<body><section><num>10</num></section></body>"

    monkeypatch.setattr(
        frontend_compile,
        "_direct_cited_section_scopes_from_parse_result",
        lambda _result, **_kwargs: None,
    )
    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        lambda _result, diagnostics_out=None: legal_ops,
    )
    monkeypatch.setattr(frontend_compile, "get_corpus", lambda: _Corpus())
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_parse_result",
        lambda *_args, **_kwargs: parse_result,
    )
    monkeypatch.setattr(
        frontend_compile,
        "normalize_and_compile_ops",
        lambda *_args, **_kwargs: pytest.fail(
            "a topology-safe requested section must not enter the residual compiler"
        ),
    )
    frontend_compile.clear_cited_scope_caches()
    frontend_compile._cited_scope_source_artifact_cache.clear()
    try:
        result = frontend_compile._compiled_cited_section_scopes(
            cited_id="2018/575",
            amendment_id="1993/1501",
            parent_id="1968/360",
            master=_master(section="9"),
            required_sections=("9",),
        )
    finally:
        frontend_compile.clear_cited_scope_caches()
        frontend_compile._cited_scope_source_artifact_cache.clear()

    assert result == {"9": (None, "2")}


def test_cited_scope_topology_residual_rejects_mixed_dependence_envelope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mixed source/body and live facts stay on the recursive authority lane."""
    from lawvm.finland import frontend_compile

    artifact = CitedVersionScopeArtifact(
        cited_id="2018/575",
        source_sha256="sha256:source",
        facts=(
            CitedScopeFact(
                section="9",
                part=None,
                chapter=None,
                operation="replace",
                dependence="state_bound_live_unique",
            ),
            CitedScopeFact(
                section="10",
                part=None,
                chapter="2",
                operation="insert",
                dependence="source_body_unique",
            ),
            CitedScopeFact(
                section="11",
                part=None,
                chapter=None,
                operation="replace",
                dependence="state_bound_live_unique",
            ),
        ),
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="9", children=()),
                        IRNode(kind=IRNodeKind.SECTION, label="10", children=()),
                    ),
                ),
            ),
        )
    )
    parse_result = SimpleNamespace(
        parse_error=None,
        used_legacy_fallback=False,
        residuals=(),
    )
    monkeypatch.setattr(
        frontend_compile.CitedVersionScopeArtifact,
        "from_legal_operations",
        classmethod(lambda cls, **_kwargs: artifact),
    )
    frontend_compile._cited_scope_source_artifact_cache.clear()
    try:
        result = frontend_compile._cited_scope_artifact_projection(
            cited_id="2018/575",
            source_bytes=b"source",
            parse_result=cast(ClauseParseResult, parse_result),
            master=master,
            legal_ops=(),
            parent_id="1968/360",
            parse_totality_policy_key="off",
            required_sections=("9",),
        )
    finally:
        frontend_compile._cited_scope_source_artifact_cache.clear()

    assert result is None


def test_complete_cited_scope_artifact_declines_missing_exact_subject(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A complete artifact cannot answer a section it does not contain."""
    from lawvm.finland import frontend_compile

    parse_result = SimpleNamespace(
        parse_error=None,
        used_legacy_fallback=False,
        residuals=(),
    )
    legal_op = LegalOperation(
        op_id="replace-9",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "2"), ("section", "9"))),
    )
    artifact = CitedVersionScopeArtifact.from_legal_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(legal_op,),
    )
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_scope_source_artifact",
        lambda **_kwargs: artifact,
    )

    result = frontend_compile._cited_scope_artifact_projection(
        cited_id="2018/575",
        source_bytes=b"source",
        parse_result=cast(ClauseParseResult, parse_result),
        master=_master(),
        legal_ops=(legal_op,),
        parent_id="1968/360",
        parse_totality_policy_key="off",
        required_sections=("10",),
    )

    assert result is None


def test_production_cited_scope_capture_retains_complete_query_product(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real projection seam can retain its complete query account for shadowing."""
    from lawvm.finland import frontend_compile

    parse_result = SimpleNamespace(
        parse_error=None,
        used_legacy_fallback=False,
        residuals=(),
    )
    legal_op = LegalOperation(
        op_id="replace-9",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "2"), ("section", "9"))),
    )
    products: list[CitedScopeQueryProduct] = []
    frontend_compile._cited_scope_source_artifact_cache.clear()
    try:
        with frontend_compile.cited_scope_query_product_capture(products):
            result = frontend_compile._cited_scope_artifact_projection(
                cited_id="2018/575",
                source_bytes=b"source",
                parse_result=cast(ClauseParseResult, parse_result),
                master=_master(),
                legal_ops=(legal_op,),
                parent_id="1968/360",
                parse_totality_policy_key="off",
                required_sections=("9",),
            )
    finally:
        frontend_compile._cited_scope_source_artifact_cache.clear()

    assert result == {"9": (None, "2")}
    assert len(products) == 1
    product = products[0]
    assert isinstance(product, CitedScopeQueryProduct)
    assert product.scope_map == result
    assert product.query_batch.all_resolved
    assert product.query_batch.dependency_certificate is not None
    assert product.query_batch.dependency_certificate.requested_sections == ("9",)
    assert product.digest


def test_production_cited_scope_capture_retains_typed_source_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A grammar-owned parse carries its detached source roots into shadow data."""
    from lawvm.finland import frontend_compile
    from lawvm.finland.johtolause.api import parse_clause

    parse_result = parse_clause("Muutetaan 2 § seuraavasti:")
    legal_op = LegalOperation(
        op_id="replace-9",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "2"), ("section", "9"))),
    )
    products: list[CitedScopeQueryProduct] = []
    frontend_compile._cited_scope_source_artifact_cache.clear()
    try:
        with frontend_compile.cited_scope_query_product_capture(products):
            result = frontend_compile._cited_scope_artifact_projection(
                cited_id="2018/575",
                source_bytes=b"source",
                parse_result=parse_result,
                master=_master(),
                legal_ops=(legal_op,),
                parent_id="1968/360",
                parse_totality_policy_key="off",
                required_sections=("9",),
            )
    finally:
        frontend_compile._cited_scope_source_artifact_cache.clear()

    assert result == {"9": (None, "2")}
    assert len(products) == 1
    product = products[0]
    account = product.source_account
    assert account is not None
    assert account.complete
    assert account.operation_count == 1
    assert account.finding_count == 0
    assert account.residual_count == 0
    assert account.lowering_diagnostic_count == 0
    assert account.totality_status == "off"
    assert account.digest
    assert CitedScopeSourceAccount.from_bytes(account.canonical_bytes()) == account
    assert CitedScopeQueryProduct.from_bytes(product.canonical_bytes()) == product
    codec = CitedScopeQueryProductCodec()
    assert codec.decode(codec.encode(product)) == product


def test_cited_scope_query_product_cache_serves_only_after_fresh_admission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A qualified product skips parsing on an equivalent immutable state."""
    from lawvm.finland import frontend_compile
    from lawvm.finland.johtolause.api import parse_clause

    source_bytes = b"<body><section><num>9</num></section></body>"
    parse_result = parse_clause("Muutetaan 2 luvun 9 § seuraavasti:")
    legal_op = LegalOperation(
        op_id="replace-9",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "2"), ("section", "9"))),
    )

    class _Corpus:
        def read_source(self, _statute_id: str) -> bytes:
            return source_bytes

    monkeypatch.setattr(frontend_compile, "get_corpus", lambda: _Corpus())
    monkeypatch.setattr(
        frontend_compile,
        "get_johtolause",
        lambda _source: "Muutetaan 2 luvun 9 § seuraavasti:",
    )
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_parse_result",
        lambda *_args, **_kwargs: parse_result,
    )
    monkeypatch.setattr(
        frontend_compile,
        "_direct_cited_section_scopes_from_parse_result",
        lambda _result, **_kwargs: None,
    )
    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        lambda _result, diagnostics_out=None: (legal_op,),
    )
    monkeypatch.setattr(
        frontend_compile,
        "normalize_and_compile_ops",
        lambda *_args, **_kwargs: pytest.fail(
            "complete cached cited scope must not invoke recursive compilation"
        ),
    )

    cache = frontend_compile.CitedScopeQueryProductCache(max_entries=2)
    products: list[CitedScopeQueryProduct] = []
    frontend_compile.clear_cited_scope_caches()
    frontend_compile._cited_scope_source_artifact_cache.clear()
    try:
        with frontend_compile.cited_scope_query_product_cache_scope(cache):
            with frontend_compile.cited_scope_query_product_capture(products):
                first = frontend_compile._compiled_cited_section_scopes(
                    cited_id="2018/575",
                    amendment_id="1993/1501",
                    parent_id="1968/360",
                    master=_master(),
                    required_sections=("9",),
                )
        assert first == {"9": (None, "2")}
        assert len(products) == 1
        assert len(cache.entries) == 1
        assert tuple(cache.entries)[0].topology_digest == cited_scope_topology_digest(
            _master().provision_index
        )

        frontend_compile.clear_cited_scope_caches()
        monkeypatch.setattr(
            frontend_compile,
            "get_johtolause",
            lambda _source: pytest.fail("cache hit must not parse cited prose"),
        )
        monkeypatch.setattr(
            frontend_compile,
            "_cached_cited_parse_result",
            lambda *_args, **_kwargs: pytest.fail("cache hit must not parse cited source"),
        )
        current_master = _master()
        current_digest = CitedScopeTopologyDigest(
            digest=cited_scope_topology_digest(current_master.provision_index),
            provision_index_identity=id(current_master.provision_index),
        )
        with frontend_compile.cited_scope_query_product_cache_scope(cache):
            assert frontend_compile._admit_cited_scope_query_product(
                product=products[0],
                cited_id="2018/575",
                master=current_master,
                topology_digest=current_digest,
                required_sections=("9",),
            ) == {"9": (None, "2")}
            second = frontend_compile._compiled_cited_section_scopes(
                cited_id="2018/575",
                amendment_id="1993/1501",
                parent_id="1968/360",
                # A new ReplayState has a different live index identity but the
                # same canonical topology; admission must re-project it rather
                # than relying on positional/object identity.
                master=current_master,
                required_sections=("9",),
            )
        assert second == first
    finally:
        frontend_compile.clear_cited_scope_caches()
        frontend_compile._cited_scope_source_artifact_cache.clear()


def test_cited_scope_query_product_cache_rejects_changed_topology(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A topology digest mismatch falls back to the incumbent source lane."""
    from lawvm.finland import frontend_compile
    from lawvm.finland.johtolause.api import parse_clause

    source_bytes = b"<body><section><num>9</num></section></body>"
    parse_result = parse_clause("Muutetaan 2 luvun 9 § seuraavasti:")
    legal_op = LegalOperation(
        op_id="replace-9",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "2"), ("section", "9"))),
    )

    class _Corpus:
        def read_source(self, _statute_id: str) -> bytes:
            return source_bytes

    seen_parse = 0

    def _get_johtolause(_source: bytes) -> str:
        nonlocal seen_parse
        seen_parse += 1
        return "Muutetaan 2 luvun 9 § seuraavasti:"

    monkeypatch.setattr(frontend_compile, "get_corpus", lambda: _Corpus())
    monkeypatch.setattr(frontend_compile, "get_johtolause", _get_johtolause)
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_parse_result",
        lambda *_args, **_kwargs: parse_result,
    )
    monkeypatch.setattr(
        frontend_compile,
        "_direct_cited_section_scopes_from_parse_result",
        lambda _result, **_kwargs: None,
    )
    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        lambda _result, diagnostics_out=None: (legal_op,),
    )
    cache = frontend_compile.CitedScopeQueryProductCache(max_entries=2)
    frontend_compile.clear_cited_scope_caches()
    frontend_compile._cited_scope_source_artifact_cache.clear()
    try:
        seed_master = _master()
        with frontend_compile.cited_scope_query_product_cache_scope(cache):
            # Seed through the production artifact projection seam without
            # the evidence-list capture; cache qualification must own the
            # source account when its context is explicitly enabled.
            frontend_compile._cited_scope_artifact_projection(
                cited_id="2018/575",
                source_bytes=source_bytes,
                parse_result=parse_result,
                master=seed_master,
                legal_ops=(legal_op,),
                parent_id="1968/360",
                parse_totality_policy_key="off",
                required_sections=("9",),
                topology_digest=CitedScopeTopologyDigest(
                    digest=cited_scope_topology_digest(seed_master.provision_index),
                    provision_index_identity=id(seed_master.provision_index),
                ),
            )
        assert len(cache.entries) == 1
        monkeypatch.setattr(
            frontend_compile,
            "_cited_scope_artifact_projection",
            lambda **_kwargs: None,
        )
        monkeypatch.setattr(
            frontend_compile,
            "_cited_scope_preflight_has_candidate",
            lambda **_kwargs: False,
        )
        frontend_compile.clear_cited_scope_caches()
        with frontend_compile.cited_scope_query_product_cache_scope(cache):
            result = frontend_compile._compiled_cited_section_scopes(
                cited_id="2018/575",
                amendment_id="1993/1501",
                parent_id="1968/360",
                master=_master(chapter="3"),
                required_sections=("9",),
            )
    finally:
        frontend_compile.clear_cited_scope_caches()
        frontend_compile._cited_scope_source_artifact_cache.clear()

    assert result == {}
    assert seen_parse == 1


def test_cited_scope_capture_retains_source_account_projection_residual(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unsupported account projection is visible, never silently omitted."""
    from lawvm.finland import frontend_compile
    from lawvm.finland.johtolause.api import parse_clause

    parse_result = parse_clause("Muutetaan 2 § seuraavasti:")
    # ClauseParseResult is intentionally mutable at this legacy parser waist;
    # the production account builder must reject the untyped diagnostic rather
    # than serializing it by repr or dropping it.
    parse_result.lowering_diagnostics = (object(),)
    legal_op = LegalOperation(
        op_id="replace-9",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "2"), ("section", "9"))),
    )
    products: list[CitedScopeQueryProduct] = []
    frontend_compile._cited_scope_source_artifact_cache.clear()
    try:
        with frontend_compile.cited_scope_query_product_capture(products):
            result = frontend_compile._cited_scope_artifact_projection(
                cited_id="2018/575",
                source_bytes=b"source",
                parse_result=parse_result,
                master=_master(),
                legal_ops=(legal_op,),
                parent_id="1968/360",
                parse_totality_policy_key="off",
                required_sections=("9",),
            )
    finally:
        frontend_compile._cited_scope_source_artifact_cache.clear()

    assert result == {"9": (None, "2")}
    assert len(products) == 1
    product = products[0]
    assert product.source_account is None
    residual = product.source_account_residual
    assert isinstance(residual, CitedScopeSourceAccountResidual)
    assert residual.reason_code == "FI_CITED_SCOPE_SOURCE_ACCOUNT_PROJECTION_DECLINED"
    assert residual.error_type == "TypeError"
    assert residual.digest
    assert (
        CitedScopeSourceAccountResidual.from_bytes(residual.canonical_bytes())
        == residual
    )
    assert CitedScopeQueryProduct.from_bytes(product.canonical_bytes()) == product


def test_cited_scope_source_account_codecs_reject_noncanonical_or_unknown_wire() -> None:
    source = CitedScopeSourceAccount.from_projections(
        source_bytes=b"source",
        parser_lane="grammar_owned",
        parse_error=None,
        operation_projections=(),
        finding_projections=(),
        residual_kinds=(),
        lowering_projections=(),
        coverage_projection=None,
        phase_surface_projection=None,
        totality_status="off",
        complete=True,
    )
    wire = dict(source.to_wire())
    wire["unexpected"] = True
    with pytest.raises(ValueError, match="fields do not match schema"):
        CitedScopeSourceAccount.from_bytes(
            json.dumps(wire, sort_keys=True, separators=(",", ":")).encode()
        )

    residual = CitedScopeSourceAccountResidual(
        source_sha256="sha256:" + "a" * 64,
        source_byte_length=1,
        reason_code="TEST_DECLINED",
        error_type="TypeError",
        message="unsupported projection",
    )
    noncanonical = json.dumps(
        dict(residual.to_wire()),
        sort_keys=True,
        separators=(",", ": "),
    ).encode()
    with pytest.raises(ValueError, match="canonically encoded"):
        CitedScopeSourceAccountResidual.from_bytes(noncanonical)


def test_cited_scope_query_product_codec_rejects_unknown_wire() -> None:
    artifact = CitedVersionScopeArtifact.from_operations(
        cited_id="2018/575",
        source_bytes=b"source",
        operations=(_op(),),
    )
    projection = project_cited_scope_artifact(
        artifact,
        provision_index=_master().provision_index,
    )
    batch = CitedScopeQueryBatch.from_projection(artifact, projection, ("9",))
    product = CitedScopeQueryProduct(
        artifact=artifact,
        projection=projection,
        query_batch=batch,
    )
    wire = dict(product.to_wire())
    wire["unexpected"] = True
    with pytest.raises(ValueError, match="fields do not match schema"):
        CitedScopeQueryProduct.from_bytes(
            json.dumps(wire, sort_keys=True, separators=(",", ":")).encode()
        )
    duplicate = product.canonical_bytes().replace(
        b'"schema":"lawvm.fi.cited_scope_query_product.v1"',
        b'"schema":"lawvm.fi.cited_scope_query_product.v1",'
        b'"schema":"lawvm.fi.cited_scope_query_product.v1"',
        1,
    )
    with pytest.raises(ValueError, match="duplicate JSON key"):
        CitedScopeQueryProduct.from_bytes(duplicate)


def test_detached_cited_scope_artifact_reused_across_live_state_snapshots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The source-only artifact is built once; topology is still revalidated."""
    from lawvm.finland import frontend_compile

    parse_result = SimpleNamespace(
        parse_error=None,
        used_legacy_fallback=False,
        residuals=(),
    )
    legal_op = LegalOperation(
        op_id="replace-9",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(('chapter', '2'), ('section', '9'))),
    )
    original_builder = CitedVersionScopeArtifact.from_legal_operations
    build_calls = 0

    def _build_once(
        cls: type[CitedVersionScopeArtifact],
        *,
        cited_id: str,
        source_bytes: bytes | None,
        operations: Iterable[LegalOperation],
        body_chapter_scopes: Mapping[tuple[str, str | None], str] | None = None,
    ) -> CitedVersionScopeArtifact:
        nonlocal build_calls
        build_calls += 1
        return original_builder(
            cited_id=cited_id,
            source_bytes=source_bytes,
            operations=operations,
            body_chapter_scopes=body_chapter_scopes,
        )

    monkeypatch.setattr(
        CitedVersionScopeArtifact,
        "from_legal_operations",
        classmethod(_build_once),
    )
    frontend_compile._cited_scope_source_artifact_cache.clear()
    try:
        first = frontend_compile._cited_scope_artifact_projection(
            cited_id="2018/575",
            source_bytes=b"source",
            parse_result=cast(ClauseParseResult, parse_result),
            master=_master(),
            legal_ops=(legal_op,),
            parent_id="1968/360",
            parse_totality_policy_key="off",
        )
        second = frontend_compile._cited_scope_artifact_projection(
            cited_id="2018/575",
            source_bytes=b"source",
            parse_result=cast(ClauseParseResult, parse_result),
            master=_master(),
            legal_ops=(legal_op,),
            parent_id="1968/360",
            parse_totality_policy_key="off",
        )
    finally:
        frontend_compile._cited_scope_source_artifact_cache.clear()

    assert first == {"9": (None, "2")}
    assert second == first
    assert build_calls == 1


def test_production_cited_scope_lane_uses_unique_source_body_for_whole_insert(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The source-body witness must be live on the real cited-scope path."""
    from lawvm.finland import frontend_compile

    parse_result = SimpleNamespace(
        parse_error=None,
        used_legacy_fallback=False,
        residuals=(),
    )
    legal_op = LegalOperation(
        op_id="insert-9",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "9"),)),
    )

    class _Corpus:
        def read_source(self, _statute_id: str) -> bytes:
            return (
                b"<body><chapter><num>2</num><section><num>9</num>"
                b"<content>new</content></section></chapter></body>"
            )

    extract_calls = 0

    def _extract(
        _result: object,
        diagnostics_out: list[object] | None = None,
    ) -> tuple[LegalOperation, ...]:
        nonlocal extract_calls
        extract_calls += 1
        return (legal_op,)

    monkeypatch.setattr(
        frontend_compile,
        "_direct_cited_section_scopes_from_parse_result",
        lambda _result, **_kwargs: None,
    )
    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        _extract,
    )
    monkeypatch.setattr(frontend_compile, "get_corpus", lambda: _Corpus())
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_parse_result",
        lambda *_args, **_kwargs: parse_result,
    )
    monkeypatch.setattr(
        frontend_compile,
        "normalize_and_compile_ops",
        lambda *_args, **_kwargs: pytest.fail(
            "complete source-body scope artifact must not recurse through the full compiler"
        ),
    )
    frontend_compile._cited_scope_cache.clear()
    try:
        result = frontend_compile._compiled_cited_section_scopes(
            cited_id="2018/575",
            amendment_id="1993/1501",
            parent_id="1968/360",
            master=_master(),
        )
    finally:
        frontend_compile._cited_scope_cache.clear()

    assert result == {"9": (None, "2")}
    assert extract_calls == 1


def test_cited_source_body_chapter_facts_reuse_detached_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Repeated exact-state queries reuse facts without retaining an XML root."""
    from lawvm.finland import frontend_compile

    source_bytes = (
        b"<body><chapter><num>2</num><section><num>9</num></section>"
        b"</chapter></body>"
    )
    ambiguous_bytes = (
        b"<body><chapter><num>1</num><section><num>9</num></section></chapter>"
        b"<chapter><num>2</num><section><num>9</num></section></chapter></body>"
    )
    parse_calls = 0
    structure_calls = 0
    original_parse = frontend_compile.parse_corpus_xml
    from lawvm.finland.source_model import AmendmentSourceModel

    original_structure_index = AmendmentSourceModel.body_structure_wrapper_index

    def _parse(raw: bytes) -> object:
        nonlocal parse_calls
        parse_calls += 1
        return original_parse(raw)

    monkeypatch.setattr(frontend_compile, "parse_corpus_xml", _parse)

    def _structure_index(self: AmendmentSourceModel) -> object:
        nonlocal structure_calls
        structure_calls += 1
        return original_structure_index(self)

    monkeypatch.setattr(
        AmendmentSourceModel,
        "body_structure_wrapper_index",
        _structure_index,
    )
    frontend_compile._cited_source_body_chapter_cache.clear()
    try:
        first = frontend_compile._cached_cited_source_body_chapter_facts(
            cited_id="2018/575",
            source_bytes=source_bytes,
        )
        second = frontend_compile._cached_cited_source_body_chapter_facts(
            cited_id="2018/575",
            source_bytes=source_bytes,
        )
        ambiguous = frontend_compile._cached_cited_source_body_chapter_facts(
            cited_id="2018/575",
            source_bytes=ambiguous_bytes,
        )
    finally:
        frontend_compile._cited_source_body_chapter_cache.clear()

    assert parse_calls == 2
    assert structure_calls == 2
    assert first is second
    assert tuple((fact.section, fact.chapter) for fact in first) == (("9", "2"),)
    assert ambiguous == ()
    assert all(not hasattr(fact, "muutos_tree") for fact in first)


def test_renumber_destination_scope_projection_uses_typed_migration_and_body_witness(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A bare destination is projected only with all three proof links."""
    from lawvm.finland import frontend_compile

    operation = LegalOperation(
        op_id="renumber-9",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(
            path=(
                ("part", "1"),
                ("chapter", "2"),
                ("section", "3"),
            )
        ),
        destination=LegalAddress(path=(("section", "9"),)),
    )
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_source_body_chapter_facts",
        lambda **_kwargs: (
            frontend_compile._CitedSourceBodyChapterFact(
                section="9",
                chapter="2",
                part="1",
            ),
        ),
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="2",
                            children=(
                                IRNode(kind=IRNodeKind.SECTION, label="3", children=()),
                                IRNode(kind=IRNodeKind.SECTION, label="9", children=()),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )

    assert frontend_compile._renumber_destination_cited_section_scopes(
        cited_id="2019/371",
        source_bytes=b"source",
        legal_ops=(operation,),
        master=master,
        required_sections=("9",),
    ) == {"9": ("1", "2")}
    assert frontend_compile._renumber_destination_cited_section_scopes(
        cited_id="2019/371",
        source_bytes=b"source",
        legal_ops=(operation,),
        master=master,
        required_sections=("9", "10"),
    ) is None


def test_renumber_destination_scope_projection_declines_incomplete_parent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.finland import frontend_compile

    operation = LegalOperation(
        op_id="renumber-9",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("part", "1"), ("section", "3"))),
        destination=LegalAddress(path=(("section", "9"),)),
    )
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_source_body_chapter_facts",
        lambda **_kwargs: (
            frontend_compile._CitedSourceBodyChapterFact(
                section="9",
                chapter="2",
                part="1",
            ),
        ),
    )
    assert frontend_compile._renumber_destination_cited_section_scopes(
        cited_id="2019/371",
        source_bytes=b"source",
        legal_ops=(operation,),
        master=_master(),
        required_sections=("9",),
    ) is None


def test_renumber_destination_scope_projection_declines_missing_live_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A detached destination fact cannot invent an absent renumber source."""
    from lawvm.finland import frontend_compile

    operation = LegalOperation(
        op_id="renumber-9",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(
            path=(
                ("part", "1"),
                ("chapter", "2"),
                ("section", "3"),
            )
        ),
        destination=LegalAddress(path=(("section", "9"),)),
    )
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_source_body_chapter_facts",
        lambda **_kwargs: (
            frontend_compile._CitedSourceBodyChapterFact(
                section="9",
                chapter="2",
                part="1",
            ),
        ),
    )

    assert frontend_compile._renumber_destination_cited_section_scopes(
        cited_id="2019/371",
        source_bytes=b"source",
        legal_ops=(operation,),
        master=_master(),
        required_sections=("9",),
    ) is None


def test_partial_cited_scope_cache_is_subject_scoped_and_keeps_blocked_request_on_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A safe partial map must never answer a different blocked section."""
    from lawvm.finland import frontend_compile

    parse_result = SimpleNamespace(
        parse_error=None,
        used_legacy_fallback=False,
        residuals=(),
        parsed_ops=[SimpleNamespace(chapter="", part="")],
    )
    legal_ops = (
        LegalOperation(
            op_id="replace-9",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "9"),)),
        ),
        LegalOperation(
            op_id="insert-10",
            sequence=2,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "10"),)),
        ),
    )

    class _Corpus:
        def read_source(self, _statute_id: str) -> bytes:
            return b"<body><section><num>10</num></section></body>"

    monkeypatch.setattr(
        frontend_compile,
        "_direct_cited_section_scopes_from_parse_result",
        lambda _result, **_kwargs: None,
    )
    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        lambda _result, diagnostics_out=None: legal_ops,
    )
    monkeypatch.setattr(frontend_compile, "get_corpus", lambda: _Corpus())
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_parse_result",
        lambda *_args, **_kwargs: parse_result,
    )

    fallback_calls = 0

    def _fallback(*_args: object, **_kwargs: object) -> SimpleNamespace:
        nonlocal fallback_calls
        fallback_calls += 1
        return SimpleNamespace(output=())

    monkeypatch.setattr(
        frontend_compile,
        "normalize_and_compile_ops",
        _fallback,
    )
    frontend_compile.clear_cited_scope_caches()
    frontend_compile._cited_scope_source_artifact_cache.clear()
    try:
        safe = frontend_compile._compiled_cited_section_scopes(
            cited_id="2018/575",
            amendment_id="1993/1501",
            parent_id="1968/360",
            master=_master(),
            required_sections=("9",),
        )
        blocked = frontend_compile._compiled_cited_section_scopes(
            cited_id="2018/575",
            amendment_id="1993/1501",
            parent_id="1968/360",
            master=_master(),
            required_sections=("10",),
        )
    finally:
        frontend_compile.clear_cited_scope_caches()
        frontend_compile._cited_scope_source_artifact_cache.clear()

    assert safe == {"9": (None, "2")}
    assert blocked == {}
    assert fallback_calls == 1


def test_cited_scope_recursive_lane_reuses_typed_operation_product(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fallback compiler receives the same typed extraction product."""
    from lawvm.finland import frontend_compile

    parse_result = SimpleNamespace(
        parse_error=None,
        used_legacy_fallback=False,
        residuals=(),
    )
    legal_op = LegalOperation(
        op_id="replace-9",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "9"),)),
    )
    extracted = 0
    observed: dict[str, object] = {}

    def _extract(
        _result: object,
        diagnostics_out: list[object] | None = None,
    ) -> tuple[LegalOperation, ...]:
        nonlocal extracted
        extracted += 1
        return (legal_op,)

    def _preflight(**kwargs: object) -> bool:
        observed["preflight_ops"] = kwargs["legal_ops"]
        return True

    def _normalize(*_args: object, **kwargs: object) -> SimpleNamespace:
        observed["product"] = kwargs["precomputed_legal_operation_product"]
        return SimpleNamespace(
            output=(
                SimpleNamespace(
                    op_type=OpType.REPLACE,
                    target_cols=SimpleNamespace(
                        target_unit_kind="section",
                        target_section="9",
                        target_part=None,
                        target_chapter="2",
                    )
                ),
            )
        )

    class _Corpus:
        def read_source(self, _statute_id: str) -> bytes:
            return b"<body><chapter><num>2</num><section><num>9</num></section></chapter></body>"

    monkeypatch.setattr(frontend_compile, "get_corpus", lambda: _Corpus())
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_parse_result",
        lambda *_args, **_kwargs: parse_result,
    )
    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        _extract,
    )
    monkeypatch.setattr(
        frontend_compile,
        "_direct_cited_section_scopes_from_parse_result",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        frontend_compile,
        "_cited_scope_artifact_projection",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        frontend_compile,
        "_cited_scope_preflight_has_candidate",
        _preflight,
    )
    monkeypatch.setattr(frontend_compile, "normalize_and_compile_ops", _normalize)
    frontend_compile._cited_scope_cache.clear()
    try:
        result = frontend_compile._compiled_cited_section_scopes(
            cited_id="2018/575",
            amendment_id="1993/1501",
            parent_id="1968/360",
            master=_master(),
        )
    finally:
        frontend_compile._cited_scope_cache.clear()

    product = observed["product"]
    assert result == {"9": (None, "2")}
    assert extracted == 1
    assert observed["preflight_ops"] == (legal_op,)
    assert isinstance(product, frontend_compile._LegalOperationProduct)
    assert product.operations == (legal_op,)
    assert product.lowering_diagnostics == ()


def test_cited_scope_reference_only_skips_candidate_lanes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The opt-in shadow lane reaches the incumbent compiler only."""
    from lawvm.finland import frontend_compile

    parse_result = SimpleNamespace(
        parse_error=None,
        used_legacy_fallback=False,
        residuals=(),
    )
    legal_op = LegalOperation(
        op_id="replace-9",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "9"),)),
    )

    class _Corpus:
        def read_source(self, _statute_id: str) -> bytes:
            return b"<body><chapter><num>2</num><section><num>9</num></section></chapter></body>"

    def _normalize(*_args: object, **_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(
            output=(
                SimpleNamespace(
                    op_type=OpType.REPLACE,
                    target_cols=SimpleNamespace(
                        target_unit_kind="section",
                        target_section="9",
                        target_part=None,
                        target_chapter="2",
                    ),
                ),
            )
        )

    monkeypatch.setattr(frontend_compile, "get_corpus", lambda: _Corpus())
    monkeypatch.setattr(
        frontend_compile,
        "_cached_cited_parse_result",
        lambda *_args, **_kwargs: parse_result,
    )
    monkeypatch.setattr(
        frontend_compile,
        "extract_johtolause_legal_ops_from_parse_result",
        lambda *_args, **_kwargs: (legal_op,),
    )
    for name in (
        "_direct_cited_section_scopes_from_parse_result",
        "_cited_scope_artifact_projection",
        "_renumber_destination_cited_section_scopes",
        "_cited_scope_preflight_has_candidate",
    ):
        monkeypatch.setattr(
            frontend_compile,
            name,
            lambda *_args, _name=name, **_kwargs: pytest.fail(
                f"reference-only cited scope invoked candidate lane {_name}"
            ),
        )
    monkeypatch.setattr(frontend_compile, "normalize_and_compile_ops", _normalize)
    frontend_compile.clear_cited_scope_caches()
    try:
        with frontend_compile.cited_scope_reference_only():
            result = frontend_compile._compiled_cited_section_scopes(
                cited_id="2018/575",
                amendment_id="1993/1501",
                parent_id="1968/360",
                master=_master(),
            )
        assert result == {"9": (None, "2")}
        assert not frontend_compile._cited_scope_cache
    finally:
        frontend_compile.clear_cited_scope_caches()


def test_cited_scope_recursive_result_reused_across_subject_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reuse only typed source facts, never a parsed cited-source root."""
    from lawvm.finland import frontend_compile

    source_bytes = (
        b"<body><chapter><num>2</num><section><num>9</num></section>"
        b"</chapter></body>"
    )
    ambiguous_bytes = (
        b"<body><chapter><num>1</num><section><num>9</num></section>"
        b"</chapter><chapter><num>2</num><section><num>9</num></section>"
        b"</chapter></body>"
    )
    parse_calls = 0
    original_parse = frontend_compile.parse_corpus_xml

    def _parse(raw: bytes) -> object:
        nonlocal parse_calls
        parse_calls += 1
        return original_parse(raw)

    monkeypatch.setattr(frontend_compile, "parse_corpus_xml", _parse)
    frontend_compile._cited_source_body_chapter_cache.clear()
    try:
        first = frontend_compile._cached_cited_source_body_chapter_facts(
            cited_id="2018/575",
            source_bytes=source_bytes,
        )
        second = frontend_compile._cached_cited_source_body_chapter_facts(
            cited_id="2018/575",
            source_bytes=source_bytes,
        )
        ambiguous = frontend_compile._cached_cited_source_body_chapter_facts(
            cited_id="2018/575",
            source_bytes=ambiguous_bytes,
        )
    finally:
        frontend_compile._cited_source_body_chapter_cache.clear()

    assert parse_calls == 2
    assert first is second
    assert tuple((fact.section, fact.chapter) for fact in first) == (("9", "2"),)
    assert ambiguous == ()
    assert all(not hasattr(fact, "muutos_tree") for fact in first)
