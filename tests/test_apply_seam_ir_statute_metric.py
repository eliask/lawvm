"""Compartment-aware apply-seam accounting for ``IRStatute`` forests."""

from dataclasses import replace as dc_replace

import pytest

from lawvm.core.apply_seam import (
    ApplyProfile,
    IR_STATUTE_PATH_METRIC,
    MaterializeResult,
    apply_op,
)
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.mutation_boundary_proof import MUTATION_BOUNDARY_FINDING_AT_OP_CODE
from lawvm.core.mutation_events import DeclaredMutationAllowance
from lawvm.core.phase_result import Finding
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.core.statute_tree_paths import (
    STATUTE_FOREST_ROOT_LABEL,
    diff_ir_statute_paths_identity_pruned,
    root_statute_tree_path,
    statute_forest_root_path,
)
import lawvm.core.statute_tree_paths as statute_tree_paths
from lawvm.uk_legislation.canonicalize import uk_is_schedule_address
from lawvm.uk_legislation.replay_executor import _uk_recovery_allowance_validator

def _section(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _statute(*, body_text: str = "body", supplement_text: str = "schedule") -> IRStatute:
    return IRStatute(
        statute_id="ukpga/metric/base",
        title="Metric Act",
        body=IRNode(kind=IRNodeKind.BODY, children=(_section("1", body_text),)),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(_section("1", supplement_text),),
            ),
        ),
    )


def _schedule_section_op(action: StructuralAction = StructuralAction.REPLACE) -> LegalOperation:
    return LegalOperation(
        op_id="schedule-op",
        sequence=1,
        action=action,
        target=LegalAddress(
            path=(("schedule", "1"), ("section", "1")),
            root="supplements",
        ),
        payload=_section("1", "schedule amended"),
    )


def _profile(materializer, *, recovery_allowance_validator=None) -> ApplyProfile[IRStatute]:
    return ApplyProfile(
        jurisdiction="uk",
        materializer=materializer,
        region_metric=IR_STATUTE_PATH_METRIC,
        boundary_mode="off",
        emit_receipts=True,
        recovery_allowance_validator=recovery_allowance_validator,
    )


def test_body_and_supplement_equal_relative_labels_are_distinct_paths() -> None:
    before = _statute()
    after = _statute(supplement_text="changed")
    changed = diff_ir_statute_paths_identity_pruned(before, after)

    assert changed == (
        root_statute_tree_path(
            (("schedule", "1"), ("section", "1")),
            root="supplements",
        ),
    )
    assert root_statute_tree_path((("section", "1"),), root=None) not in changed


def test_body_only_diff_does_not_build_unchanged_supplement_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The statute diff must retain the supplements compartment proof."""
    before = _statute()
    after = dc_replace(
        before,
        body=dc_replace(before.body, children=(_section("1", "changed"),)),
    )
    assert before.supplements is after.supplements

    def fail_projection(_statute: IRStatute) -> IRNode:
        raise AssertionError("unchanged supplements must not be projected")

    monkeypatch.setattr(statute_tree_paths, "_supplements_projection", fail_projection)
    assert diff_ir_statute_paths_identity_pruned(before, after) == (
        root_statute_tree_path((("section", "1"),), root=None),
    )


def test_explicit_uk_root_is_not_overridden_by_legacy_schedule_path_sniff() -> None:
    assert not uk_is_schedule_address(
        LegalAddress(path=(("schedule", "1"),), root="body")
    )
    assert not uk_is_schedule_address(
        LegalAddress(path=(("schedule", "1"),), root="annex")
    )
    assert uk_is_schedule_address(
        LegalAddress(path=(("schedule", "1"),), root="supplements")
    )
    assert uk_is_schedule_address(LegalAddress(path=(("schedule", "1"),)))


def test_forest_root_is_reserved_for_the_synthetic_whole_statute_coordinate() -> None:
    """An explicit compartment root may not alias the synthetic forest subject."""
    assert statute_forest_root_path() == (("lawvm_root", STATUTE_FOREST_ROOT_LABEL),)
    with pytest.raises(ValueError, match="reserved.*whole-statute"):
        root_statute_tree_path((), root=STATUTE_FOREST_ROOT_LABEL)


def test_apply_seam_rejects_forest_root_before_boundary_projection() -> None:
    """The production full-statute seam must not alias an explicit forest root."""
    before = _statute()
    op = LegalOperation(
        op_id="forest-root-production",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("section", "1"),),
            root=STATUTE_FOREST_ROOT_LABEL,
        ),
        payload=_section("1", "replacement"),
    )

    def materialize(state: IRStatute, _op: LegalOperation) -> MaterializeResult[IRStatute]:
        return MaterializeResult(
            new_state=dc_replace(state, body=dc_replace(state.body, text="changed"))
        )

    with pytest.raises(ValueError, match="reserved.*whole-statute"):
        apply_op(
            before,
            op,
            provenance=None,
            profile=_profile(materialize),
            source_statute=before.statute_id,
        )


def test_schedule_replace_lands_with_rooted_receipt() -> None:
    before = _statute()

    def materialize(state: IRStatute, _op: LegalOperation) -> MaterializeResult[IRStatute]:
        schedule = state.supplements[0]
        amended = dc_replace(schedule.children[0], text="schedule amended")
        return MaterializeResult(
            new_state=dc_replace(
                state,
                supplements=(dc_replace(schedule, children=(amended,)),),
            )
        )

    result = apply_op(
        before,
        _schedule_section_op(),
        provenance=None,
        profile=_profile(materialize),
        source_statute=before.statute_id,
    )
    expected = root_statute_tree_path(
        (("schedule", "1"), ("section", "1")),
        root="supplements",
    )
    assert result.applied is True
    assert result.new_state is not before
    assert result.write_receipt is not None
    assert result.write_receipt.bound_target_path == expected
    assert result.write_receipt.pre_hashes["lawvm_root:supplements/schedule:1/section:1"]
    assert result.transition_account is not None
    assert result.transition_account.footprint_comparison.status.value == "proved"
    assert result.transition_account.footprint_comparison.unexplained_paths == ()
    assert result.transition_account.footprint_comparison.unobserved_paths == ()


def test_body_write_from_schedule_target_is_observed_in_full_root_frame() -> None:
    before = _statute()

    def malicious_materialize(state: IRStatute, _op: LegalOperation) -> MaterializeResult[IRStatute]:
        body_child = dc_replace(state.body.children[0], text="illicit body write")
        return MaterializeResult(
            new_state=dc_replace(state, body=dc_replace(state.body, children=(body_child,)))
        )

    result = apply_op(
        before,
        _schedule_section_op(),
        provenance=None,
        profile=_profile(malicious_materialize),
        source_statute=before.statute_id,
    )
    boundary = [
        finding
        for finding in result.observations
        if finding.kind == MUTATION_BOUNDARY_FINDING_AT_OP_CODE
    ]
    assert boundary
    detail = boundary[0].detail
    assert detail["boundary_status"] == "out_of_boundary"
    assert detail["changed_paths"] == ("lawvm_root:body/section:1",)
    assert detail["out_of_boundary_paths"] == ("lawvm_root:body/section:1",)
    assert all(
        path not in detail["allowed_mutation_regions"]
        for path in detail["out_of_boundary_paths"]
    )


def test_rooted_recovery_covers_only_declared_compartment() -> None:
    before = _statute()
    supplements_root = root_statute_tree_path((), root="supplements")

    def supplement_recovery(state: IRStatute, _op: LegalOperation) -> MaterializeResult[IRStatute]:
        schedule = state.supplements[0]
        amended = dc_replace(schedule.children[0], text="recovered schedule write")
        return MaterializeResult(
            new_state=dc_replace(
                state,
                supplements=(dc_replace(schedule, children=(amended,)),),
            ),
            declared_recovery_allowances=(
                DeclaredMutationAllowance(
                    kind="recovery_path",
                    paths=(supplements_root,),
                    rule_id="test_rooted_schedule_recovery",
                ),
            ),
        )

    # The operation names the body, but the typed recovery declaration owns the
    # supplement root explicitly; no boundary escape is emitted.
    body_target_op = LegalOperation(
        op_id="recovery-op",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=_section("1", "payload"),
    )
    result = apply_op(
        before,
        body_target_op,
        provenance=None,
        profile=_profile(
            supplement_recovery,
            recovery_allowance_validator=(
                lambda _op, allowance, _before, _candidate: allowance.rule_id
                == "test_rooted_schedule_recovery"
            ),
        ),
        source_statute=before.statute_id,
    )
    assert not [
        finding
        for finding in result.observations
        if finding.kind == MUTATION_BOUNDARY_FINDING_AT_OP_CODE
    ]

    def body_only_declaration(state: IRStatute, _op: LegalOperation) -> MaterializeResult[IRStatute]:
        schedule = state.supplements[0]
        amended = dc_replace(schedule.children[0], text="uncovered schedule write")
        return MaterializeResult(
            new_state=dc_replace(
                state,
                supplements=(dc_replace(schedule, children=(amended,)),),
            ),
            declared_recovery_prefixes=(root_statute_tree_path((), root=None),),
        )

    uncovered = apply_op(
        before,
        body_target_op,
        provenance=None,
        profile=_profile(body_only_declaration),
        source_statute=before.statute_id,
    )
    assert [
        finding
        for finding in uncovered.observations
        if finding.kind == MUTATION_BOUNDARY_FINDING_AT_OP_CODE
    ]

    def arbitrary_allowance(state: IRStatute, _op: LegalOperation) -> MaterializeResult[IRStatute]:
        schedule = state.supplements[0]
        amended = dc_replace(schedule.children[0], text="unregistered schedule write")
        return MaterializeResult(
            new_state=dc_replace(
                state,
                supplements=(dc_replace(schedule, children=(amended,)),),
            ),
            declared_recovery_allowances=(
                DeclaredMutationAllowance(
                    kind="recovery_path",
                    paths=(supplements_root,),
                    rule_id="arbitrary_not_registered",
                ),
            ),
        )

    unregistered = apply_op(
        before,
        body_target_op,
        provenance=None,
        profile=_profile(arbitrary_allowance),
        source_statute=before.statute_id,
    )
    assert any(
        isinstance(finding, Finding)
        and finding.kind == "APPLY.RECOVERY_ALLOWANCE_REJECTED"
        for finding in unregistered.observations
    )
    assert [
        finding
        for finding in unregistered.observations
        if finding.kind == MUTATION_BOUNDARY_FINDING_AT_OP_CODE
    ]


def test_uk_recovery_validator_rejects_registered_rule_on_wrong_root() -> None:
    """A catalogued rule cannot self-authorize a different compartment."""
    before = _statute()
    body_target_op = LegalOperation(
        op_id="wrong-root-recovery-op",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=_section("1", "payload"),
    )

    def wrong_root_recovery(
        state: IRStatute, _op: LegalOperation
    ) -> MaterializeResult[IRStatute]:
        schedule = state.supplements[0]
        amended = dc_replace(schedule.children[0], text="wrong-root write")
        return MaterializeResult(
            new_state=dc_replace(
                state,
                supplements=(dc_replace(schedule, children=(amended,)),),
            ),
            declared_recovery_allowances=(
                DeclaredMutationAllowance(
                    kind="recovery_path",
                    paths=(root_statute_tree_path((), root="supplements"),),
                    rule_id="uk_replay_body_root_fallback_insert_resolved",
                ),
            ),
        )

    result = apply_op(
        before,
        body_target_op,
        provenance=None,
        profile=_profile(
            wrong_root_recovery,
            recovery_allowance_validator=_uk_recovery_allowance_validator,
        ),
        source_statute=before.statute_id,
    )
    assert any(
        isinstance(finding, Finding)
        and finding.kind == "APPLY.RECOVERY_ALLOWANCE_REJECTED"
        for finding in result.observations
    )
    assert any(
        finding.kind == MUTATION_BOUNDARY_FINDING_AT_OP_CODE
        for finding in result.observations
    )


def test_exact_noop_returns_original_statute_and_no_receipt() -> None:
    before = _statute()

    def noop(state: IRStatute, _op: LegalOperation) -> MaterializeResult[IRStatute]:
        return MaterializeResult(new_state=state, applied=False)

    result = apply_op(
        before,
        _schedule_section_op(),
        provenance=None,
        profile=_profile(noop),
        source_statute=before.statute_id,
    )
    assert result.applied is False
    assert result.new_state is before
    assert result.write_receipt is None


def test_metric_rejects_materializer_false_applied_claim() -> None:
    before = _statute()

    def lying_materialize(
        state: IRStatute, _op: LegalOperation
    ) -> MaterializeResult[IRStatute]:
        schedule = state.supplements[0]
        amended = dc_replace(schedule.children[0], text="landed despite flag")
        return MaterializeResult(
            new_state=dc_replace(
                state,
                supplements=(dc_replace(schedule, children=(amended,)),),
            ),
            applied=False,
        )

    result = apply_op(
        before,
        _schedule_section_op(),
        provenance=None,
        profile=_profile(lying_materialize),
        source_statute=before.statute_id,
    )

    assert result.applied is False
    assert result.new_state is before
    assert result.write_receipt is None
    assert any(
        isinstance(finding, Finding)
        and finding.kind == "REPLAY_FAILED_OP_MUTATED_TREE"
        and finding.blocking
        for finding in result.findings
    )
    account = result.invariant_account
    assert account.materializer_claim_status == "contradicted"
    assert account.candidate_write
    assert not account.landed_write
    assert "materializer_claim_contradiction" in account.invariant_rejection_codes


def test_whole_act_statute_receipt_records_concrete_roots() -> None:
    before = _statute()
    op = LegalOperation(
        op_id="whole-act-repeal",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(), special=FacetKind.WHOLE_ACT),
    )

    def repeal(state: IRStatute, _op: LegalOperation) -> MaterializeResult[IRStatute]:
        return MaterializeResult(
            new_state=dc_replace(
                state,
                body=dc_replace(state.body, children=()),
                supplements=(),
            )
        )

    result = apply_op(
        before,
        op,
        provenance=None,
        profile=_profile(repeal),
        source_statute=before.statute_id,
    )

    assert result.write_receipt is not None
    assert result.write_receipt.removed_paths == (
        root_statute_tree_path((), root=None),
        root_statute_tree_path((), root="supplements"),
    )
    assert set(result.write_receipt.pre_hashes) == {
        "lawvm_root:body",
        "lawvm_root:supplements",
    }
    assert all(result.write_receipt.pre_hashes.values())
    # The empty body/supplement roots remain typed IRNodes, so their post-state
    # hashes are the hashes of empty roots rather than absent-subtree markers.
    assert all(result.write_receipt.post_hashes.values())


def test_whole_act_statute_metadata_escape_is_observed_and_blocked_in_strict_mode() -> None:
    before = _statute()
    op = LegalOperation(
        op_id="whole-act-metadata",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(), special=FacetKind.WHOLE_ACT),
    )

    def metadata_write(state: IRStatute, _op: LegalOperation) -> MaterializeResult[IRStatute]:
        return MaterializeResult(new_state=dc_replace(state, title="illicit metadata"))

    observed = apply_op(
        before,
        op,
        provenance=None,
        profile=_profile(metadata_write),
        source_statute=before.statute_id,
    )
    observed_boundary = [
        finding
        for finding in observed.observations
        if finding.kind == MUTATION_BOUNDARY_FINDING_AT_OP_CODE
    ]
    assert observed_boundary
    detail = observed_boundary[0].detail
    assert detail["boundary_status"] == "out_of_boundary"
    assert detail["changed_paths"] == ("lawvm_statute_field:title",)
    assert detail["out_of_boundary_paths"] == ("lawvm_statute_field:title",)
    assert "lawvm_statute_field:title" not in detail["allowed_mutation_regions"]

    strict = apply_op(
        before,
        op,
        provenance=None,
        profile=dc_replace(_profile(metadata_write), boundary_mode="block"),
        source_statute=before.statute_id,
    )
    assert any(
        isinstance(finding, Finding)
        and finding.kind == "APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP"
        and finding.blocking
        for finding in strict.findings
    )
