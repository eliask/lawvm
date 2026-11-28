import os
import pytest
from pathlib import Path
from dataclasses import replace

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource, TextPatchSpec, TextSelector
from lawvm.core.provenance import compute_source_anchor
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.replay_executor import replay_uk_ops
from lawvm.uk_legislation.replay_executor import UKReplayExecutor
from lawvm.uk_legislation.replay_conserved import replay_uk_ops_conserved
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline
from lawvm.uk_legislation.uk_operation_account import (
    UKApplyTerminalStatus,
    UKEffectBindingStatus,
    UKE1WitnessQualification,
    UKOperationAccountRowStatus,
    build_uk_apply_terminal_account,
    build_uk_effect_operation_bindings,
    build_uk_operation_account_evidence,
    qualify_uk_e1_two_witnesses,
)
from lawvm.tools.uk_operation_account_residual_portfolio import (
    UKOperationAccountResidualPortfolio,
    UKResidualPortfolioOwner,
    build_uk_operation_account_residual_portfolio,
)
from lawvm.uk_legislation.replay_target_lookup import (
    uk_body_crossheading_p1group_path_matches_target,
)

def _effect(
    effect_id: str,
    *,
    effect_type: str = "inserted",
    section: str = "1",
) -> UKEffectRecord:
    return UKEffectRecord(
        effect_id=effect_id,
        effect_type=effect_type,
        applied=True,
        requires_applied=False,
        modified="2020-01-01",
        affected_uri="http://www.legislation.gov.uk/id/ukpga/2000/1",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2000",
        affected_number="1",
        affected_provisions=f"s. {section}",
        affecting_uri="",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2020",
        affecting_number="1",
        affecting_provisions=f"s. {section}",
        affecting_title="Amending Act",
    )


def _anchored_op(*, op_id: str, anchor_text: str = "amend one") -> LegalOperation:
    raw = anchor_text.encode("utf-8")
    anchor = compute_source_anchor(
        source_artifact_id="ukpga/2020/1",
        raw_bytes=raw,
        clause_text=anchor_text,
    )
    assert anchor is not None
    return LegalOperation(
        op_id=op_id,
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(
            statute_id="ukpga/2020/1",
            title="Amending Act",
            raw_text=anchor_text,
            source_anchor=anchor,
        ),
        group_id="producer-composed-id-that-is-not-proof",
    )


def test_effect_binding_recomputes_identity_and_rejects_duplicate_semantics() -> None:
    op = _anchored_op(op_id="op-1")
    raw = {"ukpga/2020/1": b"amend one"}
    bound = build_uk_effect_operation_bindings(
        effects=(_effect("producer-a"),),
        ops=(op,),
        raw_by_artifact=raw,
    )
    assert bound[0].status is UKEffectBindingStatus.BOUND
    assert bound[0].occurrence is not None
    assert bound[0].occurrence.anchor_verified is True

    ambiguous = build_uk_effect_operation_bindings(
        effects=(_effect("producer-a"), _effect("producer-b")),
        ops=(op,),
        raw_by_artifact=raw,
    )
    assert ambiguous[0].status is UKEffectBindingStatus.AMBIGUOUS
    assert ambiguous[0].candidate_count == 2


def test_effect_binding_keeps_anchor_tamper_unverified() -> None:
    op = _anchored_op(op_id="op-1")
    binding = build_uk_effect_operation_bindings(
        effects=(_effect("producer-a"),),
        ops=(op,),
        raw_by_artifact={"ukpga/2020/1": b"different bytes"},
    )[0]
    assert binding.status is UKEffectBindingStatus.UNVERIFIED
    assert binding.reason_code.endswith("quote_mismatch")


def test_effect_binding_accepts_feed_textual_insert_family_for_typed_patch() -> None:
    raw = b"amend one"
    anchor = compute_source_anchor(
        source_artifact_id="ukpga/2020/1",
        raw_bytes=raw,
        clause_text="amend one",
    )
    assert anchor is not None
    op = replace(
        _text_op("op-1", "1", "old", "new"),
        source=OperationSource(
            statute_id="ukpga/2020/1",
            raw_text="amend one",
            source_anchor=anchor,
        ),
    )
    effect = _effect("producer-a", effect_type="words added", section="1")
    binding = build_uk_effect_operation_bindings(
        effects=(effect,),
        ops=(op,),
        raw_by_artifact={"ukpga/2020/1": raw},
    )[0]
    assert binding.status is UKEffectBindingStatus.BOUND
    assert binding.occurrence is not None
    assert binding.occurrence.anchor_verified is True


def test_composed_operation_account_qualifies_real_terminal_and_identity_rows() -> None:
    raw = b"amend one\namend two"
    ops = (
        _insert_source_op(
            op_id="op-1",
            section="1",
            clause_text="amend one",
            raw_bytes=raw,
        ),
        _insert_source_op(
            op_id="op-2",
            section="2",
            clause_text="amend two",
            raw_bytes=raw,
        ),
    )
    terminals: list = []
    replay_uk_ops(_empty_statute(), ops, apply_terminals_out=terminals)
    account = build_uk_operation_account_evidence(
        effects=(_effect("producer-1", section="1"), _effect("producer-2", section="2")),
        ops=ops,
        terminals=terminals,
        raw_by_artifact={"ukpga/2020/1": raw},
    )
    assert account.complete
    assert account.qualified
    assert account.violations == ()
    assert [row.row_status for row in account.rows] == [
        UKOperationAccountRowStatus.QUALIFIED,
        UKOperationAccountRowStatus.QUALIFIED,
    ]
    assert all(row.operation_identity.residuals == () for row in account.rows)
    assert account.replay_authorized is False
    assert account.authorizes_mutation is False
    assert account.to_projection()["schema"] == "lawvm.uk.operation_account.observation.v1"
    assert account.evidence_digest.startswith("sha256:")


def test_composed_operation_account_retains_anchor_and_terminal_residuals() -> None:
    raw = b"amend one\namend two"
    ops = (
        _insert_source_op(
            op_id="op-1",
            section="1",
            clause_text="amend one",
            raw_bytes=raw,
        ),
        _insert_source_op(
            op_id="op-2",
            section="2",
            clause_text="amend two",
            raw_bytes=raw,
        ),
    )
    terminals: list = []
    replay_uk_ops(_empty_statute(), ops, apply_terminals_out=terminals)
    bad_terminal = replace(terminals[0], op_id="foreign-op")
    account = build_uk_operation_account_evidence(
        effects=(_effect("producer-1", section="1"), _effect("producer-2", section="2")),
        ops=ops,
        terminals=(bad_terminal,),
        raw_by_artifact={"ukpga/2020/1": b"tampered source"},
    )
    assert account.complete
    assert not account.qualified
    assert account.rows[0].row_status is UKOperationAccountRowStatus.RESIDUAL
    assert account.rows[1].row_status is UKOperationAccountRowStatus.RESIDUAL
    assert any("source_anchor_quote_mismatch" in code for code in account.violations)
    assert any("terminal" in code for code in account.violations)
    assert account.rows[0].terminal is not None
    assert account.rows[1].terminal is None
    assert len(account.terminal_account.terminals) == 1


def test_composed_operation_account_does_not_use_producer_effect_ids_as_proof() -> None:
    raw = b"amend one"
    op = _insert_source_op(
        op_id="op-1",
        section="1",
        clause_text="amend one",
        raw_bytes=raw,
    )
    terminals: list = []
    replay_uk_ops(_empty_statute(), (op,), apply_terminals_out=terminals)
    first = build_uk_operation_account_evidence(
        effects=(_effect("producer-a", section="1"),),
        ops=(op,),
        terminals=terminals,
        raw_by_artifact={"ukpga/2020/1": raw},
    )
    renamed = build_uk_operation_account_evidence(
        effects=(_effect("producer-renamed", section="1"),),
        ops=(op,),
        terminals=terminals,
        raw_by_artifact={"ukpga/2020/1": raw},
    )
    assert first.qualified and renamed.qualified
    assert first.rows[0].operation_identity == renamed.rows[0].operation_identity
    assert first.rows[0].binding.effect_digest == renamed.rows[0].binding.effect_digest
    assert first.rows[0].binding.effect_id != renamed.rows[0].binding.effect_id


def _synthetic_e1_account():
    raw = b"insert clause patch clause"
    insert = _insert_source_op(
        op_id="key-61b275bd46eec7b3bcca117ab365a3fc",
        section="23a",
        clause_text="insert clause",
        raw_bytes=raw,
    )
    patch_anchor = compute_source_anchor(
        source_artifact_id="ukpga/2020/1",
        raw_bytes=raw,
        clause_text="patch clause",
    )
    assert patch_anchor is not None
    patch = replace(
        _text_op(
            "key-a697998400fb48632eb65388d1fd899e",
            "1",
            "absent",
            "new",
        ),
        target=LegalAddress(path=(("schedule", "1"),), root="supplements"),
        source=OperationSource(
            statute_id="ukpga/2020/1",
            effective="2020-01-01",
            raw_text="patch clause",
            source_anchor=patch_anchor,
        ),
    )
    ops = (insert, patch)
    effects = (
        _effect(
            "key-61b275bd46eec7b3bcca117ab365a3fc",
            effect_type="added",
            section="23a",
        ),
        replace(
            _effect(
                "key-b7ea0bd65f52b7891ee6f381fb46be32",
                effect_type="words added",
                section="1",
            ),
            affected_provisions="Sch. 1",
        ),
    )
    terminals = []
    replay_uk_ops(_statute(), ops, apply_terminals_out=terminals)
    return build_uk_operation_account_evidence(
        effects=effects,
        ops=ops,
        terminals=terminals,
        raw_by_artifact={"ukpga/2020/1": raw},
    )


def test_uk_e1_profile_qualifies_only_the_fixed_two_witnesses() -> None:
    account = _synthetic_e1_account()
    qualification = qualify_uk_e1_two_witnesses(account)
    assert qualification.qualified
    assert qualification.residuals == ()
    assert qualification.input_count == 2
    assert qualification.unselected_account_residual_count == 0
    assert qualification.replay_authorized is False
    assert qualification.authorizes_mutation is False
    assert qualification.to_projection()["profile"] == "uk_r9b_two_named_witnesses_e1"


def test_uk_e1_profile_rejects_selected_target_tamper() -> None:
    account = _synthetic_e1_account()
    row = account.rows[0]
    tampered_identity = replace(
        row.operation_identity,
        effect_body=replace(
            row.operation_identity.effect_body,
            target=LegalAddress(path=(("section", "99"),)),
        ),
    )
    tampered = replace(
        account,
        rows=(replace(row, operation_identity=tampered_identity), account.rows[1]),
    )
    qualification = qualify_uk_e1_two_witnesses(tampered)
    assert not qualification.qualified
    assert "uk_e1_witness_target_mismatch:key-61b275bd46eec7b3bcca117ab365a3fc" in qualification.residuals


def test_uk_e1_qualification_rechecks_fixed_recipe_on_caller_carrier() -> None:
    account = _synthetic_e1_account()
    first, second = account.rows
    forged_first = replace(
        first,
        operation_identity=replace(
            first.operation_identity,
            effect_body=replace(
                first.operation_identity.effect_body,
                action="replace",
            ),
        ),
    )
    forged = UKE1WitnessQualification(
        account_digest=account.evidence_digest,
        input_count=account.input_count,
        witness_rows=(forged_first, second),
        unselected_account_residual_count=0,
    )
    assert forged.qualified is False

    population_forged = replace(forged, input_count=0)
    assert population_forged.qualified is False


def test_operation_account_qualified_rechecks_terminal_owner_and_population() -> None:
    account = _synthetic_e1_account()
    assert account.qualified
    mismatched_count = replace(
        account,
        terminal_account=replace(account.terminal_account, input_count=1),
    )
    assert mismatched_count.qualified is False

    first_terminal = account.terminal_account.terminals[0]
    foreign_terminal = replace(first_terminal, op_id="foreign-terminal")
    mismatched_terminal = replace(
        account,
        terminal_account=replace(
            account.terminal_account,
            terminals=(foreign_terminal, *account.terminal_account.terminals[1:]),
        ),
    )
    assert mismatched_terminal.qualified is False


def test_effect_binding_rejects_inconsistent_occurrence_identity() -> None:
    account = _synthetic_e1_account()
    binding = account.rows[0].binding
    assert binding.occurrence is not None
    with pytest.raises(ValueError, match="effect_id must match its occurrence"):
        replace(binding, effect_id="foreign-effect-id")


def _uk_archive_path() -> Path | None:
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if root:
        path = Path(root) / "data" / "uk_legislation.farchive"
        if path.exists():
            return path
    fallback = Path(__file__).resolve().parent.parent / "data" / "uk_legislation.farchive"
    return fallback if fallback.exists() else None


@pytest.mark.skipif(
    _uk_archive_path() is None,
    reason="uk_legislation.farchive not available (set LAWVM_CANONICAL_DATA_ROOT)",
)
def test_real_uk_e1_profile_qualifies_named_rows_from_full_batch() -> None:
    from farchive import Farchive

    from lawvm.uk_legislation.effect_source_selection import (
        get_affecting_act_xml_from_archive,
    )
    from lawvm.uk_legislation.effects import (
        get_affecting_act_enacted_xml_from_archive,
        load_effects_for_statute_from_archive,
    )
    from lawvm.uk_legislation.enacted_base_loader import load_enacted_base

    root = Path(os.environ.get("LAWVM_CANONICAL_DATA_ROOT", Path(__file__).resolve().parent.parent))
    archive_path = _uk_archive_path()
    assert archive_path is not None
    pipeline = UKReplayPipeline(root)
    with Farchive(str(archive_path), readonly=True) as archive:
        effects = load_effects_for_statute_from_archive("ukpga/1978/30", archive)
        ops = pipeline.compile_ops_for_statute("ukpga/1978/30", archive=archive)
        raw_by_artifact = {}
        for effect in effects:
            raw = get_affecting_act_xml_from_archive(effect.affecting_act_id, archive)
            if raw is not None:
                raw_by_artifact[effect.affecting_act_id] = raw
        enacted = get_affecting_act_enacted_xml_from_archive("ukpga/1978/30", archive)
        assert enacted is not None
        base = load_enacted_base("ukpga/1978/30", enacted, archive).base_ir
        terminals = []
        pipeline.apply_ops(base, ops, apply_terminals_out=terminals)
    account = build_uk_operation_account_evidence(
        effects=effects,
        ops=ops,
        terminals=terminals,
        raw_by_artifact=raw_by_artifact,
    )
    qualification = qualify_uk_e1_two_witnesses(account)
    assert qualification.qualified
    assert qualification.residuals == ()
    # The account is a full current production batch; its cardinality is
    # evidence, not a frozen compiler count.  The fixed profile must still be
    # a strict subset so unrelated residual rows cannot be selected away.
    assert qualification.input_count > len(qualification.witness_rows)
    assert qualification.unselected_account_residual_count > 0

    portfolio = build_uk_operation_account_residual_portfolio(account)
    residual_indices = tuple(
        row.input_index
        for row in account.rows
        if row.row_status is UKOperationAccountRowStatus.RESIDUAL
    )
    assert portfolio.input_count == account.input_count
    assert tuple(row.input_index for row in portfolio.residual_rows) == residual_indices
    assert portfolio.account_violations == account.violations
    assert portfolio.residual_rows
    assert portfolio.complete is (not account.violations)
    assert portfolio.portfolio_root == portfolio._recompute_root()
    assert portfolio.replay_authorized is False
    assert portfolio.authorizes_mutation is False


def test_conserved_replay_exposes_composed_account_only_when_requested() -> None:
    raw = b"amend one"
    op = _insert_source_op(
        op_id="op-1",
        section="1",
        clause_text="amend one",
        raw_bytes=raw,
    )
    effects = (_effect("producer-a", section="1"),)
    off = replay_uk_ops_conserved(
        _empty_statute(),
        (op,),
        effect_records=effects,
    )
    assert off.operation_account is None
    accounts: list = []
    on = replay_uk_ops_conserved(
        _empty_statute(),
        (op,),
        effect_records=effects,
        operation_account_out=accounts,
        effect_raw_by_artifact={"ukpga/2020/1": raw},
    )
    assert len(accounts) == 1
    assert on.operation_account is accounts[0]
    assert accounts[0].qualified
    assert on.statute == off.statute
    assert on.filter_result == off.filter_result


def _statute() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )


def _empty_statute() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Empty test act",
        body=IRNode(kind=IRNodeKind.BODY),
    )


def _insert_source_op(
    *,
    op_id: str,
    section: str,
    clause_text: str,
    raw_bytes: bytes,
) -> LegalOperation:
    anchor = compute_source_anchor(
        source_artifact_id="ukpga/2020/1",
        raw_bytes=raw_bytes,
        clause_text=clause_text,
    )
    assert anchor is not None
    return LegalOperation(
        op_id=op_id,
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", section),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label=section, text="new"),
        source=OperationSource(
            statute_id="ukpga/2020/1",
            effective="2020-01-01",
            raw_text=clause_text,
            source_anchor=anchor,
        ),
    )


def _text_op(op_id: str, section: str, match: str, replacement: str) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=0,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", section),)),
        text_patch=TextPatchSpec(
            selector=TextSelector(match_text=match),
            replacement=replacement,
            kind=TextPatchKindEnum.REPLACE,
        ),
    )


def test_normal_batch_emits_one_actual_terminal_per_input_op() -> None:
    ops = (
        _text_op("landed", "1", "old", "new"),
        _text_op("no-write", "9", "absent", "new"),
    )
    terminals = []
    replay_uk_ops(_statute(), ops, apply_terminals_out=terminals)
    account = build_uk_apply_terminal_account(input_ops=ops, terminals=terminals)
    assert account.complete
    assert [terminal.status for terminal in terminals] == [
        UKApplyTerminalStatus.LANDED,
        UKApplyTerminalStatus.NO_WRITE,
    ]
    assert terminals[0].write_receipt is not None
    assert terminals[0].before_root != terminals[0].after_root
    assert terminals[1].before_root == terminals[1].after_root


def test_top_level_schedule_repeal_accounts_for_normalized_physical_label() -> None:
    """A source ``schedule:1`` repeal must witness enacted ``SCHEDULE 1``."""

    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Schedule label test act",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="SCHEDULE 1",
                children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="drop"),),
            ),
        ),
    )
    op = LegalOperation(
        op_id="schedule-label-repeal",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            path=(("schedule", "1"),),
            root="supplements",
        ),
        source=OperationSource(
            statute_id="ukpga/2000/1",
            raw_text="repeal schedule 1",
        ),
    )
    terminals: list = []
    result = replay_uk_ops(statute, (op,), apply_terminals_out=terminals)
    account = build_uk_apply_terminal_account(input_ops=(op,), terminals=terminals)
    assert result.supplements == ()
    assert account.complete
    terminal = terminals[0]
    assert terminal.terminal_status is UKApplyTerminalStatus.LANDED
    assert terminal.write_receipt is not None
    assert terminal.write_receipt.recovery_rule_ids == (
        "uk_replay_target_physical_path_bound",
    )
    assert terminal.changed_paths == ((("lawvm_root", "supplements"),),)
    assert terminal.write_receipt.removed_paths == terminal.changed_paths
    assert terminal.write_receipt.declared_footprint() == terminal.changed_paths
    assert terminal.write_receipt.replaced_paths == ()


def test_body_crossheading_p1group_insert_recovery_is_reachable() -> None:
    """The production insert seam declares the selected transparent wrapper."""
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="24",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="3", text="old"),),
    )
    wrapped = IRStatute(
        statute_id="ukpga/2000/1",
        title="Wrapped body",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CROSSHEADING,
                    label="",
                    children=(IRNode(kind=IRNodeKind.P1GROUP, label="", children=(section,)),),
                ),
            ),
        ),
    )
    op = LegalOperation(
        op_id="wrapped-insert",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "24"), ("subsection", "3a"))),
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="3a", text="inserted"),
    )
    terminals = []
    replay_uk_ops(wrapped, (op,), apply_terminals_out=terminals)
    assert len(terminals) == 1
    receipt = terminals[0].write_receipt
    assert receipt is not None
    assert receipt.recovery_rule_ids == ("uk_replay_target_physical_path_bound",)
    assert receipt.declared_footprint() == terminals[0].changed_paths


def test_body_crossheading_p1group_recovery_rejects_wrong_shape_or_target() -> None:
    target = LegalAddress(path=(("section", "24"), ("subsection", "3a")))
    physical_parent = (
        ("crossheading", ""),
        ("p1group", ""),
        ("section", "24"),
    )
    assert uk_body_crossheading_p1group_path_matches_target(
        physical_parent,
        target,
        parent=True,
    )
    assert not uk_body_crossheading_p1group_path_matches_target(
        physical_parent,
        LegalAddress(path=(("section", "25"), ("subsection", "3a"))),
        parent=True,
    )
    assert not uk_body_crossheading_p1group_path_matches_target(
        (("crossheading", ""), ("p1group", "named"), ("section", "24")),
        target,
        parent=True,
    )


def test_schedule_root_insert_recovery_is_reachable() -> None:
    schedule = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="SCHEDULE 1",
        children=(IRNode(kind=IRNodeKind.PART, label="PART I"),),
    )
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Schedule root",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(schedule,),
    )
    op = LegalOperation(
        op_id="schedule-root-insert",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("schedule", "1"),), root="supplements"),
        payload=IRNode(kind=IRNodeKind.SECTION, label="99", text="inserted"),
    )
    terminals = []
    replay_uk_ops(statute, (op,), apply_terminals_out=terminals)
    assert len(terminals) == 1
    receipt = terminals[0].write_receipt
    assert receipt is not None
    assert receipt.recovery_rule_ids == ("uk_replay_target_physical_path_bound",)
    assert receipt.declared_footprint() == terminals[0].changed_paths
    assert any(
        path[-1] == ("schedule", "SCHEDULE 1")
        for path in receipt.declared_footprint()
    )


def test_exception_terminal_preserves_unattempted_tail(monkeypatch: pytest.MonkeyPatch) -> None:
    ops = (
        _text_op("landed", "1", "old", "new"),
        _text_op("boom", "1", "new", "boom"),
        _text_op("tail", "1", "boom", "tail"),
    )
    original = UKReplayExecutor.seam_apply_op

    def fail_on_boom(self: UKReplayExecutor, op: LegalOperation):
        if op.op_id == "boom":
            raise RuntimeError("synthetic apply failure")
        return original(self, op)

    monkeypatch.setattr(UKReplayExecutor, "seam_apply_op", fail_on_boom)
    terminals = []
    with pytest.raises(RuntimeError, match="synthetic apply failure"):
        replay_uk_ops(_statute(), ops, apply_terminals_out=terminals)
    account = build_uk_apply_terminal_account(input_ops=ops, terminals=terminals)
    assert account.complete
    assert [terminal.status for terminal in terminals] == [
        UKApplyTerminalStatus.LANDED,
        UKApplyTerminalStatus.EXCEPTION,
        UKApplyTerminalStatus.REJECTED,
    ]


def test_production_pipeline_apply_seam_emits_the_same_terminal_account() -> None:
    ops = (
        _text_op("landed", "1", "old", "new"),
        _text_op("no-write", "9", "absent", "new"),
    )
    terminals = []
    UKReplayPipeline(Path(".")).apply_ops(
        _statute(),
        list(ops),
        apply_terminals_out=terminals,
    )
    account = build_uk_apply_terminal_account(input_ops=ops, terminals=terminals)
    assert account.complete
    assert [terminal.status for terminal in terminals] == [
        UKApplyTerminalStatus.LANDED,
        UKApplyTerminalStatus.NO_WRITE,
    ]


def test_terminal_account_rejects_receipt_swap_and_source_anchor_swap() -> None:
    raw = b"old clause"
    anchor = compute_source_anchor(
        source_artifact_id="ukpga/2000/1",
        raw_bytes=raw,
        clause_text="old clause",
    )
    assert anchor is not None
    op = _text_op("landed", "1", "old", "new")
    op = replace(
        op,
        source=OperationSource(
            statute_id="ukpga/2000/1",
            raw_text="old clause",
            source_anchor=anchor,
        ),
    )
    terminals = []
    replay_uk_ops(_statute(), (op,), apply_terminals_out=terminals)
    landed = terminals[0]
    assert landed.write_receipt is not None
    swapped = replace(
        landed,
        write_receipt=replace(
            landed.write_receipt,
            op_id="foreign-op",
            source_anchor=None,
        ),
    )
    account = build_uk_apply_terminal_account(input_ops=(op,), terminals=(swapped,))
    assert not account.complete
    assert "uk_apply_terminal_account_receipt_op_id_mismatch:0" in account.violations
    assert "uk_apply_terminal_account_receipt_source_anchor_mismatch:0" in account.violations


def test_terminal_account_rejects_foreign_root_chain_and_changed_footprint() -> None:
    ops = (
        _text_op("one", "1", "old", "new"),
        _text_op("two", "1", "new", "newer"),
    )
    terminals = []
    replay_uk_ops(_statute(), ops, apply_terminals_out=terminals)
    first, second = terminals
    assert first.write_receipt is not None
    bad_first = replace(
        first,
        changed_paths=(("lawvm_root", "foreign"),),
    )
    bad_second = replace(second, before_root="sha256:foreign")
    account = build_uk_apply_terminal_account(
        input_ops=ops,
        terminals=(bad_first, bad_second),
    )
    assert not account.complete
    assert "uk_apply_terminal_account_changed_footprint_mismatch:0" in account.violations
    assert "uk_apply_terminal_account_root_chain_mismatch:1" in account.violations
    # A matching bound path does not excuse an unlisted sibling. Prefix
    # overlap with one declared path is not the observed tuple.
    assert first.write_receipt.declared_footprint() == first.changed_paths
    sibling = (
        *first.changed_paths,
        (("lawvm_root", "body"), ("section", "9")),
    )
    prefixed = replace(first, changed_paths=(first.changed_paths[0][:1],))
    extra_account = build_uk_apply_terminal_account(
        input_ops=ops,
        terminals=(replace(first, changed_paths=sibling), second),
    )
    prefix_account = build_uk_apply_terminal_account(
        input_ops=ops,
        terminals=(prefixed, second),
    )
    assert "uk_apply_terminal_account_changed_footprint_mismatch:0" in extra_account.violations
    assert "uk_apply_terminal_account_changed_footprint_mismatch:0" in prefix_account.violations


def test_terminal_account_rejects_duplicate_and_missing_positions() -> None:
    ops = (
        _text_op("one", "1", "old", "new"),
        _text_op("two", "1", "new", "newer"),
    )
    terminals = []
    replay_uk_ops(_statute(), ops, apply_terminals_out=terminals)
    duplicate = replace(terminals[1], input_index=0)
    duplicate_account = build_uk_apply_terminal_account(
        input_ops=ops,
        terminals=(terminals[0], duplicate),
    )
    assert not duplicate_account.complete
    assert "uk_apply_terminal_account_input_positions_mismatch" in duplicate_account.violations

    missing_account = build_uk_apply_terminal_account(
        input_ops=ops,
        terminals=(terminals[0],),
    )
    assert not missing_account.complete
    assert "uk_apply_terminal_account_cardinality_mismatch" in missing_account.violations


def test_terminal_account_carrier_rejects_untyped_lanes() -> None:
    ops = (_text_op("carrier", "1", "old", "new"),)
    terminals: list = []
    replay_uk_ops(_statute(), ops, apply_terminals_out=terminals)
    account = build_uk_apply_terminal_account(input_ops=ops, terminals=terminals)
    with pytest.raises(TypeError, match="terminals must be a tuple"):
        replace(account, terminals=[])
    with pytest.raises(TypeError, match="violations must be a tuple"):
        replace(account, violations=[])


def test_uk_residual_portfolio_retains_each_residual_once_and_classifies_primary_owner() -> None:
    account = _synthetic_e1_account()
    residual_row = replace(
        account.rows[0],
        row_status=UKOperationAccountRowStatus.RESIDUAL,
        reason_codes=(
            "uk_operation_account_binding:uk_effect_operation_binding_effect_missing",
            "uk_operation_account_occurrence_anchor_source_mismatch",
        ),
    )
    residual_account = replace(
        account,
        rows=(residual_row, account.rows[1]),
        violations=("row:0:uk_operation_account_binding:effect_missing",),
    )

    portfolio = build_uk_operation_account_residual_portfolio(residual_account)

    assert type(portfolio) is UKOperationAccountResidualPortfolio
    assert portfolio.complete is False
    assert len(portfolio.residual_rows) == 1
    assert portfolio.residual_rows[0].input_index == residual_row.input_index
    assert portfolio.residual_rows[0].primary_owner is UKResidualPortfolioOwner.MULTI
    assert portfolio.residual_rows[0].reason_codes == residual_row.reason_codes
    assert portfolio.replay_authorized is False
    assert portfolio.authorizes_mutation is False
    assert portfolio.portfolio_root == portfolio._recompute_root()
    assert portfolio.to_canonical_dict()["residual_rows"]


def test_uk_residual_portfolio_rejects_row_root_tamper_and_preserves_unknown_owner() -> None:
    account = _synthetic_e1_account()
    residual_row = replace(
        account.rows[0],
        row_status=UKOperationAccountRowStatus.RESIDUAL,
        reason_codes=("UK_UNKNOWN_RESIDUAL",),
    )
    residual_account = replace(account, rows=(residual_row, account.rows[1]))
    portfolio = build_uk_operation_account_residual_portfolio(residual_account)

    assert portfolio.residual_rows[0].primary_owner is UKResidualPortfolioOwner.UNCLASSIFIED
    assert portfolio.unclassified_rows == portfolio.residual_rows
    with pytest.raises(ValueError, match="row_root"):
        replace(portfolio.residual_rows[0], row_root="sha256:" + "a" * 64)
    with pytest.raises(ValueError, match="portfolio_root"):
        replace(portfolio, portfolio_root="sha256:" + "b" * 64)
