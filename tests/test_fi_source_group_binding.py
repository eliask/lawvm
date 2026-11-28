"""Falsifiers for FI's evidence-only source-group binding seam."""

from dataclasses import replace
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

from lawvm.core.clause_ast import ClauseAST, RefAmend, ScopedBlock, VerbGroup
from lawvm.core.canonical_intent import (
    ExecutionContract,
    IntentKind,
    NodeTarget,
    OccupancyPolicy,
    Replace,
)
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    OperationSource,
)
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.phase_result import Finding
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.core.promotion_chain_carriers.hashing import canonical_json_hash
from lawvm.finland.execution_subject_adapter import (
    extract_closed_executable_operation,
)
from lawvm.finland.johtolause.api import ClauseParseResult
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp
from lawvm.finland.op_provenance import Parsed
from lawvm.finland.source_group_binding import (
    FI_SOURCE_GROUP_BINDING_QUALIFIED,
    FI_SOURCE_GROUP_BINDING_UNQUALIFIED,
    FiSourceGroupBinding,
    FiSourceGroupExecutionStatus,
    bind_fi_source_groups_to_canonical_stage,
)
from tests.corpus_pin_helpers import replay_xml_for_test

_AMENDMENT_ID = "2026/87"
_CLAUSE = "synthetic typed source group"
_SOURCE_ARTIFACT_HASH = "sha256:" + "a" * 64
_ALLOWED_LEGACY_SOURCE_GROUP_CONSUMER_PATHS = frozenset(
    {
        "core/observation_registry.py",
        "finland/ordinary_candidate_population.py",
        "finland/process_call.py",
        "finland/process_pipeline.py",
        "finland/process_result_builder.py",
        "finland/replay_entrypoint.py",
        "finland/replay_pipeline.py",
        "finland/replay_request.py",
        "finland/source_compilation_plan/amendment_vertical_unavailable.py",
        "finland/source_group_binding.py",
    }
)

def test_legacy_source_group_consumers_are_allowlisted() -> None:
    """Freeze the reviewed A3 legacy-consumer boundary.

    This is intentionally a source-tree ratchet rather than an import-graph
    claim: a new production mention of the legacy proposition must force a
    fresh inventory and disposition before it can become a hidden identity or
    authority seam.
    """

    source_root = Path(__file__).resolve().parents[1] / "src" / "lawvm"
    consumers = {
        path.relative_to(source_root).as_posix()
        for path in source_root.rglob("*.py")
        if (
            "source_group_binding" in path.read_text(encoding="utf-8")
            or "FiSourceGroupBinding" in path.read_text(encoding="utf-8")
        )
    }
    assert consumers <= _ALLOWED_LEGACY_SOURCE_GROUP_CONSUMER_PATHS


def _address(label: str) -> LegalAddress:
    return LegalAddress(path=(("section", label),))


def _ref(
    label: str,
    *,
    span: tuple[int, int],
) -> RefAmend:
    witness = ParseWitness(rule_id="fi.test.section_ref", source_span=span)
    return RefAmend(
        action=StructuralAction.REPLACE,
        target=_address(label),
        source_tokens=span,
        witness_rule_id=witness.rule_id,
        parse_witness=witness,
    )


def _parse(*groups: tuple[RefAmend, ...]) -> ClauseParseResult:
    return ClauseParseResult(
        clause_ast=ClauseAST(
            source_text=_CLAUSE,
            verb_groups=tuple(
                VerbGroup(
                    verb=StructuralAction.REPLACE,
                    nodes=members,
                )
                for members in groups
            ),
        )
    )


def _resolved(
    label: str,
    *,
    span: tuple[int, int],
    op_id: str,
    group_id: str | None = None,
    payload_text: str | None = None,
) -> ResolvedOp:
    witness = ParseWitness(rule_id="fi.test.section_ref", source_span=span)
    source = OperationSource(
        statute_id=_AMENDMENT_ID,
        enacted="2026-01-01",
        effective="2026-02-01",
        raw_text=_CLAUSE,
    )
    payload = IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        text=payload_text or f"replacement section {label}",
    )
    legal_operation = LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=_address(label),
        payload=payload,
        source=source,
        group_id=group_id,
        witness_rule_id=witness.rule_id,
        parse_witness=witness,
    )
    amendment_op = AmendmentOp(
        op_id=op_id,
        op_type=OpType.REPLACE,
        source_statute=_AMENDMENT_ID,
        lo=legal_operation,
    )
    resolved = ResolvedOp(
        op=amendment_op,
        muutos_ir=payload,
        cross_ir=None,
        amend_sub_ir=None,
        target_norm=label,
        target_unit_kind="section",
        op_id=op_id,
        _op_type_seed=OpType.REPLACE,
        _op_source_override=source,
        _target_address_override=_address(label),
        _source_statute_override=_AMENDMENT_ID,
    )
    resolved.intent = Replace(
        kind=IntentKind.REPLACE,
        target=NodeTarget(_address(label)),
        payload=cast(Any, payload),
        contract=ExecutionContract(
            occupancy=OccupancyPolicy.same_slot_replace()
        ),
    )
    from lawvm.finland.scope import (
        source_names_descendant_scope_below_section,
    )

    resolved._source_descendant_scope_result = (
        source_names_descendant_scope_below_section(
            source,
            _address(label),
        )
    )
    resolved._provenance = Parsed(grammar_rule_id="fi.test.section_ref")
    return resolved


def _bind(
    parse_result: ClauseParseResult,
    *canonical: ResolvedOp,
):
    return bind_fi_source_groups_to_canonical_stage(
        parse_result,
        (
            StageResult(
                value=list(canonical),
                coverage=CoverageCertificate(
                    unit="canonical_operations",
                    total=len(canonical),
                    owned=len(canonical),
                ),
            ),
        ),
        amendment_id=_AMENDMENT_ID,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )


def _residual_kinds(result: object) -> set[str]:
    assert isinstance(result, StageResult)
    return {residual.kind for residual in result.residuals}


def test_exact_two_member_binding_is_neutral_and_order_stable() -> None:
    parse_result = _parse(
        (
            _ref("3", span=(0, 2)),
            _ref("4", span=(2, 4)),
        )
    )
    op_3 = _resolved("3", span=(0, 2), op_id="op_0")
    op_4 = _resolved("4", span=(2, 4), op_id="op_1")

    forward = _bind(parse_result, op_3, op_4)
    reordered = _bind(parse_result, op_4, op_3)

    assert not forward.residuals
    assert len(forward.value) == 1
    assert forward.value[0].evidence_id == reordered.value[0].evidence_id
    assert (
        forward.value[0].evidence_id
        == forward.value[0].recompute_evidence_id()
    )
    assert tuple(
        member.canonical_op_id for member in forward.value[0].members
    ) == ("op_0", "op_1")
    assert (
        forward.value[0].execution_status
        is FiSourceGroupExecutionStatus.ATOMICITY_UNPROVED
    )
    assert forward.authority.is_neutral()
    assert not forward.authority.effect_execution_authorization
    assert forward.findings[0].kind == FI_SOURCE_GROUP_BINDING_QUALIFIED
    assert forward.coverage.is_partition()


def test_source_group_binding_rejects_stale_evidence_identity() -> None:
    result = _bind(
        _parse(
            (
                _ref("3", span=(0, 2)),
                _ref("4", span=(2, 4)),
            )
        ),
        _resolved("3", span=(0, 2), op_id="op_0"),
        _resolved("4", span=(2, 4), op_id="op_1"),
    )
    binding = result.value[0]

    with pytest.raises(ValueError, match="evidence_id is stale"):
        replace(binding, evidence_id="sha256:" + "0" * 64)


@pytest.mark.parametrize(
    "field_name",
    ("source_artifact_hash", "source_clause_hash", "source_group_id"),
)
def test_source_group_binding_rejects_malformed_identity_hash(
    field_name: str,
) -> None:
    result = _bind(
        _parse(
            (
                _ref("3", span=(0, 2)),
                _ref("4", span=(2, 4)),
            )
        ),
        _resolved("3", span=(0, 2), op_id="op_0"),
        _resolved("4", span=(2, 4), op_id="op_1"),
    )

    with pytest.raises(
        ValueError,
        match="identities must be exact non-empty canonical strings",
    ):
        replace(result.value[0], **{field_name: "sha256:not-a-digest"})


def test_evidence_id_does_not_depend_on_positional_producer_op_ids() -> None:
    parse_result = _parse(
        (
            _ref("3", span=(0, 2)),
            _ref("4", span=(2, 4)),
        )
    )

    first = _bind(
        parse_result,
        _resolved("3", span=(0, 2), op_id="op_0"),
        _resolved("4", span=(2, 4), op_id="op_1"),
    )
    renamed = _bind(
        parse_result,
        _resolved("3", span=(0, 2), op_id="producer-a"),
        _resolved("4", span=(2, 4), op_id="producer-b"),
    )

    assert first.value[0].evidence_id == renamed.value[0].evidence_id


def test_executable_payload_change_cannot_reuse_binding_evidence_id() -> None:
    parse_result = _parse((_ref("3", span=(0, 2)),))
    original = _resolved("3", span=(0, 2), op_id="op_0")
    changed = replace(
        original,
        muutos_ir=IRNode(
            kind=IRNodeKind.SECTION,
            label="3",
            text="different executable payload",
        ),
    )

    original_result = _bind(parse_result, original)
    changed_result = _bind(parse_result, changed)

    assert original_result.value
    assert (
        not changed_result.value
        or changed_result.value[0].evidence_id
        != original_result.value[0].evidence_id
    )


def test_executable_intent_change_cannot_reuse_binding_evidence_id() -> None:
    parse_result = _parse((_ref("3", span=(0, 2)),))
    original = _resolved("3", span=(0, 2), op_id="op_0")
    changed = replace(original)
    assert isinstance(original.intent, Replace)
    changed.intent = replace(
        original.intent,
        target=NodeTarget(_address("99")),
    )

    original_result = _bind(parse_result, original)
    changed_result = _bind(parse_result, changed)

    assert original_result.value
    assert (
        not changed_result.value
        or changed_result.value[0].evidence_id
        != original_result.value[0].evidence_id
    )


def test_unrepresented_relocation_withholds_ref_amend_binding() -> None:
    changed = _resolved("3", span=(0, 2), op_id="op_0")
    changed._destination_address_override = _address("99")

    result = _bind(
        _parse((_ref("3", span=(0, 2)),)),
        changed,
    )

    assert result.value == ()
    assert (
        "fi_source_group_canonical_relocation_unsupported_by_ref_amend_v1"
        in _residual_kinds(result)
    )


def test_missing_canonical_member_blocks_group_qualification() -> None:
    result = _bind(
        _parse(
            (
                _ref("3", span=(0, 2)),
                _ref("4", span=(2, 4)),
            )
        ),
        _resolved("3", span=(0, 2), op_id="op_0"),
    )

    assert result.value == ()
    assert "fi_source_group_member_missing" in _residual_kinds(result)
    assert result.findings[0].kind == FI_SOURCE_GROUP_BINDING_UNQUALIFIED


def test_surplus_canonical_member_blocks_group_qualification() -> None:
    result = _bind(
        _parse((_ref("3", span=(0, 2)),)),
        _resolved("3", span=(0, 2), op_id="op_0"),
        _resolved("9", span=(4, 6), op_id="op_surplus"),
    )

    assert result.value == ()
    assert "fi_source_group_canonical_member_surplus" in _residual_kinds(
        result
    )


def test_duplicate_canonical_match_is_ambiguous_not_selected() -> None:
    result = _bind(
        _parse((_ref("3", span=(0, 2)),)),
        _resolved("3", span=(0, 2), op_id="op_a"),
        _resolved("3", span=(0, 2), op_id="op_b"),
    )

    assert result.value == ()
    assert {
        "fi_source_group_ambiguous_canonical_member",
        "fi_source_group_member_ambiguous",
    }.issubset(_residual_kinds(result))


def test_duplicate_source_members_are_not_disambiguated_by_position() -> None:
    result = _bind(
        _parse(
            (
                _ref("3", span=(0, 2)),
                _ref("3", span=(0, 2)),
            )
        ),
        _resolved("3", span=(0, 2), op_id="op_0"),
    )

    assert result.value == ()
    assert "fi_source_group_duplicate_source_member" in _residual_kinds(
        result
    )


def test_member_two_mismatch_withholds_entire_binding() -> None:
    result = _bind(
        _parse(
            (
                _ref("3", span=(0, 2)),
                _ref("4", span=(2, 4)),
            )
        ),
        _resolved("3", span=(0, 2), op_id="op_0"),
        _resolved("5", span=(2, 4), op_id="op_wrong"),
    )

    assert result.value == ()
    assert {
        "fi_source_group_member_mismatch",
        "fi_source_group_canonical_member_surplus",
    }.issubset(_residual_kinds(result))
    assert result.coverage.owned == 0
    assert result.coverage.residual == 4
    assert "fi_source_group_binding_withheld" in _residual_kinds(result)


def test_two_distinct_source_groups_never_merge() -> None:
    result = _bind(
        _parse(
            (_ref("3", span=(0, 2)),),
            (_ref("4", span=(2, 4)),),
        ),
        _resolved("4", span=(2, 4), op_id="op_1"),
        _resolved("3", span=(0, 2), op_id="op_0"),
    )

    assert not result.residuals
    assert len(result.value) == 2
    assert result.value[0].source_group_id != result.value[1].source_group_id
    assert [
        [member.canonical_op_id for member in binding.members]
        for binding in result.value
    ] == [["op_0"], ["op_1"]]


def test_scoped_block_is_not_flattened_by_binding_v1() -> None:
    parse_result = ClauseParseResult(
        clause_ast=ClauseAST(
            source_text=_CLAUSE,
            verb_groups=(
                VerbGroup(
                    verb=StructuralAction.REPLACE,
                    nodes=(
                        ScopedBlock(
                            scope=LegalAddress(path=(("chapter", "2"),)),
                            children=(_ref("3", span=(0, 2)),),
                        ),
                    ),
                ),
            ),
        )
    )

    result = _bind(
        parse_result,
        _resolved("3", span=(0, 2), op_id="op_0"),
    )

    assert result.value == ()
    assert "fi_source_group_scoped_block_unsupported" in _residual_kinds(
        result
    )


def test_indistinguishable_source_group_occurrences_fail_closed() -> None:
    member_a = _ref("3", span=(0, 2))
    member_b = _ref("3", span=(0, 2))
    result = _bind(
        _parse((member_a,), (member_b,)),
        _resolved("3", span=(0, 2), op_id="op_a"),
        _resolved("3", span=(0, 2), op_id="op_b"),
    )

    assert result.value == ()
    assert "fi_source_group_occurrence_ambiguous" in _residual_kinds(result)


def test_grammar_group_never_reaches_back_into_operation_group_id() -> None:
    result = _bind(
        _parse((_ref("3", span=(0, 2)),)),
        _resolved(
            "3",
            span=(0, 2),
            op_id="op_0",
            group_id="forbidden-grammar-atomicity",
        ),
    )

    assert result.value == ()
    assert (
        "fi_source_group_canonical_operation_group_id_present"
        in _residual_kinds(result)
    )
    assert result.authority.is_neutral()


def test_late_waist_override_cannot_qualify_compatibility_operation() -> None:
    compatibility_operation = _resolved(
        "3",
        span=(0, 2),
        op_id="op_0",
    )
    executable_override = replace(
        compatibility_operation,
        _op_type_seed=OpType.INSERT,
        _target_address_override=_address("99"),
    )

    result = _bind(
        _parse((_ref("3", span=(0, 2)),)),
        executable_override,
    )

    assert result.value == ()
    assert "fi_source_group_canonical_action_parity_mismatch" in (
        _residual_kinds(result)
    )


def test_upstream_canonical_stage_residual_blocks_subset_qualification() -> None:
    parse_result = _parse((_ref("3", span=(0, 2)),))
    canonical = _resolved("3", span=(0, 2), op_id="op_0")
    stage = StageResult(
        value=[canonical],
        residuals=(
            Residual(
                kind="synthetic_upstream_gap",
                reason="a hidden canonical candidate remains unowned",
            ),
        ),
        coverage=CoverageCertificate(
            unit="canonical_operations",
            total=2,
            owned=1,
            residual=1,
        ),
    )

    result = bind_fi_source_groups_to_canonical_stage(
        parse_result,
        (stage,),
        amendment_id=_AMENDMENT_ID,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert result.value == ()
    assert "fi_source_group_canonical_stage_incomplete" in _residual_kinds(
        result
    )


@pytest.mark.parametrize("finding_lane", ["parse", "canonical"])
def test_upstream_blocking_finding_withholds_subset_qualification(
    finding_lane: str,
) -> None:
    blocking = Finding(
        kind="PARSE.FRONTEND_BLOCKING_DIAGNOSTIC",
        role="obligation",
        stage="frontend_phase_surface",
        detail={
            "message": "synthetic typed blocker",
            "diagnostic_code": "synthetic_blocker",
        },
        source_statute=_AMENDMENT_ID,
        blocking=True,
    )
    parse_result = _parse((_ref("3", span=(0, 2)),))
    if finding_lane == "parse":
        parse_result.findings = (blocking,)
    canonical = _resolved("3", span=(0, 2), op_id="op_0")
    stage = StageResult(
        value=[canonical],
        findings=(blocking,) if finding_lane == "canonical" else (),
        coverage=CoverageCertificate(
            unit="canonical_operations",
            total=1,
            owned=1,
        ),
    )

    result = bind_fi_source_groups_to_canonical_stage(
        parse_result,
        (stage,),
        amendment_id=_AMENDMENT_ID,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert result.value == ()
    assert "fi_source_group_binding_withheld" in _residual_kinds(result)
    assert (
        "fi_source_group_parse_finding_blocking"
        in _residual_kinds(result)
        if finding_lane == "parse"
        else "fi_source_group_canonical_stage_incomplete"
        in _residual_kinds(result)
    )


def test_missing_producer_stage_is_typed_decline_not_exception() -> None:
    result = bind_fi_source_groups_to_canonical_stage(
        _parse((_ref("3", span=(0, 2)),)),
        (),
        amendment_id=_AMENDMENT_ID,
        source_artifact_hash=_SOURCE_ARTIFACT_HASH,
    )

    assert result.value == ()
    assert _residual_kinds(result) == {
        "fi_source_group_canonical_stage_cardinality"
    }
    assert result.findings[0].kind == FI_SOURCE_GROUP_BINDING_UNQUALIFIED


def test_missing_member_guard_is_live_on_real_production_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A corrupt producer account declines binding without changing replay."""

    import lawvm.finland.process_pipeline as process_pipeline

    real_compile = cast(
        Callable[..., object],
        process_pipeline.compile_amendment_ops,
    )

    def compile_with_incomplete_observation_stage(
        *args: object,
        **kwargs: object,
    ):
        compile_result = real_compile(*args, **kwargs)
        stage_sink = cast(
            list[StageResult[list[ResolvedOp]]],
            kwargs["canonical_op_stage_out"],
        )
        stage = stage_sink[-1]
        stage_sink[-1] = replace(stage, value=stage.value[:1])
        return compile_result

    monkeypatch.setattr(
        process_pipeline,
        "compile_amendment_ops",
        compile_with_incomplete_observation_stage,
    )
    binding_results: list[
        StageResult[tuple[FiSourceGroupBinding, ...]]
    ] = []
    replay = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        build_full_products=False,
        source_group_binding_results_out=binding_results,
    )

    findings = [
        finding
        for finding in replay.findings
        if finding.kind == FI_SOURCE_GROUP_BINDING_UNQUALIFIED
        and finding.source_statute == _AMENDMENT_ID
    ]
    assert len(findings) == 1
    assert "fi_source_group_member_missing" in findings[0].detail[
        "residual_kinds"
    ]
    assert len(replay.write_receipts) == 2
    assert len(binding_results) == 1
    assert binding_results[0].value == ()
    assert binding_results[0].has_blocking_residual()


def test_nearby_production_path_does_not_activate_pinned_binding() -> None:
    binding_results: list[
        StageResult[tuple[FiSourceGroupBinding, ...]]
    ] = []

    replay = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        stop_before="2026/87",
        quiet=True,
        build_full_products=False,
        source_group_binding_results_out=binding_results,
    )

    assert binding_results == []
    assert not [
        finding
        for finding in replay.findings
        if finding.kind
        in {
            FI_SOURCE_GROUP_BINDING_QUALIFIED,
            FI_SOURCE_GROUP_BINDING_UNQUALIFIED,
        }
    ]


def test_sink_on_off_is_byte_semantics_neutral_for_real_2026_87() -> None:
    sink_off_operations: list[LegalOperation] = []
    sink_on_operations: list[LegalOperation] = []
    binding_results: list[
        StageResult[tuple[FiSourceGroupBinding, ...]]
    ] = []

    sink_off = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        lo_ops_out=sink_off_operations,
    )
    sink_on = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        lo_ops_out=sink_on_operations,
        source_group_binding_results_out=binding_results,
    )

    assert len(binding_results) == 1
    sink_off_stages = tuple(
        entry.stage for entry in sink_off.source_compilation.stages
    )
    sink_on_stages = tuple(
        entry.stage for entry in sink_on.source_compilation.stages
    )
    assert sink_off.ir.to_jsonable_dict() == sink_on.ir.to_jsonable_dict()
    assert sink_off.write_receipts == sink_on.write_receipts
    assert sink_off.products.temporal_events == sink_on.products.temporal_events
    assert sink_off_operations == sink_on_operations
    assert len(sink_off_stages) == len(sink_on_stages)
    for stage_off, stage_on in zip(
        sink_off_stages,
        sink_on_stages,
        strict=True,
    ):
        assert stage_off.residuals == stage_on.residuals
        assert stage_off.findings == stage_on.findings
        assert stage_off.coverage == stage_on.coverage
        assert stage_off.authority == stage_on.authority
        assert [
            canonical_json_hash(extract_closed_executable_operation(op))
            for op in stage_off.value
        ] == [
            canonical_json_hash(extract_closed_executable_operation(op))
            for op in stage_on.value
        ]
