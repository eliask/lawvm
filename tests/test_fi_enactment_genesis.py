"""Synthetic observation tests for Finland enactment-genesis compute + check."""

import ast
from dataclasses import fields, replace
from pathlib import Path

import pytest

from lawvm.finland.base_source_set import (
    BaseSourceRole,
    BaseSourceSetOutcome,
    FinlandBaseSourceReadBinding,
    FinlandBaseSourceSetComputation,
    compute_finland_base_source_set,
    make_base_source_set_request,
    make_selected_base_source_use,
)
from lawvm.finland.enactment_genesis import (
    EnactmentGenesisCheckViolation,
    EnactmentGenesisFrontierTerminal,
    EnactmentGenesisFullWorkClaim,
    EnactmentGenesisOutcome,
    InterpretationDispositionKind,
    InterpretationResidualRuleId,
    PredecessorObservationKind,
    PredecessorObservationRow,
    SourceOccurrenceTerminal,
    StructuralDispositionRuleId,
    check_finland_enactment_genesis,
    compute_finland_enactment_genesis,
    make_enactment_genesis_request,
    member_observation_fingerprint,
)
from lawvm.finland.enactment_genesis.check import _dedupe_check_findings
from lawvm.finland.enactment_genesis.account import (
    LegalContentContributionRow,
    contribution_root_for,
    crosswalk_root_for,
    elaboration_account_root_for,
    elaboration_claim_root_for,
    elaboration_root_for,
    genesis_account_root_for,
    genesis_claim_root_for,
    member_root_for,
    occurrence_root_for,
    programme_root_for,
    structural_terminal_root_for,
)
from lawvm.finland.enactment_genesis.original_content_membership import (
    admit_original_content_membership,
    full_original_content_population_root,
)
from lawvm.finland.enactment_genesis.request import (
    revision_syntax_binding_root_for,
)
from lawvm.finland.exact_source_topology import (
    ExactSourceTopologyCheckViolation,
    SourcePopulationChannel,
    SourceTopologyOutcome,
    check_finland_exact_source_topology,
    compute_finland_exact_source_topology,
    make_exact_source_topology_request,
)
from lawvm.finland.exact_source_topology.request import (
    exact_source_topology_request_root,
)
from lawvm.finland.exact_source_topology.syntax import (
    admission_root_for,
    syntax_root_for,
)
from lawvm.finland.source_model import content_digest_witness


_AKN = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"
_TIP = "synthetic_enactment_genesis_lab_v0"


def _akn_act(body_inner: str, *, extra_act_children: str = "") -> bytes:
    return (
        f'<akomaNtoso xmlns="{_AKN}">'
        f"<act>"
        f"{extra_act_children}"
        f"<body>{body_inner}</body>"
        f"</act>"
        f"</akomaNtoso>"
    ).encode()


_LAB_PAYLOAD = _akn_act(
    '<section eId="s1"><num>1</num>'
    "<subsection><p>same</p></subsection>"
    "<subsection><p>same</p></subsection>"
    "</section>"
)


def _closed_bss(
    *,
    work_id: str = "2023/127",
    payload: bytes | None = None,
    revision_id: str = "rev:closed",
    tip_pin: str = _TIP,
    abridged_gap: bool = False,
    later_amendment_digests: tuple[str, ...] = (),
) -> tuple[FinlandBaseSourceSetComputation, bytes, str]:
    raw = _LAB_PAYLOAD if payload is None else payload
    digest = content_digest_witness(raw).digest
    roles = (
        BaseSourceRole.METADATA_EXPRESSION,
        BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
        BaseSourceRole.BODY_TEXT_EXPRESSION,
    )
    uses = tuple(
        make_selected_base_source_use(
            role=role,
            work_id=work_id,
            revision_id=revision_id,
            content_digest=digest,
        )
        for role in roles
    )
    bindings = tuple(
        FinlandBaseSourceReadBinding(
            role=role,
            expected_digest=digest,
            observed_digest=digest,
            abridged_gap_marker_present=abridged_gap,
            pairing_group="consolidated_akn",
        )
        for role in roles
    )
    request = make_base_source_set_request(
        work_id=work_id,
        tip_pin=tip_pin,
        selected_uses=uses,
        read_bindings=bindings,
        later_amendment_digests=later_amendment_digests,
    )
    bss = compute_finland_base_source_set(request)
    return bss, raw, revision_id


def _topology_for(bss, payload: bytes, revision_id: str, *, tip_pin: str = _TIP):
    topology_request = make_exact_source_topology_request(
        tip_pin=tip_pin,
        bss_computation=bss,
        owned_bytes_by_revision={revision_id: payload},
    )
    return compute_finland_exact_source_topology(topology_request)


def _genesis_request(
    bss,
    payload: bytes,
    revision_id: str,
    *,
    tip_pin: str = _TIP,
    predecessor_observations=(),
    exact_source_topology=None,
):
    topology = exact_source_topology or _topology_for(
        bss, payload, revision_id, tip_pin=tip_pin
    )
    return make_enactment_genesis_request(
        tip_pin=tip_pin,
        base_source_set=bss,
        exact_source_topology=topology,
        predecessor_observations=predecessor_observations,
    )


def _matching_predecessors(genesis_members):
    return tuple(
        PredecessorObservationRow(
            observation_id=f"pred:{member.member_id}",
            kind=PredecessorObservationKind.BASE_IR_LOCUS,
            fingerprint=member_observation_fingerprint(member),
            topology_marker=None,
            normalization_marker=None,
            frontier_marker=False,
        )
        for member in genesis_members
    )


def _rehash_genesis(computation, *, outcome=None, request=None, **account_changes):
    resolved_outcome = computation.outcome if outcome is None else outcome
    resolved_request = computation.request if request is None else request
    account = replace(computation.account, **account_changes)
    account = replace(
        account,
        account_root=genesis_account_root_for(
            **{
                f.name: getattr(account, f.name)
                for f in fields(account)
                if f.name != "account_root"
            }
        ),
    )
    interpretation_observation_root = (
        computation.elaboration.account.interpretation_observation.observation_root
    )
    bounded_content_bank_root = (
        computation.bounded_plain_section_content_bank.bank_root
    )
    if resolved_outcome is EnactmentGenesisOutcome.PRODUCED:
        original_content_membership = admit_original_content_membership(
            resolved_request,
            computation.elaboration.account.plain_section_content,
        )
        population_root = (
            None
            if original_content_membership is None
            else original_content_membership.population_root
        )
        programme_root = programme_root_for(
            request_root=resolved_request.request_root,
            account_root=account.account_root,
            outcome=resolved_outcome,
            member_roots=tuple(row.member_root for row in account.members),
            bss_source_set_root=resolved_request.bound_bss_source_set_root,
            bss_claim_root=resolved_request.bound_bss_claim_root,
            interpretation_observation_root=interpretation_observation_root,
            bounded_content_bank_root=bounded_content_bank_root,
            full_original_content_population_root=population_root,
        )
    else:
        original_content_membership = None
        population_root = None
        programme_root = None
    return replace(
        computation,
        request=resolved_request,
        outcome=resolved_outcome,
        account=account,
        programme_root=programme_root,
        claim_root=genesis_claim_root_for(
            request_root=resolved_request.request_root,
            outcome=resolved_outcome,
            account_root=account.account_root,
            programme_root=programme_root,
            interpretation_observation_root=interpretation_observation_root,
            bounded_content_bank_root=bounded_content_bank_root,
            full_work_claim=account.full_work_claim,
            full_original_content_population_root=population_root,
        ),
        original_content_membership=original_content_membership,
    )


def _rehash_elaboration(computation, **account_changes):
    """Astra CE shape: mutate elaboration account and reseal its roots only."""
    old = computation.elaboration
    account = replace(old.account, **account_changes)
    account = replace(
        account,
        account_root=elaboration_account_root_for(
            **{
                field.name: getattr(account, field.name)
                for field in fields(account)
                if field.name != "account_root"
            }
        ),
    )
    root = elaboration_root_for(
        request_root=computation.request.request_root,
        account_root=account.account_root,
        outcome=old.outcome,
    )
    elaboration = replace(
        old,
        account=account,
        elaboration_root=root,
        claim_root=elaboration_claim_root_for(
            request_root=computation.request.request_root,
            outcome=old.outcome,
            account_root=account.account_root,
            elaboration_root=root,
        ),
    )
    return replace(computation, elaboration=elaboration)


def _produced_observation_pair():
    bss, payload, revision_id = _closed_bss()
    draft = compute_finland_enactment_genesis(
        _genesis_request(bss, payload, revision_id)
    )
    request = _genesis_request(
        bss,
        payload,
        revision_id,
        predecessor_observations=_matching_predecessors(draft.account.members),
    )
    computation = compute_finland_enactment_genesis(request)
    assert computation.outcome is EnactmentGenesisOutcome.PRODUCED
    assert computation.account.members
    assert computation.elaboration.account.legal_content_rows
    assert computation.elaboration.account.structural_occurrence_rows
    assert check_finland_enactment_genesis(request, computation) == ()
    return request, computation


def test_closed_bss_produces_observation_programme_without_checked_origin_mint() -> None:
    bss, payload, revision_id = _closed_bss()
    assert bss.outcome is BaseSourceSetOutcome.PRODUCED
    draft_request = _genesis_request(bss, payload, revision_id)
    draft = compute_finland_enactment_genesis(draft_request)
    request = _genesis_request(
        bss,
        payload,
        revision_id,
        predecessor_observations=_matching_predecessors(draft.account.members),
    )
    computation = compute_finland_enactment_genesis(request)
    assert computation.outcome is EnactmentGenesisOutcome.PRODUCED
    assert computation.programme_root is not None
    assert (
        computation.account.full_work_claim
        is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    )
    assert computation.account.compiled_member_count >= 3
    assert computation.account.unexplained_delta_count == 0
    assert check_finland_enactment_genesis(request, computation) == ()
    # No manufactured §6.2 carriers.
    assert not hasattr(computation, "empty_predecessor")
    assert not hasattr(computation, "write_receipts")
    assert not hasattr(computation.account, "insert_operations")


def test_digest_revision_swap_changes_programme_and_claim_roots() -> None:
    left_payload = _akn_act('<section eId="left"/>')
    right_payload = _akn_act('<section eId="right"/>')
    left_bss, _, left_rev = _closed_bss(
        payload=left_payload, revision_id="rev:left"
    )
    right_bss, _, right_rev = _closed_bss(
        payload=right_payload, revision_id="rev:right"
    )
    left_draft = compute_finland_enactment_genesis(
        _genesis_request(left_bss, left_payload, left_rev)
    )
    right_draft = compute_finland_enactment_genesis(
        _genesis_request(right_bss, right_payload, right_rev)
    )
    left_req = _genesis_request(
        left_bss,
        left_payload,
        left_rev,
        predecessor_observations=_matching_predecessors(left_draft.account.members),
    )
    right_req = _genesis_request(
        right_bss,
        right_payload,
        right_rev,
        predecessor_observations=_matching_predecessors(right_draft.account.members),
    )
    left = compute_finland_enactment_genesis(left_req)
    right = compute_finland_enactment_genesis(right_req)
    assert left.claim_root != right.claim_root
    assert left.programme_root != right.programme_root
    assert check_finland_enactment_genesis(left_req, left) == ()
    assert check_finland_enactment_genesis(right_req, right) == ()


def test_non_produced_bss_withholds_genesis_without_redeciding_roles() -> None:
    bss, payload, revision_id = _closed_bss(abridged_gap=True)
    assert bss.outcome is BaseSourceSetOutcome.WITHHELD
    request = _genesis_request(bss, payload, revision_id)
    computation = compute_finland_enactment_genesis(request)
    assert computation.outcome is EnactmentGenesisOutcome.WITHHELD
    assert computation.programme_root is None
    assert (
        computation.account.frontier_terminal
        is EnactmentGenesisFrontierTerminal.SOURCE_GAP_OCCURRENCE
    )
    assert check_finland_enactment_genesis(request, computation) == ()


def test_forge_produced_while_bss_withheld_fails_checker() -> None:
    bss, payload, revision_id = _closed_bss(abridged_gap=True)
    request = _genesis_request(bss, payload, revision_id)
    honest = compute_finland_enactment_genesis(request)
    forged = _rehash_genesis(
        honest,
        outcome=EnactmentGenesisOutcome.PRODUCED,
        frontier_terminal=EnactmentGenesisFrontierTerminal.NONE,
        full_work_claim=EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY,
    )
    violations = check_finland_enactment_genesis(request, forged)
    assert EnactmentGenesisCheckViolation.BSS_NOT_PRODUCED_FORGED in violations


def test_duplicate_looking_members_retain_multiplicity() -> None:
    request, computation = _produced_observation_pair()
    assert computation.account.compiled_member_count >= 3
    # Equal-looking structural subsections remain distinct unsupported rows.
    structural = computation.elaboration.account.structural_occurrence_rows
    assert len(structural) > computation.account.compiled_member_count
    assert all(
        row.terminal is SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
        or row.terminal is SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
        for row in structural
    )
    assert check_finland_enactment_genesis(request, computation) == ()


def test_checker_rejects_hide_unexplained_predecessor_delta() -> None:
    bss, payload, revision_id = _closed_bss()
    draft = compute_finland_enactment_genesis(
        _genesis_request(bss, payload, revision_id)
    )
    # Supply a non-matching predecessor so unexplained exists, then hide it.
    bad_pred = (
        PredecessorObservationRow(
            observation_id="pred:orphan",
            kind=PredecessorObservationKind.BASE_IR_LOCUS,
            fingerprint="sha256:" + ("f" * 64),
            topology_marker=None,
            normalization_marker=None,
            frontier_marker=False,
        ),
    )
    request = _genesis_request(
        bss, payload, revision_id, predecessor_observations=bad_pred
    )
    honest = compute_finland_enactment_genesis(request)
    assert honest.outcome is EnactmentGenesisOutcome.WITHHELD
    assert honest.account.unexplained_delta_count >= 1
    forged = _rehash_genesis(
        honest,
        outcome=EnactmentGenesisOutcome.PRODUCED,
        frontier_terminal=EnactmentGenesisFrontierTerminal.NONE,
        full_work_claim=EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY,
        unexplained_delta_count=0,
        predecessor_deltas=(),
    )
    # Rebuild programme for forged Produced so roots reseal.
    forged = _rehash_genesis(
        forged,
        outcome=EnactmentGenesisOutcome.PRODUCED,
        frontier_terminal=EnactmentGenesisFrontierTerminal.NONE,
        full_work_claim=EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY,
        unexplained_delta_count=0,
        predecessor_deltas=(),
        members=draft.account.members,
        crosswalk=draft.account.crosswalk,
        declared_member_count=draft.account.declared_member_count,
        compiled_member_count=draft.account.compiled_member_count,
        nonpositive_member_count=draft.account.nonpositive_member_count,
    )
    violations = check_finland_enactment_genesis(request, forged)
    assert EnactmentGenesisCheckViolation.UNEXPLAINED_DELTA_HIDDEN in violations


def test_gap_is_not_proved_legal_absence() -> None:
    bss, payload, revision_id = _closed_bss(abridged_gap=True)
    request = _genesis_request(bss, payload, revision_id)
    computation = compute_finland_enactment_genesis(request)
    assert any(
        row.terminal is SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE
        for row in computation.elaboration.account.source_occurrence_rows
    )
    assert all(
        row.terminal is not SourceOccurrenceTerminal.PROVED_LEGAL_ABSENCE
        for row in computation.elaboration.account.source_occurrence_rows
    )


def test_checker_module_does_not_import_producers_or_seed_or_replay() -> None:
    check_path = (
        Path(__file__).resolve().parents[1]
        / "src/lawvm/finland/enactment_genesis/check.py"
    )
    tree = ast.parse(check_path.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported.add(node.module)
    forbidden_substrings = (
        "enactment_genesis.compute",
        "enactment_genesis.elaboration",
        "base_source_set.compute",
        "exact_source_topology.compute",
        "chapter_seed",
        "replay_pipeline",
        "seed_missing_chapters",
        "timeline",
        "oracle",
    )
    joined = " ".join(sorted(imported))
    for needle in forbidden_substrings:
        assert needle not in joined, f"checker imports forbidden module path {needle}"


def test_land_modules_do_not_call_seed_or_replay_or_checked_origin() -> None:
    package = (
        Path(__file__).resolve().parents[1] / "src/lawvm/finland/enactment_genesis"
    )
    forbidden_names = {
        "seed_missing_chapters",
        "prepare_replay_plan",
        "CheckedFinlandBaseOrigin",
        "BaseHistoryOrigin",
        "ReplayPlan",
        "compute_finland_base_source_set",
        "compute_finland_exact_source_topology",
        "_partition_revision",
        "_checker_partition",
    }
    checker_forbidden_names = {
        "propose_interpretation_observation",
        "residual_decision_for_occurrence",
        "_qualify_direct_section_wrapper",
    }
    # The full-scope receiver is the one owner that mints the checked origin.
    origin_owner = "whole_work_original_consumption.py"
    for path in package.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        forbidden = forbidden_names - {"CheckedFinlandBaseOrigin"} if path.name == origin_owner else forbidden_names
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                assert node.id not in forbidden, path.name
                if path.name in {"check.py", "interpretation_check.py"}:
                    assert node.id not in checker_forbidden_names, path.name
            elif isinstance(node, ast.Attribute):
                assert node.attr not in forbidden, path.name
                if path.name in {"check.py", "interpretation_check.py"}:
                    assert node.attr not in checker_forbidden_names, path.name
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert "chapter_seed" not in node.module, path.name
                assert "replay_pipeline" not in node.module, path.name
                assert "base_source_set.compute" not in node.module, path.name
                assert "exact_source_topology.compute" not in node.module, path.name
                if path.name in {"check.py", "interpretation_check.py"}:
                    for alias in node.names:
                        assert alias.name not in checker_forbidden_names, path.name
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    assert "chapter_seed" not in alias.name, path.name
                    assert "replay_pipeline" not in alias.name, path.name


def test_drop_all_legal_content_contributions_fails_checker() -> None:
    """Astra CE: empty contributions + rehashed elaboration + intact members."""
    request, honest = _produced_observation_pair()
    forged = _rehash_elaboration(honest, legal_content_rows=())
    assert forged.outcome is EnactmentGenesisOutcome.PRODUCED
    assert forged.account.members
    assert forged.elaboration.account.legal_content_rows == ()
    assert forged.programme_root == honest.programme_root
    assert forged.claim_root == honest.claim_root
    violations = check_finland_enactment_genesis(request, forged)
    assert (
        EnactmentGenesisCheckViolation.CONTRIBUTION_CONSERVATION_BROKEN in violations
    )
    assert (
        EnactmentGenesisCheckViolation.ELABORATION_PROGRAMME_DEPENDENCY_BROKEN
        in violations
    )


def test_elaboration_programme_dependency_requires_contribution_coverage() -> None:
    """Produced members must equal contribution contributor occurrence ids."""
    request, honest = _produced_observation_pair()
    emptied = tuple(
        LegalContentContributionRow(
            compartment=row.compartment,
            contributor_occurrence_ids=(),
            contribution_root=contribution_root_for(
                compartment=row.compartment,
                contributor_occurrence_ids=(),
            ),
        )
        for row in honest.elaboration.account.legal_content_rows
    )
    forged = _rehash_elaboration(honest, legal_content_rows=emptied)
    violations = check_finland_enactment_genesis(request, forged)
    assert (
        EnactmentGenesisCheckViolation.ELABORATION_PROGRAMME_DEPENDENCY_BROKEN
        in violations
    )
    assert (
        EnactmentGenesisCheckViolation.CONTRIBUTION_CONSERVATION_BROKEN in violations
    )


def test_contribution_root_swap_fails_checker() -> None:
    """Contribution population conserved but contribution_root forged."""
    request, honest = _produced_observation_pair()
    swapped = tuple(
        replace(row, contribution_root="sha256:" + ("0" * 64))
        for row in honest.elaboration.account.legal_content_rows
    )
    forged = _rehash_elaboration(honest, legal_content_rows=swapped)
    violations = check_finland_enactment_genesis(request, forged)
    assert EnactmentGenesisCheckViolation.CONTRIBUTION_ROOT_MISMATCH in violations
    assert (
        EnactmentGenesisCheckViolation.CONTRIBUTION_CONSERVATION_BROKEN
        not in violations
    )


def test_later_amendment_retrojection_contradicts_genesis() -> None:
    later_payload = _akn_act('<section eId="later"/>')
    later = content_digest_witness(later_payload).digest
    bss, payload, revision_id = _closed_bss(
        work_id="1990/1295",
        abridged_gap=True,
        later_amendment_digests=(later,),
    )
    poison_uses = tuple(
        make_selected_base_source_use(
            role=use.role,
            work_id=use.work_id,
            revision_id="rev:later",
            content_digest=later,
        )
        if use.role is BaseSourceRole.BODY_STRUCTURE_EXPRESSION
        else use
        for use in bss.request.selected_uses
    )
    poison_bindings = tuple(
        replace(binding, expected_digest=later, observed_digest=later)
        if binding.role is BaseSourceRole.BODY_STRUCTURE_EXPRESSION
        else binding
        for binding in bss.request.read_bindings
    )
    poison_bss_req = make_base_source_set_request(
        work_id=bss.request.work_id,
        tip_pin=bss.request.tip_pin,
        selected_uses=poison_uses,
        read_bindings=poison_bindings,
        later_amendment_digests=(later,),
    )
    poison_bss = compute_finland_base_source_set(poison_bss_req)
    assert poison_bss.outcome is BaseSourceSetOutcome.CONTRADICTED
    # Topology over the poisoned BSS (missing/mismatched bytes for later rev).
    topology = compute_finland_exact_source_topology(
        make_exact_source_topology_request(
            tip_pin=_TIP,
            bss_computation=poison_bss,
            owned_bytes_by_revision={revision_id: payload, "rev:later": later_payload},
        )
    )
    request = make_enactment_genesis_request(
        tip_pin=_TIP,
        base_source_set=poison_bss,
        exact_source_topology=topology,
    )
    computation = compute_finland_enactment_genesis(request)
    assert computation.outcome is EnactmentGenesisOutcome.CONTRADICTED
    assert computation.programme_root is None
    assert check_finland_enactment_genesis(request, computation) == ()


def test_unselected_occurrence_payload_fails_checker() -> None:
    """Occurrence digest/revision swapped; BSS uses/reads + members frozen."""
    request, honest = _produced_observation_pair()
    rows = list(honest.elaboration.account.source_occurrence_rows)
    poisoned = replace(
        rows[0], content_digest="bb" * 32, revision_id="rev:unselected"
    )
    rows[0] = replace(
        poisoned,
        occurrence_root=occurrence_root_for(
            **{
                field.name: getattr(poisoned, field.name)
                for field in fields(poisoned)
                if field.name != "occurrence_root"
            }
        ),
    )
    forged = _rehash_elaboration(honest, source_occurrence_rows=tuple(rows))
    assert (
        forged.elaboration.elaboration_root
        != honest.elaboration.elaboration_root
    )
    assert forged.programme_root == honest.programme_root
    assert forged.claim_root == honest.claim_root
    violations = check_finland_enactment_genesis(request, forged)
    assert (
        EnactmentGenesisCheckViolation.SELECTED_READ_PAYLOAD_MISMATCH
        in violations
    )


def test_dangling_crosswalk_target_fails_checker() -> None:
    """Crosswalk edge to a nonexistent member must not reseal clean."""
    request, honest = _produced_observation_pair()
    crosswalk = list(honest.account.crosswalk)
    dangling_row = replace(
        crosswalk[0], genesis_member_id="nonexistent:member"
    )
    crosswalk[0] = replace(
        dangling_row,
        crosswalk_root=crosswalk_root_for(
            source_occurrence_id=dangling_row.source_occurrence_id,
            genesis_member_id=dangling_row.genesis_member_id,
            terminal=dangling_row.terminal,
        ),
    )
    forged = _rehash_genesis(honest, crosswalk=tuple(crosswalk))
    assert not any(
        member.member_id == "nonexistent:member"
        for member in honest.account.members
    )
    violations = check_finland_enactment_genesis(request, forged)
    assert EnactmentGenesisCheckViolation.CROSSWALK_DANGLING in violations


def test_duplicate_occurrence_member_cardinality_fails_checker() -> None:
    """Extra distinct member for an already-covered occurrence must fail."""
    request, honest = _produced_observation_pair()
    extra = replace(
        honest.account.members[0], member_id="duplicate:distinct-member"
    )
    extra = replace(
        extra,
        member_root=member_root_for(
            **{
                field.name: getattr(extra, field.name)
                for field in fields(extra)
                if field.name != "member_root"
            }
        ),
    )
    forged = _rehash_genesis(
        honest,
        members=honest.account.members + (extra,),
        declared_member_count=honest.account.declared_member_count + 1,
        compiled_member_count=honest.account.compiled_member_count + 1,
    )
    assert len({m.member_root for m in forged.account.members}) == len(
        forged.account.members
    )
    assert len({m.occurrence_id for m in forged.account.members}) < len(
        forged.account.members
    )
    violations = check_finland_enactment_genesis(request, forged)
    assert (
        EnactmentGenesisCheckViolation.MEMBER_CARDINALITY_MISMATCH in violations
    )


def _dangling_crosswalk_edge(honest):
    """Resealed hostile edge: first honest source → nonexistent member."""
    dangling = replace(
        honest.account.crosswalk[0], genesis_member_id="nonexistent:member"
    )
    return replace(
        dangling,
        crosswalk_root=crosswalk_root_for(
            source_occurrence_id=dangling.source_occurrence_id,
            genesis_member_id=dangling.genesis_member_id,
            terminal=dangling.terminal,
        ),
    )


def test_duplicate_source_dangling_edge_first_fails_checker() -> None:
    """Astra CE: prepend duplicate-source dangling; later honest edge kept."""
    request, honest = _produced_observation_pair()
    edge = _dangling_crosswalk_edge(honest)
    forged = _rehash_genesis(
        honest, crosswalk=(edge,) + honest.account.crosswalk
    )
    assert forged.account.account_root != honest.account.account_root
    violations = check_finland_enactment_genesis(request, forged)
    assert EnactmentGenesisCheckViolation.CROSSWALK_DANGLING in violations
    assert EnactmentGenesisCheckViolation.CROSSWALK_MISMATCH in violations


def test_duplicate_source_dangling_edge_last_fails_checker() -> None:
    """Astra CE order control: append the same duplicate-source dangling edge."""
    request, honest = _produced_observation_pair()
    edge = _dangling_crosswalk_edge(honest)
    forged_first = _rehash_genesis(
        honest, crosswalk=(edge,) + honest.account.crosswalk
    )
    forged_last = _rehash_genesis(
        honest, crosswalk=honest.account.crosswalk + (edge,)
    )
    assert (
        forged_first.account.account_root != forged_last.account.account_root
    )
    assert forged_first.programme_root != forged_last.programme_root
    assert forged_first.claim_root != forged_last.claim_root
    violations = check_finland_enactment_genesis(request, forged_last)
    assert EnactmentGenesisCheckViolation.CROSSWALK_DANGLING in violations
    assert EnactmentGenesisCheckViolation.CROSSWALK_MISMATCH in violations


def test_orphan_source_and_target_crosswalk_edge_fails_checker() -> None:
    """Astra CE: edge from nonexistent:source to nonexistent:member must fail."""
    request, honest = _produced_observation_pair()
    orphan = replace(
        honest.account.crosswalk[0],
        source_occurrence_id="nonexistent:source",
        genesis_member_id="nonexistent:member",
    )
    orphan = replace(
        orphan,
        crosswalk_root=crosswalk_root_for(
            source_occurrence_id=orphan.source_occurrence_id,
            genesis_member_id=orphan.genesis_member_id,
            terminal=orphan.terminal,
        ),
    )
    forged = _rehash_genesis(
        honest, crosswalk=honest.account.crosswalk + (orphan,)
    )
    violations = check_finland_enactment_genesis(request, forged)
    assert EnactmentGenesisCheckViolation.CROSSWALK_MISMATCH in violations
    assert EnactmentGenesisCheckViolation.CROSSWALK_DANGLING in violations


# --- Consumer-join / structural hostiles ---


def test_structural_ledger_distinct_from_role_and_unsupported_for_in_population() -> None:
    request, computation = _produced_observation_pair()
    role_rows = computation.elaboration.account.source_occurrence_rows
    structural = computation.elaboration.account.structural_occurrence_rows
    assert len(structural) > len(role_rows)
    assert request.exact_source_topology.outcome is SourceTopologyOutcome.PRODUCED
    in_pop = [
        row
        for row in structural
        if row.channel is SourcePopulationChannel.IN_POPULATION
    ]
    assert in_pop
    assert all(
        row.terminal is SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
        and row.disposition_rule_id
        == StructuralDispositionRuleId.UNRESOLVED_LEGAL_INTERPRETATION.value
        for row in in_pop
    )
    # Genesis members remain role-level (not one-per-structural-occurrence).
    assert computation.account.compiled_member_count == sum(
        1
        for row in role_rows
        if row.terminal is SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE
    )


def test_foreign_premise_topology_rejected_despite_copied_bss_roots() -> None:
    """Discriminating consumer join: foreign selected uses with copied BSS roots."""
    home_bss, home_payload, home_rev = _closed_bss(revision_id="rev:home")
    foreign_payload = _akn_act('<section eId="foreign"/>')
    foreign_bss, _, foreign_rev = _closed_bss(
        payload=foreign_payload, revision_id="rev:foreign", work_id="lab/foreign"
    )
    foreign_topology_req = make_exact_source_topology_request(
        tip_pin=_TIP,
        bss_computation=foreign_bss,
        owned_bytes_by_revision={foreign_rev: foreign_payload},
    )
    # Copy opaque BSS root labels from the home premise only; keep foreign
    # selected-use records / read bindings / work_id (review receiving CE).
    spliced = replace(
        foreign_topology_req,
        bss_request_root=home_bss.request.request_root,
        bss_account_root=home_bss.account.account_root,
        bss_claim_root=home_bss.claim_root,
        bss_source_set_root=home_bss.source_set_root,
    )
    spliced = replace(
        spliced,
        request_root=exact_source_topology_request_root(
            **{
                f.name: getattr(spliced, f.name)
                for f in fields(spliced)
                if f.name != "request_root"
            }
        ),
    )
    foreign_comp = compute_finland_exact_source_topology(spliced)
    # Topology-local checker accepts its own fixed premise.
    assert check_finland_exact_source_topology(spliced, foreign_comp).violations == ()
    assert spliced.selected_uses != home_bss.request.selected_uses

    draft = compute_finland_enactment_genesis(
        _genesis_request(home_bss, home_payload, home_rev)
    )
    # Attach foreign topology to a home-BSS genesis request (hostile splice).
    hostile_req = make_enactment_genesis_request(
        tip_pin=_TIP,
        base_source_set=home_bss,
        exact_source_topology=foreign_comp,
        predecessor_observations=_matching_predecessors(draft.account.members),
    )
    # Producer still runs; checker must refuse the receiving join.
    hostile_comp = compute_finland_enactment_genesis(hostile_req)
    violations = check_finland_enactment_genesis(hostile_req, hostile_comp)
    assert (
        EnactmentGenesisCheckViolation.TOPOLOGY_BSS_CONTENT_MISMATCH in violations
    )


def test_omit_structural_occurrence_fails_totality() -> None:
    request, honest = _produced_observation_pair()
    rows = honest.elaboration.account.structural_occurrence_rows
    assert len(rows) >= 2
    omitted = rows[1:]
    forged = _rehash_elaboration(
        honest,
        structural_occurrence_rows=omitted,
        declared_structural_count=len(omitted),
        structural_unsupported_count=sum(
            1
            for row in omitted
            if row.terminal is SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
        ),
        structural_evidence_only_count=sum(
            1
            for row in omitted
            if row.terminal
            is SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
        ),
        structural_unavailable_count=0,
        structural_source_gap_count=0,
        structural_other_count=0,
    )
    violations = check_finland_enactment_genesis(request, forged)
    assert EnactmentGenesisCheckViolation.STRUCTURAL_TOTALITY_BROKEN in violations


def test_promote_structural_unsupported_to_emitted_fails() -> None:
    from lawvm.finland.enactment_genesis.check import check_finland_base_elaboration

    request, honest = _produced_observation_pair()
    rows = list(honest.elaboration.account.structural_occurrence_rows)
    target = next(
        row
        for row in rows
        if row.terminal is SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
    )
    promoted = replace(
        target,
        terminal=SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE,
        disposition_rule_id="forged_emit",
    )
    promoted = replace(
        promoted,
        terminal_root=structural_terminal_root_for(
            **{
                f.name: getattr(promoted, f.name)
                for f in fields(promoted)
                if f.name != "terminal_root"
            }
        ),
    )
    new_rows = tuple(promoted if row is target else row for row in rows)
    forged = _rehash_elaboration(
        honest,
        structural_occurrence_rows=new_rows,
        structural_unsupported_count=sum(
            1
            for row in new_rows
            if row.terminal is SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
        ),
        structural_other_count=sum(
            1
            for row in new_rows
            if row.terminal
            not in {
                SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE,
                SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE,
                SourceOccurrenceTerminal.UNAVAILABLE_SOURCE_OCCURRENCE,
                SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE,
            }
        ),
    )
    # Structural-terminal forge: elaboration + genesis named failure; not an
    # interpretation-facet diagnostic (mutation is outside that facet).
    elaboration = check_finland_base_elaboration(request, forged.elaboration)
    genesis = check_finland_enactment_genesis(request, forged)
    assert EnactmentGenesisCheckViolation.STRUCTURAL_TERMINAL_FORBIDDEN in elaboration
    assert EnactmentGenesisCheckViolation.STRUCTURAL_TERMINAL_FORBIDDEN in genesis
    # Role ledger remains intact under this structural-only forge.
    assert forged.elaboration.account.source_occurrence_rows == (
        honest.elaboration.account.source_occurrence_rows
    )


def test_three_roles_one_revision_one_structural_population() -> None:
    request, computation = _produced_observation_pair()
    attempts = request.exact_source_topology.account.attempts
    assert len(attempts) == 1
    assert len(attempts[0].role_use_roots) == 3
    structural = computation.elaboration.account.structural_occurrence_rows
    # Structural rows are not triplicated by role count.
    assert len(structural) == len(attempts[0].occurrences)
    assert len(structural) != 3 or len(attempts[0].occurrences) == 3


def test_empty_carried_syntax_rejected_despite_preserved_root_labels() -> None:
    """Emptied document_element must fail complete frozen-content equality."""
    request, _ = _produced_observation_pair()
    binding = request.revision_syntax_bindings[0]
    assert binding.syntax is not None
    empty = replace(binding.syntax, document_element=None, unit_count=0)
    bad_binding = replace(binding, syntax=empty)
    hostile = make_enactment_genesis_request(
        tip_pin=request.tip_pin,
        base_source_set=request.base_source_set,
        exact_source_topology=request.exact_source_topology,
        revision_syntax_bindings=(bad_binding,),
        predecessor_observations=request.predecessor_observations,
    )
    # Projected hash inputs (root labels) stay identical despite deleted tree.
    assert hostile.request_root == request.request_root
    violations = check_finland_enactment_genesis(
        hostile, compute_finland_enactment_genesis(hostile)
    )
    assert EnactmentGenesisCheckViolation.SYNTAX_BINDING_MISMATCH in violations


def test_emptied_admission_syntax_rejected_despite_preserved_root_labels() -> None:
    """admission.syntax emptied while binding.syntax retained must fail."""
    request, _ = _produced_observation_pair()
    binding = request.revision_syntax_bindings[0]
    assert binding.syntax is not None
    empty = replace(binding.syntax, document_element=None, unit_count=0)
    bad_binding = replace(
        binding, admission=replace(binding.admission, syntax=empty)
    )
    hostile = make_enactment_genesis_request(
        tip_pin=request.tip_pin,
        base_source_set=request.base_source_set,
        exact_source_topology=request.exact_source_topology,
        revision_syntax_bindings=(bad_binding,),
        predecessor_observations=request.predecessor_observations,
    )
    assert hostile.request_root == request.request_root
    violations = check_finland_enactment_genesis(
        hostile, compute_finland_enactment_genesis(hostile)
    )
    assert EnactmentGenesisCheckViolation.SYNTAX_BINDING_MISMATCH in violations


def test_foreign_admission_digest_rejected_despite_preserved_root_labels() -> None:
    """Foreign admission digest must fail complete admission equality."""
    request, _ = _produced_observation_pair()
    binding = request.revision_syntax_bindings[0]
    bad_binding = replace(
        binding,
        admission=replace(binding.admission, owned_bytes_digest="foreign-digest"),
    )
    hostile = make_enactment_genesis_request(
        tip_pin=request.tip_pin,
        base_source_set=request.base_source_set,
        exact_source_topology=request.exact_source_topology,
        revision_syntax_bindings=(bad_binding,),
        predecessor_observations=request.predecessor_observations,
    )
    assert hostile.request_root == request.request_root
    violations = check_finland_enactment_genesis(
        hostile, compute_finland_enactment_genesis(hostile)
    )
    assert EnactmentGenesisCheckViolation.SYNTAX_BINDING_MISMATCH in violations


def test_producer_only_frozen_subset_forgery_with_repaired_roots_rejected() -> None:
    """Forged frozen subset with repaired local roots fails re-admission."""
    request, _ = _produced_observation_pair()
    binding = request.revision_syntax_bindings[0]
    assert binding.syntax is not None
    document = binding.syntax.document_element
    assert document is not None
    # Drop one element child (and its descendants) from the carried tree.
    assert document.children
    dropped = document.children[-1]
    pruned_document = replace(document, children=document.children[:-1])

    def _count_units(unit) -> int:
        return 1 + sum(_count_units(child) for child in unit.children)

    dropped_count = _count_units(dropped)
    spoof_syntax = replace(
        binding.syntax,
        document_element=pruned_document,
        unit_count=binding.syntax.unit_count - dropped_count,
    )
    spoof_syntax = replace(
        spoof_syntax,
        syntax_root=syntax_root_for(
            **{
                f.name: getattr(spoof_syntax, f.name)
                for f in fields(spoof_syntax)
                if f.name != "syntax_root"
            }
        ),
    )
    spoof_admission = replace(binding.admission, syntax=spoof_syntax)
    spoof_admission = replace(
        spoof_admission,
        admission_root=admission_root_for(
            kind=spoof_admission.kind,
            owned_bytes_digest=spoof_admission.owned_bytes_digest,
            parser_freeze_policy_id=spoof_admission.parser_freeze_policy_id,
            syntax_root=spoof_syntax.syntax_root,
            doctype_witness=spoof_admission.doctype_witness,
            diagnostic=spoof_admission.diagnostic,
        ),
    )
    spoof_binding = replace(
        binding,
        admission=spoof_admission,
        syntax=spoof_syntax,
        binding_root=revision_syntax_binding_root_for(
            revision_id=binding.revision_id,
            owned_bytes_digest=binding.owned_bytes_digest,
            parser_freeze_policy_id=binding.parser_freeze_policy_id,
            admission_root=spoof_admission.admission_root,
            syntax_root=spoof_syntax.syntax_root,
        ),
    )
    hostile = make_enactment_genesis_request(
        tip_pin=request.tip_pin,
        base_source_set=request.base_source_set,
        exact_source_topology=request.exact_source_topology,
        revision_syntax_bindings=(spoof_binding,),
        predecessor_observations=request.predecessor_observations,
    )
    assert spoof_binding.binding_root != binding.binding_root
    violations = check_finland_enactment_genesis(
        hostile, compute_finland_enactment_genesis(hostile)
    )
    assert EnactmentGenesisCheckViolation.SYNTAX_BINDING_MISMATCH in violations


def test_embedded_genesis_request_substitution_rejected() -> None:
    """computation.request with substituted evidence must not pass."""
    request, honest = _produced_observation_pair()
    embedded = replace(
        request,
        revision_syntax_bindings=(),
        exact_source_topology=replace(
            request.exact_source_topology, computation_root="foreign-topology"
        ),
    )
    # Leave embedded.request_root at the original value.
    assert embedded.request_root == request.request_root
    forged = replace(honest, request=embedded)
    violations = check_finland_enactment_genesis(request, forged)
    assert EnactmentGenesisCheckViolation.REQUEST_ROOT_MISMATCH in violations


def test_embedded_elaboration_request_substitution_rejected() -> None:
    """elaboration.request with substituted evidence must not pass."""
    request, honest = _produced_observation_pair()
    embedded = replace(
        request,
        revision_syntax_bindings=(),
        exact_source_topology=replace(
            request.exact_source_topology, computation_root="foreign-topology"
        ),
    )
    assert embedded.request_root == request.request_root
    forged = replace(
        honest, elaboration=replace(honest.elaboration, request=embedded)
    )
    violations = check_finland_enactment_genesis(request, forged)
    assert EnactmentGenesisCheckViolation.REQUEST_ROOT_MISMATCH in violations


def test_topology_computation_root_mismatch_preserved_in_consumer_evidence() -> None:
    """Upstream computation_root_mismatch retained as typed evidence."""
    request, _ = _produced_observation_pair()
    bad_topology = replace(
        request.exact_source_topology, computation_root="invalid"
    )
    upstream = check_finland_exact_source_topology(
        bad_topology.request, bad_topology
    ).violations
    assert ExactSourceTopologyCheckViolation.COMPUTATION_ROOT_MISMATCH in upstream
    hostile = make_enactment_genesis_request(
        tip_pin=request.tip_pin,
        base_source_set=request.base_source_set,
        exact_source_topology=bad_topology,
        predecessor_observations=request.predecessor_observations,
    )
    violations = check_finland_enactment_genesis(
        hostile, compute_finland_enactment_genesis(hostile)
    )
    assert EnactmentGenesisCheckViolation.TOPOLOGY_CHECK_VIOLATION in violations
    assert (
        ExactSourceTopologyCheckViolation.COMPUTATION_ROOT_MISMATCH in violations
    )


def test_topology_account_root_mismatch_preserved_in_consumer_evidence() -> None:
    """Upstream account_root / topology_root mismatches retained."""
    request, _ = _produced_observation_pair()
    bad_topology = replace(
        request.exact_source_topology,
        account=replace(
            request.exact_source_topology.account, account_root="invalid"
        ),
    )
    upstream = check_finland_exact_source_topology(
        bad_topology.request, bad_topology
    ).violations
    assert ExactSourceTopologyCheckViolation.ACCOUNT_ROOT_MISMATCH in upstream
    hostile = make_enactment_genesis_request(
        tip_pin=request.tip_pin,
        base_source_set=request.base_source_set,
        exact_source_topology=bad_topology,
        predecessor_observations=request.predecessor_observations,
    )
    violations = check_finland_enactment_genesis(
        hostile, compute_finland_enactment_genesis(hostile)
    )
    assert EnactmentGenesisCheckViolation.TOPOLOGY_CHECK_VIOLATION in violations
    assert ExactSourceTopologyCheckViolation.ACCOUNT_ROOT_MISMATCH in violations
    # Distinct from the computation-root-only failure family.
    assert (
        ExactSourceTopologyCheckViolation.COMPUTATION_ROOT_MISMATCH in violations
        or ExactSourceTopologyCheckViolation.TOPOLOGY_ROOT_MISMATCH in violations
    )


def test_heterogeneous_request_root_mismatch_owners_both_survive() -> None:
    """Upstream topology and consumer request_root mismatches both retain owners."""
    request, _ = _produced_observation_pair()
    bad_topology = replace(
        request.exact_source_topology,
        request=replace(
            request.exact_source_topology.request, request_root="invalid"
        ),
    )
    upstream = check_finland_exact_source_topology(
        bad_topology.request, bad_topology
    ).violations
    assert any(
        v is ExactSourceTopologyCheckViolation.REQUEST_ROOT_MISMATCH
        for v in upstream
    )
    req = make_enactment_genesis_request(
        tip_pin=request.tip_pin,
        base_source_set=request.base_source_set,
        exact_source_topology=bad_topology,
        predecessor_observations=request.predecessor_observations,
    )
    candidate = compute_finland_enactment_genesis(req)
    candidate = replace(
        candidate,
        elaboration=replace(
            candidate.elaboration,
            request=replace(req, revision_syntax_bindings=()),
        ),
    )
    result = check_finland_enactment_genesis(req, candidate)
    assert any(
        v is EnactmentGenesisCheckViolation.REQUEST_ROOT_MISMATCH for v in result
    )
    assert any(
        v is ExactSourceTopologyCheckViolation.REQUEST_ROOT_MISMATCH for v in result
    )
    # String equality alone is not owner identity.
    assert (
        EnactmentGenesisCheckViolation.REQUEST_ROOT_MISMATCH
        == ExactSourceTopologyCheckViolation.REQUEST_ROOT_MISMATCH
    )


def test_heterogeneous_request_root_mismatch_neither_owner_suppresses_other() -> None:
    """Either collection order keeps both nominal REQUEST_ROOT_MISMATCH owners."""
    genesis = EnactmentGenesisCheckViolation.REQUEST_ROOT_MISMATCH
    topology = ExactSourceTopologyCheckViolation.REQUEST_ROOT_MISMATCH
    assert genesis == topology
    assert genesis is not topology
    consumer_first = _dedupe_check_findings([genesis, topology])
    topology_first = _dedupe_check_findings([topology, genesis])
    for ordered in (consumer_first, topology_first):
        assert any(v is genesis for v in ordered)
        assert any(v is topology for v in ordered)
        assert len(ordered) == 2


# --- Interpretation-candidate observation (transparent provisions wrapper) ---


def _wrapper_payload(*section_inners: str, extra_body: str = "") -> bytes:
    sections = "".join(
        f'<section eId="s{i}"><num>{i}</num>{inner}</section>'
        for i, inner in enumerate(section_inners, start=1)
    )
    return _akn_act(
        f'<hcontainer name="statuteProvisionsWrapper">{sections}</hcontainer>'
        f"{extra_body}"
    )


def test_transparent_provisions_wrapper_emits_section_candidates_not_members() -> None:
    payload = _wrapper_payload("<p>alpha</p>", "<p>beta</p>")
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 1
    assert facet.positive_section_count == 2
    assert len(facet.support_edges) == 2
    assert [edge.ordinal for edge in facet.support_edges] == [0, 1]
    # Structural terminals stay unsupported — candidate facet is separate.
    assert all(
        row.terminal is SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
        for row in computation.elaboration.account.structural_occurrence_rows
        if row.channel is SourcePopulationChannel.IN_POPULATION
    )
    # Role-member count unchanged by section candidates.
    assert computation.account.compiled_member_count == 3
    assert check_finland_enactment_genesis(request, computation) == ()


def test_mixed_chapter_and_section_wrapper_is_residual_not_positive() -> None:
    payload = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        '<chapter eId="ch1"><num>1</num></chapter>'
        '<section eId="s39"><num>39</num><p>x</p></section>'
        "</hcontainer>"
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 0
    assert facet.positive_section_count == 0
    assert facet.residual_count == facet.declared_disposition_count
    assert check_finland_enactment_genesis(request, computation) == ()


def test_attachments_named_hcontainer_not_legal_body_candidate() -> None:
    payload = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        '<section eId="s1"><num>1</num><p>a</p></section>'
        "</hcontainer>"
        '<hcontainer name="attachments">'
        '<section eId="att1"><num>A</num><p>annex</p></section>'
        "</hcontainer>"
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 1
    assert facet.positive_section_count == 1
    positive_ids = {
        row.source_occurrence_id for row in facet.transparent_carriers
    } | {row.source_occurrence_id for row in facet.section_candidates}
    # Attachments carrier and its children stay non-positive (not legal-body).
    assert any(
        row.residual_rule_id
        is InterpretationResidualRuleId.ATTACHMENTS_OR_REGION_UNRESOLVED
        for row in facet.residual_witnesses
    )
    assert all(
        row.disposition_kind is not InterpretationDispositionKind.POSITIVE_CANDIDATE
        for row in facet.dispositions
        if row.occurrence_id not in positive_ids
    )
    assert check_finland_enactment_genesis(request, computation) == ()


def test_omit_interpretation_disposition_fails_totality() -> None:
    from dataclasses import replace as dc_replace

    from lawvm.finland.enactment_genesis.account import (
        interpretation_observation_root_for,
    )

    payload = _wrapper_payload("<p>one</p>")
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    facet = honest.elaboration.account.interpretation_observation
    omitted = facet.dispositions[1:]
    forged_facet = dc_replace(
        facet,
        dispositions=omitted,
        declared_disposition_count=len(omitted),
        residual_count=sum(
            1
            for row in omitted
            if row.disposition_kind.value != "positive_candidate"
        ),
        residual_witnesses=facet.residual_witnesses[1:]
        if facet.residual_witnesses
        else (),
        observation_root=interpretation_observation_root_for(
            policy_id=facet.policy_id,
            dispositions=omitted,
            transparent_carriers=facet.transparent_carriers,
            section_candidates=facet.section_candidates,
            support_edges=facet.support_edges,
            residual_witnesses=facet.residual_witnesses[1:]
            if facet.residual_witnesses
            else (),
            declared_disposition_count=len(omitted),
            positive_carrier_count=facet.positive_carrier_count,
            positive_section_count=facet.positive_section_count,
            residual_count=sum(
                1
                for row in omitted
                if row.disposition_kind.value != "positive_candidate"
            ),
        ),
    )
    forged = _rehash_elaboration(
        honest, interpretation_observation=forged_facet
    )
    violations = check_finland_enactment_genesis(request, forged)
    assert EnactmentGenesisCheckViolation.INTERPRETATION_OBSERVATION_VIOLATION in (
        violations
    )


def test_duplicate_support_edge_fails_independent_check() -> None:
    from dataclasses import replace as dc_replace

    from lawvm.finland.enactment_genesis.account import (
        interpretation_observation_root_for,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
        check_interpretation_observation,
    )

    payload = _wrapper_payload("<p>one</p>", "<p>two</p>")
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    facet = honest.elaboration.account.interpretation_observation
    dup_edges = facet.support_edges + (facet.support_edges[0],)
    forged_facet = dc_replace(
        facet,
        support_edges=dup_edges,
        observation_root=interpretation_observation_root_for(
            policy_id=facet.policy_id,
            dispositions=facet.dispositions,
            transparent_carriers=facet.transparent_carriers,
            section_candidates=facet.section_candidates,
            support_edges=dup_edges,
            residual_witnesses=facet.residual_witnesses,
            declared_disposition_count=facet.declared_disposition_count,
            positive_carrier_count=facet.positive_carrier_count,
            positive_section_count=facet.positive_section_count,
            residual_count=facet.residual_count,
        ),
    )
    violations = check_interpretation_observation(request, forged_facet)
    assert InterpretationObservationCheckViolation.SUPPORT_BROKEN in violations


def test_substitute_section_subtree_evidence_fails_check() -> None:
    from dataclasses import replace as dc_replace

    from lawvm.finland.enactment_genesis.account import (
        interpretation_observation_root_for,
        section_node_candidate_root_for,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
        check_interpretation_observation,
    )

    payload = _wrapper_payload("<p>one</p>", "<p>two</p>")
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    facet = honest.elaboration.account.interpretation_observation
    left, right = facet.section_candidates
    swapped = dc_replace(
        left,
        subtree_evidence_root=right.subtree_evidence_root,
        candidate_root=section_node_candidate_root_for(
            candidate_id=left.candidate_id,
            revision_id=left.revision_id,
            source_occurrence_id=left.source_occurrence_id,
            rule_id=left.rule_id,
            source_occurrence_leaf=left.source_occurrence_leaf,
            subtree_evidence_root=right.subtree_evidence_root,
            policy_id=facet.policy_id,
        ),
    )
    new_sections = (swapped, right)
    forged_facet = dc_replace(
        facet,
        section_candidates=new_sections,
        observation_root=interpretation_observation_root_for(
            policy_id=facet.policy_id,
            dispositions=facet.dispositions,
            transparent_carriers=facet.transparent_carriers,
            section_candidates=new_sections,
            support_edges=facet.support_edges,
            residual_witnesses=facet.residual_witnesses,
            declared_disposition_count=facet.declared_disposition_count,
            positive_carrier_count=facet.positive_carrier_count,
            positive_section_count=facet.positive_section_count,
            residual_count=facet.residual_count,
        ),
    )
    violations = check_interpretation_observation(request, forged_facet)
    assert InterpretationObservationCheckViolation.EVIDENCE_MISMATCH in violations


def test_nested_wrapper_does_not_inherit_transparency() -> None:
    """READY: body → qualified wrapper → candidate section → nested wrapper."""
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis.interpretation import index_syntax_units

    payload = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        '<section eId="s1"><num>1</num><p>x</p>'
        '<hcontainer name="statuteProvisionsWrapper">'
        '<section eId="nested"><num>1a</num><p>inner</p></section>'
        "</hcontainer>"
        "</section>"
        "</hcontainer>"
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 1
    assert facet.positive_section_count == 1
    outer_section = facet.section_candidates[0]
    units = index_syntax_units(request.revision_syntax_bindings[0].syntax)
    nested_wrapper = next(
        residual
        for residual in facet.residual_witnesses
        if residual.residual_rule_id
        is InterpretationResidualRuleId.NESTED_OR_FOREIGN_WRAPPER
        and residual.syntax_unit_id is not None
        and units[residual.syntax_unit_id].local_name == "hcontainer"
    )
    assert (
        nested_wrapper.scope_kind
        is InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
    )
    assert nested_wrapper.section_candidate_id == outer_section.candidate_id
    assert (
        nested_wrapper.section_source_occurrence_id
        == outer_section.source_occurrence_id
    )
    assert _interpretation_check_triple(request, computation) == ((), (), ())


def test_meaningful_carrier_text_withholds_transparency() -> None:
    payload = (
        f'<akomaNtoso xmlns="{_AKN}"><act><body>'
        '<hcontainer name="statuteProvisionsWrapper">carrier-text'
        '<section eId="s1"><num>1</num><p>x</p></section>'
        "</hcontainer></body></act></akomaNtoso>"
    ).encode()
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 0
    assert check_finland_enactment_genesis(request, computation) == ()


def test_unsupported_interpretation_policy_yields_nonpositive_facet() -> None:
    payload = _wrapper_payload("<p>one</p>")
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = make_enactment_genesis_request(
        tip_pin=_TIP,
        base_source_set=bss,
        exact_source_topology=_topology_for(bss, raw, revision_id),
        interpretation_observation_policy_id="fi_enactment_genesis_interpretation_foreign_v0",
    )
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 0
    assert facet.positive_section_count == 0
    assert facet.policy_id == "fi_enactment_genesis_interpretation_foreign_v0"
    assert check_finland_enactment_genesis(request, computation) == ()


def test_lab_payload_without_wrapper_is_all_residual_interpretation() -> None:
    bss, raw, revision_id = _closed_bss()
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 0
    assert facet.positive_section_count == 0
    assert facet.residual_count == facet.declared_disposition_count > 0
    assert check_finland_enactment_genesis(request, computation) == ()


def _seal_interpretation_facet(facet, **changes):
    from lawvm.finland.enactment_genesis.account import (
        interpretation_observation_root_for,
    )

    updated = replace(facet, **changes)
    return replace(
        updated,
        observation_root=interpretation_observation_root_for(
            policy_id=updated.policy_id,
            dispositions=updated.dispositions,
            transparent_carriers=updated.transparent_carriers,
            section_candidates=updated.section_candidates,
            support_edges=updated.support_edges,
            residual_witnesses=updated.residual_witnesses,
            declared_disposition_count=updated.declared_disposition_count,
            positive_carrier_count=updated.positive_carrier_count,
            positive_section_count=updated.positive_section_count,
            residual_count=updated.residual_count,
        ),
    )


def _wrapper_with_attachments_pair():
    payload = _wrapper_payload(
        "<p>alpha</p>",
        "<p>beta</p>",
        extra_body='<hcontainer name="attachments"><p>annex</p></hcontainer>',
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    draft = compute_finland_enactment_genesis(
        _genesis_request(bss, raw, revision_id)
    )
    request = _genesis_request(
        bss,
        raw,
        revision_id,
        predecessor_observations=_matching_predecessors(draft.account.members),
    )
    computation = compute_finland_enactment_genesis(request)
    assert check_finland_enactment_genesis(request, computation) == ()
    return request, computation


def test_swapped_positive_disposition_candidates_fail_public_receivers() -> None:
    from lawvm.finland.enactment_genesis.account import (
        interpretation_disposition_root_for,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
        check_interpretation_observation,
    )

    request, honest = _wrapper_with_attachments_pair()
    facet = honest.elaboration.account.interpretation_observation
    positives = [
        row
        for row in facet.dispositions
        if row.disposition_kind is InterpretationDispositionKind.POSITIVE_CANDIDATE
        and row.candidate_id
        in {section.candidate_id for section in facet.section_candidates}
    ]
    left, right = positives[0], positives[1]
    swapped_rows = []
    for row in facet.dispositions:
        if row is left:
            swapped_rows.append(
                replace(
                    row,
                    candidate_id=right.candidate_id,
                    disposition_root=interpretation_disposition_root_for(
                        revision_id=row.revision_id,
                        occurrence_id=row.occurrence_id,
                        disposition_kind=row.disposition_kind,
                        residual_rule_id=row.residual_rule_id,
                        candidate_id=right.candidate_id,
                        policy_id=facet.policy_id,
                    ),
                )
            )
        elif row is right:
            swapped_rows.append(
                replace(
                    row,
                    candidate_id=left.candidate_id,
                    disposition_root=interpretation_disposition_root_for(
                        revision_id=row.revision_id,
                        occurrence_id=row.occurrence_id,
                        disposition_kind=row.disposition_kind,
                        residual_rule_id=row.residual_rule_id,
                        candidate_id=left.candidate_id,
                        policy_id=facet.policy_id,
                    ),
                )
            )
        else:
            swapped_rows.append(row)
    forged_facet = _seal_interpretation_facet(
        facet, dispositions=tuple(swapped_rows)
    )
    assert (
        InterpretationObservationCheckViolation.CANDIDATE_MISMATCH
        in check_interpretation_observation(request, forged_facet)
    )
    forged = _rehash_genesis(
        _rehash_elaboration(honest, interpretation_observation=forged_facet)
    )
    assert EnactmentGenesisCheckViolation.INTERPRETATION_OBSERVATION_VIOLATION in (
        check_finland_enactment_genesis(request, forged)
    )


def test_foreign_support_edge_revision_fails_public_receivers() -> None:
    from lawvm.finland.enactment_genesis.account import (
        interpretation_support_edge_root_for,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
        check_interpretation_observation,
    )

    request, honest = _wrapper_with_attachments_pair()
    facet = honest.elaboration.account.interpretation_observation
    edge = facet.support_edges[0]
    foreign = replace(
        edge,
        revision_id="rev:foreign",
        edge_root=interpretation_support_edge_root_for(
            edge_id=edge.edge_id,
            revision_id="rev:foreign",
            parent_candidate_id=edge.parent_candidate_id,
            child_candidate_id=edge.child_candidate_id,
            child_source_occurrence_id=edge.child_source_occurrence_id,
            ordinal=edge.ordinal,
            policy_id=facet.policy_id,
        ),
    )
    forged_facet = _seal_interpretation_facet(
        facet, support_edges=(foreign,) + facet.support_edges[1:]
    )
    assert (
        InterpretationObservationCheckViolation.SUPPORT_BROKEN
        in check_interpretation_observation(request, forged_facet)
    )
    forged = _rehash_genesis(
        _rehash_elaboration(honest, interpretation_observation=forged_facet)
    )
    assert EnactmentGenesisCheckViolation.INTERPRETATION_OBSERVATION_VIOLATION in (
        check_finland_enactment_genesis(request, forged)
    )


def test_attachment_extra_positive_same_candidate_fails_receivers() -> None:
    from lawvm.finland.enactment_genesis.account import (
        interpretation_disposition_root_for,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
        check_interpretation_observation,
    )

    request, honest = _wrapper_with_attachments_pair()
    facet = honest.elaboration.account.interpretation_observation
    attachment_residual = next(
        row
        for row in facet.residual_witnesses
        if row.residual_rule_id
        is InterpretationResidualRuleId.ATTACHMENTS_OR_REGION_UNRESOLVED
    )
    section_id = facet.section_candidates[0].candidate_id
    new_dispositions = []
    for row in facet.dispositions:
        if row.occurrence_id == attachment_residual.occurrence_id:
            new_dispositions.append(
                replace(
                    row,
                    disposition_kind=InterpretationDispositionKind.POSITIVE_CANDIDATE,
                    residual_rule_id=None,
                    candidate_id=section_id,
                    disposition_root=interpretation_disposition_root_for(
                        revision_id=row.revision_id,
                        occurrence_id=row.occurrence_id,
                        disposition_kind=(
                            InterpretationDispositionKind.POSITIVE_CANDIDATE
                        ),
                        residual_rule_id=None,
                        candidate_id=section_id,
                        policy_id=facet.policy_id,
                    ),
                )
            )
        else:
            new_dispositions.append(row)
    new_residuals = tuple(
        row for row in facet.residual_witnesses if row is not attachment_residual
    )
    forged_facet = _seal_interpretation_facet(
        facet,
        dispositions=tuple(new_dispositions),
        residual_witnesses=new_residuals,
        residual_count=facet.residual_count - 1,
    )
    assert (
        InterpretationObservationCheckViolation.CANDIDATE_MISMATCH
        in check_interpretation_observation(request, forged_facet)
    )
    forged = _rehash_genesis(
        _rehash_elaboration(honest, interpretation_observation=forged_facet)
    )
    assert EnactmentGenesisCheckViolation.INTERPRETATION_OBSERVATION_VIOLATION in (
        check_finland_enactment_genesis(request, forged)
    )


def test_attachment_residual_invent_and_witness_erase_fails_receivers() -> None:
    from typing import cast

    from lawvm.finland.enactment_genesis.account import (
        interpretation_disposition_root_for,
        interpretation_residual_root_for,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
    )

    request, honest = _wrapper_with_attachments_pair()
    facet = honest.elaboration.account.interpretation_observation
    residual = next(
        row
        for row in facet.residual_witnesses
        if row.residual_rule_id
        is InterpretationResidualRuleId.ATTACHMENTS_OR_REGION_UNRESOLVED
    )
    # Unregistered reason string + erased witness — must not reseal as accepted.
    # Covers READY absence-promotion alternative (invented proved_legal_absence).
    invented = cast(InterpretationResidualRuleId, "proved_legal_absence")
    forged_residual = replace(
        residual,
        residual_rule_id=invented,
        witness_snippet=None,
        residual_root=interpretation_residual_root_for(
            revision_id=residual.revision_id,
            occurrence_id=residual.occurrence_id,
            residual_rule_id=invented,
            witness_snippet=None,
            scope_kind=residual.scope_kind,
            section_candidate_id=residual.section_candidate_id,
            section_source_occurrence_id=residual.section_source_occurrence_id,
            source_region_root_occurrence_id=(
                residual.source_region_root_occurrence_id
            ),
            source_body_occurrence_id=residual.source_body_occurrence_id,
            syntax_unit_id=residual.syntax_unit_id,
            source_occurrence_leaf=residual.source_occurrence_leaf,
            local_syntax_evidence_root=residual.local_syntax_evidence_root,
            policy_id=facet.policy_id,
        ),
    )
    new_dispositions = []
    for row in facet.dispositions:
        if row.occurrence_id == residual.occurrence_id:
            new_dispositions.append(
                replace(
                    row,
                    disposition_kind=(
                        InterpretationDispositionKind.OUT_OF_OBSERVATION_SCOPE
                    ),
                    residual_rule_id=invented,
                    disposition_root=interpretation_disposition_root_for(
                        revision_id=row.revision_id,
                        occurrence_id=row.occurrence_id,
                        disposition_kind=(
                            InterpretationDispositionKind.OUT_OF_OBSERVATION_SCOPE
                        ),
                        residual_rule_id=invented,
                        candidate_id=None,
                        policy_id=facet.policy_id,
                    ),
                )
            )
        else:
            new_dispositions.append(row)
    forged_facet = _seal_interpretation_facet(
        facet,
        dispositions=tuple(new_dispositions),
        residual_witnesses=tuple(
            forged_residual if row is residual else row
            for row in facet.residual_witnesses
        ),
    )
    _assert_interp_rejected_by_public_receivers(
        request,
        honest,
        forged_facet,
        relation_violation=InterpretationObservationCheckViolation.RESIDUAL_MISMATCH,
    )


def test_foreign_namespaced_name_attr_does_not_qualify_positive_family() -> None:
    payload = _akn_act(
        '<hcontainer xmlns:x="urn:foreign" x:name="statuteProvisionsWrapper">'
        "<section><p>one</p></section>"
        "</hcontainer>"
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 0
    assert facet.positive_section_count == 0
    assert check_finland_enactment_genesis(request, computation) == ()


def test_unknown_namespaced_outline_attr_does_not_qualify_positive_family() -> None:
    payload = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper"'
        ' xmlns:x="urn:foreign" x:outline="invented">'
        "<section><p>one</p></section>"
        "</hcontainer>"
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 0
    assert facet.positive_section_count == 0
    assert check_finland_enactment_genesis(request, computation) == ()


def test_finlex_outline_attr_preserves_positive_wrapper_family() -> None:
    payload = _akn_act(
        "<hcontainer"
        ' xmlns:finlex="http://data.finlex.fi/schema/finlex"'
        ' finlex:outline="Säädöksen teksti"'
        ' name="statuteProvisionsWrapper">'
        '<section eId="s1"><num>1</num><p>one</p></section>'
        "</hcontainer>"
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 1
    assert facet.positive_section_count == 1
    assert check_finland_enactment_genesis(request, computation) == ()


def test_nonproduced_observation_change_invalidates_unresealed_genesis_claim() -> None:
    from lawvm.finland.enactment_genesis.account import elaboration_claim_root_for

    payload = _wrapper_payload("<p>gap</p>")
    bss, raw, revision_id = _closed_bss(payload=payload, abridged_gap=True)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    assert honest.outcome is not EnactmentGenesisOutcome.PRODUCED
    assert honest.programme_root is None
    facet = honest.elaboration.account.interpretation_observation
    assert len(facet.residual_witnesses) >= 2
    # Semantic observation change (not a transport reorder): mutate one snippet.
    target = facet.residual_witnesses[0]
    mutated = _reseal_residual(
        target,
        policy_id=facet.policy_id,
        witness_snippet=(target.witness_snippet or "") + "|mut",
    )
    forged_facet = _seal_interpretation_facet(
        facet,
        residual_witnesses=tuple(
            mutated if row is target else row for row in facet.residual_witnesses
        ),
    )
    assert forged_facet.observation_root != facet.observation_root
    # Reseal elaboration account/claim (non-produced keeps elaboration_root=None)
    # but leave the outer genesis claim at the prior root.
    forged = _rehash_elaboration(
        honest, interpretation_observation=forged_facet
    )
    elab = forged.elaboration
    elab = replace(
        elab,
        elaboration_root=None,
        claim_root=elaboration_claim_root_for(
            request_root=request.request_root,
            outcome=elab.outcome,
            account_root=elab.account.account_root,
            elaboration_root=None,
        ),
    )
    forged = replace(forged, elaboration=elab)
    assert forged.claim_root == honest.claim_root
    assert EnactmentGenesisCheckViolation.CLAIM_ROOT_MISMATCH in (
        check_finland_enactment_genesis(request, forged)
    )
    # Proper reseal binds the changed observation into the outer claim.
    # Mutated snippet fails the relation checker; claim root still moves.
    resealed = _rehash_genesis(forged)
    assert resealed.claim_root != honest.claim_root
    assert EnactmentGenesisCheckViolation.INTERPRETATION_OBSERVATION_VIOLATION in (
        check_finland_enactment_genesis(request, resealed)
    )


def test_nonproduced_scope_witness_change_fails_claim_and_receivers() -> None:
    """READY: change residual scope/witness in a non-produced result."""
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis.account import elaboration_claim_root_for
    from lawvm.finland.enactment_genesis.check import check_finland_base_elaboration
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
        check_interpretation_observation,
    )

    payload = _wrapper_payload("<p>gap</p>")
    bss, raw, revision_id = _closed_bss(payload=payload, abridged_gap=True)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    assert honest.outcome is not EnactmentGenesisOutcome.PRODUCED
    assert honest.programme_root is None
    facet = honest.elaboration.account.interpretation_observation
    target = next(
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is not InterpretationResidualScopeKind.SCOPE_UNAVAILABLE_OR_UNSUPPORTED
        and row.local_syntax_evidence_root is not None
    )
    wrong_scope = InterpretationResidualScopeKind.SCOPE_UNAVAILABLE_OR_UNSUPPORTED
    mutated = _reseal_residual(
        target,
        policy_id=facet.policy_id,
        scope_kind=wrong_scope,
        section_candidate_id=None,
        section_source_occurrence_id=None,
        source_region_root_occurrence_id=None,
        source_body_occurrence_id=None,
        local_syntax_evidence_root="forged-local-syntax-evidence",
    )
    forged_facet = _seal_interpretation_facet(
        facet,
        residual_witnesses=tuple(
            mutated if row is target else row for row in facet.residual_witnesses
        ),
    )
    assert forged_facet.observation_root != facet.observation_root
    # Reseal inner elaboration commitments; leave outer genesis claim stale.
    forged = _rehash_elaboration(
        honest, interpretation_observation=forged_facet
    )
    elab = forged.elaboration
    elab = replace(
        elab,
        elaboration_root=None,
        claim_root=elaboration_claim_root_for(
            request_root=request.request_root,
            outcome=elab.outcome,
            account_root=elab.account.account_root,
            elaboration_root=None,
        ),
    )
    forged = replace(forged, elaboration=elab)
    assert forged.claim_root == honest.claim_root
    assert EnactmentGenesisCheckViolation.CLAIM_ROOT_MISMATCH in (
        check_finland_enactment_genesis(request, forged)
    )
    # Full reseal moves the claim but cannot make the wrong relation pass.
    resealed = _rehash_genesis(forged)
    assert resealed.claim_root != honest.claim_root
    relation = check_interpretation_observation(request, forged_facet)
    elaboration = check_finland_base_elaboration(request, resealed.elaboration)
    genesis = check_finland_enactment_genesis(request, resealed)
    assert InterpretationObservationCheckViolation.SCOPE_MISMATCH in relation or (
        InterpretationObservationCheckViolation.EVIDENCE_MISMATCH in relation
    )
    assert (
        InterpretationObservationCheckViolation.SCOPE_MISMATCH in elaboration
        or InterpretationObservationCheckViolation.EVIDENCE_MISMATCH in elaboration
        or EnactmentGenesisCheckViolation.INTERPRETATION_OBSERVATION_VIOLATION
        in elaboration
    )
    assert EnactmentGenesisCheckViolation.INTERPRETATION_OBSERVATION_VIOLATION in (
        genesis
    )


def test_refused_and_missing_syntax_remain_nonpositive_at_interpretation_receivers() -> (
    None
):
    """READY: refused admission / missing syntax — no fictional anchors."""
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis.check import check_finland_base_elaboration
    from lawvm.finland.enactment_genesis.interpretation_check import (
        check_interpretation_observation,
    )
    from lawvm.finland.exact_source_topology import SourceTopologyOutcome
    from lawvm.finland.exact_source_topology.syntax import FrozenSyntaxAdmissionKind

    cases = (
        (
            b"<act><body>" + b"<x>" * 300 + b"</x>" * 300 + b"</body></act>",
            "lab/capacity-refused",
            SourceTopologyOutcome.UNAVAILABLE,
            FrozenSyntaxAdmissionKind.UNAVAILABLE_RESOURCE,
        ),
        (
            b"<act><body>",
            "lab/malformed-refused",
            SourceTopologyOutcome.WITHHELD,
            FrozenSyntaxAdmissionKind.WITHHELD_MALFORMED,
        ),
    )
    for raw, work_id, topo_outcome, admission_kind in cases:
        bss, payload, revision_id = _closed_bss(payload=raw, work_id=work_id)
        request = _genesis_request(bss, payload, revision_id)
        assert request.exact_source_topology.outcome is topo_outcome
        binding = request.revision_syntax_bindings[0]
        assert binding.syntax is None
        assert binding.admission.kind is admission_kind
        assert binding.admission.diagnostic is not None
        computation = compute_finland_enactment_genesis(request)
        facet = computation.elaboration.account.interpretation_observation
        assert facet.positive_carrier_count == 0
        assert facet.positive_section_count == 0
        assert facet.section_candidates == ()
        assert facet.transparent_carriers == ()
        assert all(
            row.section_candidate_id is None
            and row.source_region_root_occurrence_id is None
            and row.source_body_occurrence_id is None
            for row in facet.residual_witnesses
        )
        assert all(
            row.scope_kind
            is InterpretationResidualScopeKind.SCOPE_UNAVAILABLE_OR_UNSUPPORTED
            for row in facet.residual_witnesses
        )
        # Empty residual rows do not invent a positive empty document.
        assert check_interpretation_observation(request, facet) == ()
        assert check_finland_base_elaboration(request, computation.elaboration) == ()
        assert check_finland_enactment_genesis(request, computation) == ()


def _rejected_unknown_outline_wrapper_pair():
    """Honest residual wrapper with foreign namespaced outline (non-positive)."""
    payload = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper"'
        ' xmlns:x="urn:foreign" x:outline="invented">'
        "<section><p>one</p></section>"
        "</hcontainer>"
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    draft = compute_finland_enactment_genesis(request)
    request = _genesis_request(
        bss,
        raw,
        revision_id,
        predecessor_observations=_matching_predecessors(draft.account.members),
    )
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 0
    assert facet.positive_section_count == 0
    assert any(
        row.residual_rule_id
        is InterpretationResidualRuleId.CARRIER_TEXT_TAIL_OR_UNKNOWN_ATTRIBUTE
        for row in facet.residual_witnesses
    )
    assert check_finland_enactment_genesis(request, computation) == ()
    return request, computation


def test_poisoned_producer_wrapper_classifier_does_not_reach_checkers() -> None:
    """Honest check must not call / raise via producer wrapper classifier."""
    from unittest.mock import patch

    from lawvm.finland.enactment_genesis.check import (
        check_finland_base_elaboration,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        check_interpretation_observation,
    )

    request, honest = _rejected_unknown_outline_wrapper_pair()
    facet = honest.elaboration.account.interpretation_observation

    def poison(**_kwargs):
        raise AssertionError("producer wrapper classifier reached from checker")

    classifier = (
        "lawvm.finland.enactment_genesis.interpretation"
        "._qualify_direct_section_wrapper"
    )
    with patch(classifier, poison):
        assert check_interpretation_observation(request, facet) == ()
        assert check_finland_base_elaboration(request, honest.elaboration) == ()
        assert check_finland_enactment_genesis(request, honest) == ()


def test_injected_wrong_residual_reason_fails_independent_checkers() -> None:
    """Wrong closed residual from poisoned producer must fail all receivers."""
    from unittest.mock import patch

    from lawvm.finland.enactment_genesis.check import (
        check_finland_base_elaboration,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
        check_interpretation_observation,
    )

    request, _honest = _rejected_unknown_outline_wrapper_pair()
    classifier = (
        "lawvm.finland.enactment_genesis.interpretation"
        "._qualify_direct_section_wrapper"
    )
    with patch(
        classifier,
        return_value=(False, InterpretationResidualRuleId.SYNTAX_UNAVAILABLE),
    ):
        mutant = compute_finland_enactment_genesis(request)
        facet = mutant.elaboration.account.interpretation_observation
        assert any(
            row.residual_rule_id is InterpretationResidualRuleId.SYNTAX_UNAVAILABLE
            and row.witness_snippet is not None
            for row in facet.residual_witnesses
        )
        relation = check_interpretation_observation(request, facet)
        elaboration = check_finland_base_elaboration(request, mutant.elaboration)
        genesis = check_finland_enactment_genesis(request, mutant)
        assert InterpretationObservationCheckViolation.RESIDUAL_MISMATCH in relation
        assert InterpretationObservationCheckViolation.RESIDUAL_MISMATCH in (
            elaboration
        )
        assert EnactmentGenesisCheckViolation.INTERPRETATION_OBSERVATION_VIOLATION in (
            genesis
        )


def test_restored_classifier_still_rejects_injected_wrong_residual() -> None:
    """Discriminating control: same frozen wrong computation fails after restore."""
    from unittest.mock import patch

    from lawvm.finland.enactment_genesis.check import (
        check_finland_base_elaboration,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
        check_interpretation_observation,
    )

    request, _honest = _rejected_unknown_outline_wrapper_pair()
    classifier = (
        "lawvm.finland.enactment_genesis.interpretation"
        "._qualify_direct_section_wrapper"
    )
    with patch(
        classifier,
        return_value=(False, InterpretationResidualRuleId.SYNTAX_UNAVAILABLE),
    ):
        mutant = compute_finland_enactment_genesis(request)
    # Classifier restored; frozen wrong residual must still fail checkers.
    relation = check_interpretation_observation(
        request, mutant.elaboration.account.interpretation_observation
    )
    elaboration = check_finland_base_elaboration(request, mutant.elaboration)
    genesis = check_finland_enactment_genesis(request, mutant)
    assert InterpretationObservationCheckViolation.RESIDUAL_MISMATCH in relation
    assert InterpretationObservationCheckViolation.RESIDUAL_MISMATCH in elaboration
    assert EnactmentGenesisCheckViolation.INTERPRETATION_OBSERVATION_VIOLATION in (
        genesis
    )


# --- Nested residual scope / exact local syntax witnesses ---


def _deep_nested_section_payload() -> bytes:
    return _wrapper_payload(
        "<heading>H</heading>"
        "<subsection><content><p>body</p>"
        '<table><tr><td><ref href="#x">cell</ref></td></tr></table>'
        "</content></subsection>"
        "<!-- note -->"
        "<?nested-residual-scope data?>"
        '<p xmlns="urn:foreign-obs">same-local-name</p>'
        "<unknownThing>x</unknownThing>"
        "<section eId=\"nested\"><num>1a</num><p>inner</p></section>",
        "<p>sibling-section</p>",
        extra_body=(
            '<hcontainer name="attachments"><p>annex</p></hcontainer>'
            '<hcontainer name="conclusions"><p>end</p></hcontainer>'
        ),
    )


def _assert_interp_rejected_by_public_receivers(
    request,
    honest,
    forged_facet,
    *,
    relation_violation,
):
    """Resealed mutant must fail relation + both public receivers."""
    from lawvm.finland.enactment_genesis.check import (
        check_finland_base_elaboration,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
        check_interpretation_observation,
    )

    relation = check_interpretation_observation(request, forged_facet)
    assert relation_violation in relation
    forged = _rehash_genesis(
        _rehash_elaboration(honest, interpretation_observation=forged_facet)
    )
    elaboration = check_finland_base_elaboration(request, forged.elaboration)
    genesis = check_finland_enactment_genesis(request, forged)
    assert relation_violation in elaboration
    assert EnactmentGenesisCheckViolation.INTERPRETATION_OBSERVATION_VIOLATION in (
        elaboration
    )
    assert EnactmentGenesisCheckViolation.INTERPRETATION_OBSERVATION_VIOLATION in (
        genesis
    )
    # Named scope diagnostic must survive into the public aggregate when that
    # is the relation failure class.
    if relation_violation is InterpretationObservationCheckViolation.SCOPE_MISMATCH:
        assert InterpretationObservationCheckViolation.SCOPE_MISMATCH in genesis
    return relation, elaboration, genesis


def _nested_scope_pair():
    payload = _deep_nested_section_payload()
    bss, raw, revision_id = _closed_bss(payload=payload)
    draft = compute_finland_enactment_genesis(
        _genesis_request(bss, raw, revision_id)
    )
    request = _genesis_request(
        bss,
        raw,
        revision_id,
        predecessor_observations=_matching_predecessors(draft.account.members),
    )
    computation = compute_finland_enactment_genesis(request)
    assert check_finland_enactment_genesis(request, computation) == ()
    return request, computation


def _reseal_residual(row, *, policy_id: str, **changes):
    from lawvm.finland.enactment_genesis.account import (
        interpretation_residual_root_for,
    )

    updated = replace(row, **changes)
    return replace(
        updated,
        residual_root=interpretation_residual_root_for(
            revision_id=updated.revision_id,
            occurrence_id=updated.occurrence_id,
            residual_rule_id=updated.residual_rule_id,
            witness_snippet=updated.witness_snippet,
            scope_kind=updated.scope_kind,
            section_candidate_id=updated.section_candidate_id,
            section_source_occurrence_id=updated.section_source_occurrence_id,
            source_region_root_occurrence_id=(
                updated.source_region_root_occurrence_id
            ),
            source_body_occurrence_id=updated.source_body_occurrence_id,
            syntax_unit_id=updated.syntax_unit_id,
            source_occurrence_leaf=updated.source_occurrence_leaf,
            local_syntax_evidence_root=updated.local_syntax_evidence_root,
            policy_id=policy_id,
        ),
    )


def test_nested_residual_scopes_bind_section_candidates_and_sibling_regions() -> None:
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis.interpretation_check import (
        check_interpretation_observation,
    )

    request, computation = _nested_scope_pair()
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 1
    assert facet.positive_section_count == 2
    section_ids = {row.candidate_id for row in facet.section_candidates}
    section_occ_ids = {
        row.source_occurrence_id for row in facet.section_candidates
    }
    section_scoped = [
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
    ]
    sibling_scoped = [
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
    ]
    assert section_scoped
    assert sibling_scoped
    assert {row.section_candidate_id for row in section_scoped} <= section_ids
    assert {
        row.section_source_occurrence_id for row in section_scoped
    } <= section_occ_ids
    # Nested section under a positive section is residual, not a new candidate.
    nested_section_residuals = [
        row
        for row in section_scoped
        if row.residual_rule_id
        is InterpretationResidualRuleId.NESTED_CONTENT_UNINTERPRETED
    ]
    assert nested_section_residuals
    assert all(row.candidate_id is None for row in facet.dispositions if (
        row.occurrence_id in {r.occurrence_id for r in nested_section_residuals}
    ))
    # Sibling regions anchor to source-region roots, never to a section candidate.
    assert all(row.section_candidate_id is None for row in sibling_scoped)
    assert all(
        row.source_region_root_occurrence_id is not None
        and row.source_body_occurrence_id is not None
        for row in sibling_scoped
    )
    # Exact local witnesses present for available syntax residuals.
    assert all(
        row.local_syntax_evidence_root is not None
        and row.syntax_unit_id is not None
        for row in section_scoped + sibling_scoped
    )
    assert check_interpretation_observation(request, facet) == ()
    # Structural terminals stay unsupported; no LegalAddress / mint flags.
    assert all(
        row.terminal is SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
        for row in computation.elaboration.account.structural_occurrence_rows
        if row.channel is SourcePopulationChannel.IN_POPULATION
    )
    assert computation.account.compiled_member_count == 3
    assert computation.account.full_work_claim is (
        EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    )


def _section_descendant_residual_by_local_name(request, facet, local_name: str):
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis.interpretation import index_syntax_units

    bindings = {b.revision_id: b for b in request.revision_syntax_bindings}
    for row in facet.residual_witnesses:
        if row.scope_kind is not (
            InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
        ):
            continue
        if row.syntax_unit_id is None:
            continue
        binding = bindings.get(row.revision_id)
        if binding is None or binding.syntax is None:
            continue
        unit = index_syntax_units(binding.syntax).get(row.syntax_unit_id)
        if unit is not None and unit.local_name == local_name:
            return row, unit
    raise AssertionError(f"no section-descendant residual with local_name={local_name}")


@pytest.mark.parametrize(
    "local_name",
    ("td", "ref", "unknownThing", "section"),
)
def test_omit_deep_nested_residual_fails_despite_section_subtree_hash(
    local_name: str,
) -> None:
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
    )

    request, honest = _nested_scope_pair()
    facet = honest.elaboration.account.interpretation_observation
    target, _unit = _section_descendant_residual_by_local_name(
        request, facet, local_name
    )
    omitted_residuals = tuple(
        row for row in facet.residual_witnesses if row is not target
    )
    omitted_dispositions = tuple(
        row
        for row in facet.dispositions
        if not (
            row.revision_id == target.revision_id
            and row.occurrence_id == target.occurrence_id
        )
    )
    forged_facet = _seal_interpretation_facet(
        facet,
        dispositions=omitted_dispositions,
        residual_witnesses=omitted_residuals,
        declared_disposition_count=len(omitted_dispositions),
        residual_count=sum(
            1
            for row in omitted_dispositions
            if row.disposition_kind
            is not InterpretationDispositionKind.POSITIVE_CANDIDATE
        ),
    )
    # Section subtree evidence roots unchanged — ancestor hash must not absorb.
    assert forged_facet.section_candidates == facet.section_candidates
    _assert_interp_rejected_by_public_receivers(
        request,
        honest,
        forged_facet,
        relation_violation=InterpretationObservationCheckViolation.TOTALITY_BROKEN,
    )


def test_swap_section_residual_anchors_fails_scope_check() -> None:
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
    )

    request, honest = _nested_scope_pair()
    facet = honest.elaboration.account.interpretation_observation
    left, right = facet.section_candidates
    section_residuals = [
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
        and row.section_candidate_id == left.candidate_id
    ]
    assert section_residuals
    target = section_residuals[0]
    swapped = _reseal_residual(
        target,
        policy_id=facet.policy_id,
        section_candidate_id=right.candidate_id,
        section_source_occurrence_id=right.source_occurrence_id,
    )
    forged_facet = _seal_interpretation_facet(
        facet,
        residual_witnesses=tuple(
            swapped if row is target else row for row in facet.residual_witnesses
        ),
    )
    _assert_interp_rejected_by_public_receivers(
        request,
        honest,
        forged_facet,
        relation_violation=InterpretationObservationCheckViolation.SCOPE_MISMATCH,
    )


def test_mixed_wrapper_nested_content_does_not_acquire_section_scope() -> None:
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind

    payload = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        '<chapter eId="ch1"><num>1</num></chapter>'
        '<section eId="s39"><num>39</num><p>x</p></section>'
        "</hcontainer>"
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 0
    assert facet.positive_section_count == 0
    assert any(
        row.residual_rule_id
        is InterpretationResidualRuleId.NESTED_CONTENT_UNINTERPRETED
        for row in facet.residual_witnesses
    )
    assert all(
        row.scope_kind
        is not InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
        for row in facet.residual_witnesses
    )
    assert check_finland_enactment_genesis(request, computation) == ()


def test_sibling_attachments_not_attached_to_nearby_section_candidate() -> None:
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind

    request, computation = _wrapper_with_attachments_pair()
    facet = computation.elaboration.account.interpretation_observation
    attachment_rows = [
        row
        for row in facet.residual_witnesses
        if row.residual_rule_id
        is InterpretationResidualRuleId.ATTACHMENTS_OR_REGION_UNRESOLVED
        or (
            row.scope_kind
            is InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
            and row.witness_snippet is not None
            and "attachments" in row.witness_snippet
        )
    ]
    assert attachment_rows
    sibling_under_attachments = [
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
    ]
    assert sibling_under_attachments
    assert all(
        row.section_candidate_id is None for row in sibling_under_attachments
    )
    # Each sibling occurrence accounted once.
    sibling_keys = [
        (row.revision_id, row.occurrence_id) for row in sibling_under_attachments
    ]
    assert len(sibling_keys) == len(set(sibling_keys))


def test_drop_sibling_descendant_fails_totality() -> None:
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
    )

    request, honest = _nested_scope_pair()
    facet = honest.elaboration.account.interpretation_observation
    sibling = next(
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
        and row.occurrence_id != row.source_region_root_occurrence_id
    )
    omitted_residuals = tuple(
        row for row in facet.residual_witnesses if row is not sibling
    )
    omitted_dispositions = tuple(
        row
        for row in facet.dispositions
        if not (
            row.revision_id == sibling.revision_id
            and row.occurrence_id == sibling.occurrence_id
        )
    )
    forged_facet = _seal_interpretation_facet(
        facet,
        dispositions=omitted_dispositions,
        residual_witnesses=omitted_residuals,
        declared_disposition_count=len(omitted_dispositions),
        residual_count=len(omitted_residuals),
    )
    _assert_interp_rejected_by_public_receivers(
        request,
        honest,
        forged_facet,
        relation_violation=InterpretationObservationCheckViolation.TOTALITY_BROKEN,
    )


def test_sibling_anchor_moved_to_another_body_fails_scope() -> None:
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
    )

    request, honest = _nested_scope_pair()
    facet = honest.elaboration.account.interpretation_observation
    sibling = next(
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
    )
    # Wrong body occurrence — not the checked primary-body parent of the region.
    moved = _reseal_residual(
        sibling,
        policy_id=facet.policy_id,
        source_body_occurrence_id="occ:wrong-body",
    )
    forged_facet = _seal_interpretation_facet(
        facet,
        residual_witnesses=tuple(
            moved if row is sibling else row for row in facet.residual_witnesses
        ),
    )
    _assert_interp_rejected_by_public_receivers(
        request,
        honest,
        forged_facet,
        relation_violation=InterpretationObservationCheckViolation.SCOPE_MISMATCH,
    )


def test_sibling_anchor_moved_to_another_region_root_fails_scope() -> None:
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
    )

    request, honest = _nested_scope_pair()
    facet = honest.elaboration.account.interpretation_observation
    sibling = next(
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
        and row.occurrence_id != row.source_region_root_occurrence_id
    )
    other_root = next(
        row.source_region_root_occurrence_id
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
        and row.source_region_root_occurrence_id
        != sibling.source_region_root_occurrence_id
    )
    moved = _reseal_residual(
        sibling,
        policy_id=facet.policy_id,
        source_region_root_occurrence_id=other_root,
    )
    forged_facet = _seal_interpretation_facet(
        facet,
        residual_witnesses=tuple(
            moved if row is sibling else row for row in facet.residual_witnesses
        ),
    )
    _assert_interp_rejected_by_public_receivers(
        request,
        honest,
        forged_facet,
        relation_violation=InterpretationObservationCheckViolation.SCOPE_MISMATCH,
    )


def test_sibling_anchor_moved_to_another_revision_fails_scope() -> None:
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
    )

    request, honest = _nested_scope_pair()
    facet = honest.elaboration.account.interpretation_observation
    sibling = next(
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
    )
    moved = _reseal_residual(
        sibling,
        policy_id=facet.policy_id,
        revision_id="rev:other-revision",
    )
    forged_facet = _seal_interpretation_facet(
        facet,
        residual_witnesses=tuple(
            moved if row is sibling else row for row in facet.residual_witnesses
        ),
    )
    _assert_interp_rejected_by_public_receivers(
        request,
        honest,
        forged_facet,
        relation_violation=InterpretationObservationCheckViolation.TOTALITY_BROKEN,
    )


def _section_scoped_residual_with_unit(request, facet):
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis.interpretation import index_syntax_units

    bindings = {b.revision_id: b for b in request.revision_syntax_bindings}
    for row in facet.residual_witnesses:
        if row.scope_kind is not (
            InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
        ):
            continue
        if row.syntax_unit_id is None or row.local_syntax_evidence_root is None:
            continue
        binding = bindings.get(row.revision_id)
        if binding is None or binding.syntax is None:
            continue
        unit = index_syntax_units(binding.syntax).get(row.syntax_unit_id)
        if unit is not None:
            return row, unit
    raise AssertionError("no section-scoped residual with syntax unit")


def _forge_local_evidence(unit, **field_overrides) -> str:
    from lawvm.substrate.roots import leaf_hash

    payload = {
        "unit_id": unit.unit_id,
        "kind": str(unit.kind),
        "namespace_uri": unit.namespace_uri,
        "local_name": unit.local_name,
        "attributes": [list(pair) for pair in unit.attributes],
        "text": unit.text,
        "tail": unit.tail,
        "ordered_child_unit_ids": [child.unit_id for child in unit.children],
    }
    payload.update(field_overrides)
    return leaf_hash(
        "fi.enactment_genesis.interpretation.local_syntax_evidence",
        payload,
    )


def test_local_syntax_witness_rejects_isolated_tail_only_mutation() -> None:
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
    )

    request, honest = _nested_scope_pair()
    facet = honest.elaboration.account.interpretation_observation
    target, unit = _section_scoped_residual_with_unit(request, facet)
    forged_evidence = _forge_local_evidence(
        unit, tail=(unit.tail or "") + "TAIL_ONLY_MUTATION"
    )
    assert forged_evidence != target.local_syntax_evidence_root
    # Snippet may stay identical; exact local evidence must still move.
    forged_row = _reseal_residual(
        target,
        policy_id=facet.policy_id,
        local_syntax_evidence_root=forged_evidence,
    )
    forged_facet = _seal_interpretation_facet(
        facet,
        residual_witnesses=tuple(
            forged_row if row is target else row
            for row in facet.residual_witnesses
        ),
    )
    _assert_interp_rejected_by_public_receivers(
        request,
        honest,
        forged_facet,
        relation_violation=InterpretationObservationCheckViolation.SCOPE_MISMATCH,
    )


def test_local_syntax_witness_rejects_isolated_seventh_attribute_mutation() -> None:
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis.interpretation import index_syntax_units
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
    )

    # Six snippet-visible attrs plus a seventh beyond the diagnostic attr count.
    attrs = " ".join(f'a{i}="v{i}"' for i in range(7))
    payload = _wrapper_payload(f"<p {attrs}>body</p>")
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    assert check_finland_enactment_genesis(request, honest) == ()
    facet = honest.elaboration.account.interpretation_observation
    bindings = {b.revision_id: b for b in request.revision_syntax_bindings}
    target = None
    unit = None
    for row in facet.residual_witnesses:
        if row.scope_kind is not (
            InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
        ):
            continue
        binding = bindings.get(row.revision_id)
        if binding is None or binding.syntax is None or row.syntax_unit_id is None:
            continue
        candidate = index_syntax_units(binding.syntax).get(row.syntax_unit_id)
        if candidate is not None and len(candidate.attributes) >= 7:
            target, unit = row, candidate
            break
    assert target is not None and unit is not None
    mutated_attrs = [list(pair) for pair in unit.attributes]
    mutated_attrs[6] = [mutated_attrs[6][0], mutated_attrs[6][1] + "-X"]
    forged_evidence = _forge_local_evidence(unit, attributes=mutated_attrs)
    assert forged_evidence != target.local_syntax_evidence_root
    forged_row = _reseal_residual(
        target,
        policy_id=facet.policy_id,
        local_syntax_evidence_root=forged_evidence,
    )
    forged_facet = _seal_interpretation_facet(
        facet,
        residual_witnesses=tuple(
            forged_row if row is target else row
            for row in facet.residual_witnesses
        ),
    )
    _assert_interp_rejected_by_public_receivers(
        request,
        honest,
        forged_facet,
        relation_violation=InterpretationObservationCheckViolation.SCOPE_MISMATCH,
    )


def test_comment_pi_and_foreign_same_local_name_under_candidate() -> None:
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis.interpretation import index_syntax_units
    from lawvm.finland.exact_source_topology.syntax import FrozenSyntaxUnitKind

    request, computation = _nested_scope_pair()
    facet = computation.elaboration.account.interpretation_observation
    bindings = {
        b.revision_id: b for b in request.revision_syntax_bindings
    }
    found: dict[str, tuple] = {}
    for row in facet.residual_witnesses:
        if row.scope_kind is not (
            InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
        ):
            continue
        binding = bindings.get(row.revision_id)
        if binding is None or binding.syntax is None or row.syntax_unit_id is None:
            continue
        unit = index_syntax_units(binding.syntax).get(row.syntax_unit_id)
        if unit is None:
            continue
        if unit.kind is FrozenSyntaxUnitKind.COMMENT:
            found["comment"] = (row, unit)
        elif unit.kind is FrozenSyntaxUnitKind.PROCESSING_INSTRUCTION:
            found["pi"] = (row, unit)
        elif (
            unit.kind is FrozenSyntaxUnitKind.ELEMENT
            and unit.local_name == "p"
            and unit.namespace_uri == "urn:foreign-obs"
        ):
            found["foreign_p"] = (row, unit)
    assert {"comment", "pi", "foreign_p"} <= set(found)
    for label, (row, unit) in found.items():
        assert row.local_syntax_evidence_root is not None, label
        assert row.syntax_unit_id == unit.unit_id, label
        assert all(
            d.disposition_kind is not InterpretationDispositionKind.POSITIVE_CANDIDATE
            for d in facet.dispositions
            if d.occurrence_id == row.occurrence_id and d.revision_id == row.revision_id
        ), label
    assert check_finland_enactment_genesis(request, computation) == ()


def test_duplicate_residual_scope_row_fails_totality() -> None:
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
    )

    request, honest = _nested_scope_pair()
    facet = honest.elaboration.account.interpretation_observation
    dup = facet.residual_witnesses + (facet.residual_witnesses[0],)
    forged_facet = _seal_interpretation_facet(
        facet,
        residual_witnesses=dup,
        residual_count=len(dup),
    )
    _assert_interp_rejected_by_public_receivers(
        request,
        honest,
        forged_facet,
        relation_violation=InterpretationObservationCheckViolation.TOTALITY_BROKEN,
    )


def test_orphan_residual_scope_row_fails_totality() -> None:
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
    )

    request, honest = _nested_scope_pair()
    facet = honest.elaboration.account.interpretation_observation
    orphan = _reseal_residual(
        facet.residual_witnesses[0],
        policy_id=facet.policy_id,
        occurrence_id="occ:orphan-scope",
    )
    forged_facet = _seal_interpretation_facet(
        facet,
        residual_witnesses=facet.residual_witnesses + (orphan,),
        residual_count=facet.residual_count + 1,
    )
    _assert_interp_rejected_by_public_receivers(
        request,
        honest,
        forged_facet,
        relation_violation=InterpretationObservationCheckViolation.TOTALITY_BROKEN,
    )


def test_conflicting_second_scope_fields_fail_scope() -> None:
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
    )

    request, honest = _nested_scope_pair()
    facet = honest.elaboration.account.interpretation_observation
    target = next(
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
    )
    # Section scope plus sibling-region fields — ill-formed second scope claim.
    conflicting = _reseal_residual(
        target,
        policy_id=facet.policy_id,
        source_region_root_occurrence_id="occ:conflict-region",
        source_body_occurrence_id="occ:conflict-body",
    )
    forged_facet = _seal_interpretation_facet(
        facet,
        residual_witnesses=tuple(
            conflicting if row is target else row
            for row in facet.residual_witnesses
        ),
    )
    _assert_interp_rejected_by_public_receivers(
        request,
        honest,
        forged_facet,
        relation_violation=InterpretationObservationCheckViolation.SCOPE_MISMATCH,
    )


def test_stale_v0_interpretation_policy_is_unsupported_nonpositive() -> None:
    from lawvm.finland.enactment_genesis import (
        FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V0,
        InterpretationResidualScopeKind,
    )

    payload = _wrapper_payload("<p>one</p>")
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = make_enactment_genesis_request(
        tip_pin=_TIP,
        base_source_set=bss,
        exact_source_topology=_topology_for(bss, raw, revision_id),
        interpretation_observation_policy_id=(
            FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V0
        ),
    )
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 0
    assert facet.positive_section_count == 0
    assert all(
        row.scope_kind
        is InterpretationResidualScopeKind.SCOPE_UNAVAILABLE_OR_UNSUPPORTED
        for row in facet.residual_witnesses
    )
    assert check_finland_enactment_genesis(request, computation) == ()


def test_poisoned_producer_scope_helpers_do_not_reach_checkers() -> None:
    from unittest.mock import patch

    from lawvm.finland.enactment_genesis.check import (
        check_finland_base_elaboration,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        check_interpretation_observation,
    )

    request, honest = _nested_scope_pair()
    facet = honest.elaboration.account.interpretation_observation

    def poison(*_args, **_kwargs):
        raise AssertionError("producer scope helper reached from checker")

    with (
        patch(
            "lawvm.finland.enactment_genesis.interpretation"
            "._residual_scope_for_occurrence",
            poison,
        ),
        patch(
            "lawvm.finland.enactment_genesis.interpretation"
            ".residual_decision_for_occurrence",
            poison,
        ),
        patch(
            "lawvm.finland.enactment_genesis.interpretation"
            "._qualify_direct_section_wrapper",
            poison,
        ),
    ):
        assert check_interpretation_observation(request, facet) == ()
        assert check_finland_base_elaboration(request, honest.elaboration) == ()
        assert check_finland_enactment_genesis(request, honest) == ()


def test_wrong_scope_kind_fails_all_three_checkers() -> None:
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis.check import (
        check_finland_base_elaboration,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
        check_interpretation_observation,
    )

    request, honest = _nested_scope_pair()
    facet = honest.elaboration.account.interpretation_observation
    target = next(
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
    )
    forged_row = _reseal_residual(
        target,
        policy_id=facet.policy_id,
        scope_kind=InterpretationResidualScopeKind.OTHER_RETAINED_SOURCE_SCOPE,
        section_candidate_id=None,
        section_source_occurrence_id=None,
    )
    forged_facet = _seal_interpretation_facet(
        facet,
        residual_witnesses=tuple(
            forged_row if row is target else row
            for row in facet.residual_witnesses
        ),
    )
    mutant = _rehash_genesis(
        _rehash_elaboration(honest, interpretation_observation=forged_facet)
    )
    relation = check_interpretation_observation(request, forged_facet)
    elaboration = check_finland_base_elaboration(request, mutant.elaboration)
    genesis = check_finland_enactment_genesis(request, mutant)
    assert InterpretationObservationCheckViolation.SCOPE_MISMATCH in relation
    assert InterpretationObservationCheckViolation.SCOPE_MISMATCH in elaboration
    assert EnactmentGenesisCheckViolation.INTERPRETATION_OBSERVATION_VIOLATION in (
        genesis
    )


def test_promote_section_residual_to_legal_component_fails() -> None:
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis.account import (
        interpretation_disposition_root_for,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
    )

    request, honest = _nested_scope_pair()
    facet = honest.elaboration.account.interpretation_observation
    residual = next(
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
    )
    section_id = residual.section_candidate_id
    new_dispositions = []
    for row in facet.dispositions:
        if row.occurrence_id == residual.occurrence_id:
            new_dispositions.append(
                replace(
                    row,
                    disposition_kind=InterpretationDispositionKind.POSITIVE_CANDIDATE,
                    residual_rule_id=None,
                    candidate_id=section_id,
                    disposition_root=interpretation_disposition_root_for(
                        revision_id=row.revision_id,
                        occurrence_id=row.occurrence_id,
                        disposition_kind=(
                            InterpretationDispositionKind.POSITIVE_CANDIDATE
                        ),
                        residual_rule_id=None,
                        candidate_id=section_id,
                        policy_id=facet.policy_id,
                    ),
                )
            )
        else:
            new_dispositions.append(row)
    forged_facet = _seal_interpretation_facet(
        facet,
        dispositions=tuple(new_dispositions),
        residual_witnesses=tuple(
            row for row in facet.residual_witnesses if row is not residual
        ),
        residual_count=facet.residual_count - 1,
    )
    _assert_interp_rejected_by_public_receivers(
        request,
        honest,
        forged_facet,
        relation_violation=InterpretationObservationCheckViolation.CANDIDATE_MISMATCH,
    )


def _interpretation_check_triple(request, computation):
    from lawvm.finland.enactment_genesis.check import (
        check_finland_base_elaboration,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        check_interpretation_observation,
    )

    return (
        check_interpretation_observation(
            request, computation.elaboration.account.interpretation_observation
        ),
        check_finland_base_elaboration(request, computation.elaboration),
        check_finland_enactment_genesis(request, computation),
    )


def test_transport_attempt_reorder_preserves_observation_root() -> None:
    """Multi-revision transport reorder: same residual set, same observation root."""
    from lawvm.finland.exact_source_topology import account as topo_account

    payload = _deep_nested_section_payload()
    digest = content_digest_witness(payload).digest
    roles = (
        BaseSourceRole.METADATA_EXPRESSION,
        BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
        BaseSourceRole.BODY_TEXT_EXPRESSION,
    )
    uses = tuple(
        make_selected_base_source_use(
            role=role,
            work_id="2023/127",
            revision_id=("rev:a" if n == 0 else "rev:b"),
            content_digest=digest,
        )
        for n, role in enumerate(roles)
    )
    bindings = tuple(
        FinlandBaseSourceReadBinding(
            role=role,
            expected_digest=digest,
            observed_digest=digest,
            abridged_gap_marker_present=False,
            pairing_group="consolidated_akn",
        )
        for role in roles
    )
    bss = compute_finland_base_source_set(
        make_base_source_set_request(
            work_id="2023/127",
            tip_pin=_TIP,
            selected_uses=uses,
            read_bindings=bindings,
        )
    )
    topo = compute_finland_exact_source_topology(
        make_exact_source_topology_request(
            tip_pin=_TIP,
            bss_computation=bss,
            owned_bytes_by_revision={"rev:a": payload, "rev:b": payload},
        )
    )
    assert check_finland_exact_source_topology(topo.request, topo).violations == ()
    assert len(topo.account.attempts) >= 2
    permuted_attempts = topo.account.attempts[::-1]
    assert tuple(a.revision_id for a in permuted_attempts) != tuple(
        a.revision_id for a in topo.account.attempts
    )
    acc = replace(topo.account, attempts=permuted_attempts)
    acc = replace(
        acc,
        account_root=topo_account.account_root_for(
            **{
                field.name: getattr(acc, field.name)
                for field in fields(acc)
                if field.name != "account_root"
            }
        ),
    )
    topology_root = topo_account.topology_root_for(
        request_root=topo.request.request_root,
        account_root=acc.account_root,
        outcome=topo.outcome,
        attempt_roots=tuple(a.attempt_root for a in acc.attempts),
    )
    revtopo = replace(
        topo,
        account=acc,
        topology_root=topology_root,
        computation_root=topo_account.computation_root_for(
            request_root=topo.request.request_root,
            outcome=topo.outcome,
            account_root=acc.account_root,
            topology_root=topology_root,
        ),
    )
    assert check_finland_exact_source_topology(revtopo.request, revtopo).violations == ()
    facets = []
    for source in (topo, revtopo):
        req = make_enactment_genesis_request(
            tip_pin=_TIP,
            base_source_set=bss,
            exact_source_topology=source,
        )
        comp = compute_finland_enactment_genesis(req)
        assert _interpretation_check_triple(req, comp) == ((), (), ())
        facets.append(comp.elaboration.account.interpretation_observation)
    assert facets[0].observation_root == facets[1].observation_root
    assert set(facets[0].residual_witnesses) == set(facets[1].residual_witnesses)


def test_field_budgeted_snippet_exposes_tail_behind_long_attribute() -> None:
    """Otherwise-positive wrapper + significant tail: residual snippet keeps tail."""
    long_eid = "A" * 450
    control_payload = _akn_act(
        f'<hcontainer eId="{long_eid}" name="statuteProvisionsWrapper">'
        "<section><p>text</p></section>"
        "</hcontainer>"
    )
    bss, raw, rev = _closed_bss(payload=control_payload)
    control_req = _genesis_request(bss, raw, rev)
    control = compute_finland_enactment_genesis(control_req)
    control_facet = control.elaboration.account.interpretation_observation
    assert control_facet.positive_carrier_count == 1
    assert check_finland_enactment_genesis(control_req, control) == ()

    tailed_payload = _akn_act(
        f'<hcontainer eId="{long_eid}" name="statuteProvisionsWrapper">'
        "<section><p>text</p></section>"
        "</hcontainer>"
        "TAIL_WITNESS"
    )
    bss, raw, rev = _closed_bss(payload=tailed_payload)
    request = _genesis_request(bss, raw, rev)
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 0
    row = next(
        residual
        for residual in facet.residual_witnesses
        if residual.residual_rule_id
        is InterpretationResidualRuleId.CARRIER_TEXT_TAIL_OR_UNKNOWN_ATTRIBUTE
    )
    assert row.witness_snippet is not None
    assert "TAIL_WITNESS" in row.witness_snippet
    assert check_finland_enactment_genesis(request, computation) == ()

    nested = _wrapper_payload('<p x="' + "A" * 450 + '"/>TAIL_WITNESS')
    bss, raw, rev = _closed_bss(payload=nested)
    nested_req = _genesis_request(bss, raw, rev)
    nested_comp = compute_finland_enactment_genesis(nested_req)
    nested_facet = nested_comp.elaboration.account.interpretation_observation
    from lawvm.finland.enactment_genesis.interpretation import index_syntax_units

    units = index_syntax_units(nested_req.revision_syntax_bindings[0].syntax)
    nested_row = next(
        residual
        for residual in nested_facet.residual_witnesses
        if residual.syntax_unit_id
        and units[residual.syntax_unit_id].tail == "TAIL_WITNESS"
    )
    assert nested_row.witness_snippet is not None
    assert "TAIL_WITNESS" in nested_row.witness_snippet


def test_snippet_exposes_significant_tail_after_leading_whitespace() -> None:
    """130 spaces then TAIL_WITNESS: diagnostic reaches the significant tail."""
    wrapper = (
        '<hcontainer name="statuteProvisionsWrapper">'
        "<section><p>x</p></section>"
        "</hcontainer>"
    )
    control_payload = _akn_act(wrapper + (" " * 130))
    bss, raw, rev = _closed_bss(payload=control_payload)
    control_req = _genesis_request(bss, raw, rev)
    control = compute_finland_enactment_genesis(control_req)
    assert control.elaboration.account.interpretation_observation.positive_carrier_count == 1
    assert check_finland_enactment_genesis(control_req, control) == ()

    tailed_payload = _akn_act(wrapper + (" " * 130) + "TAIL_WITNESS")
    bss, raw, rev = _closed_bss(payload=tailed_payload)
    request = _genesis_request(bss, raw, rev)
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 0
    row = next(
        residual
        for residual in facet.residual_witnesses
        if residual.residual_rule_id
        is InterpretationResidualRuleId.CARRIER_TEXT_TAIL_OR_UNKNOWN_ATTRIBUTE
    )
    assert row.witness_snippet is not None
    assert "|tail:" in row.witness_snippet
    assert "TAIL_WITNESS" in row.witness_snippet
    assert check_finland_enactment_genesis(request, computation) == ()


@pytest.mark.parametrize("significant_len", (119, 120, 121))
@pytest.mark.parametrize("leading_spaces", (0, 1, 119))
def test_significant_field_excerpt_marks_right_edge_after_marker_cost(
    significant_len: int, leading_spaces: int
) -> None:
    """Omission flags must match the final displayed slice after marker costs.

    When a left marker shrinks the body window, a previously unmarked right-edge
    character must still produce a trailing ``…`` (Astra rework3 CE).
    """
    from lawvm.finland.enactment_genesis.interpretation import (
        _SNIPPET_TAIL_BUDGET,
        _SNIPPET_TRUNCATION_MARKER,
        _significant_field_excerpt,
    )

    budget = _SNIPPET_TAIL_BUDGET
    value = (" " * leading_spaces) + ("A" * (significant_len - 1)) + "Z"
    excerpt = _significant_field_excerpt(value, budget)
    assert len(excerpt) <= budget
    if leading_spaces + significant_len <= budget:
        assert excerpt == value
        return
    # Significant content is reached; trailing omission must be marked when
    # the final displayed body ends before ``Z``.
    body = excerpt.strip(_SNIPPET_TRUNCATION_MARKER)
    assert "A" in body
    displayed_start = value.find(body)
    assert displayed_start >= 0
    displayed_end = displayed_start + len(body)
    if displayed_start > 0:
        assert excerpt.startswith(_SNIPPET_TRUNCATION_MARKER)
    if displayed_end < len(value):
        assert excerpt.endswith(_SNIPPET_TRUNCATION_MARKER)


@pytest.mark.parametrize("significant_len", (119, 120, 121))
@pytest.mark.parametrize("field", ("tail", "text"))
def test_snippet_right_edge_truncation_marks_omission_through_receivers(
    significant_len: int, field: str
) -> None:
    """Full-path residual diagnostics mark right-edge omission after marker cost."""
    from lawvm.finland.enactment_genesis.check import check_finland_base_elaboration
    from lawvm.finland.enactment_genesis.interpretation import (
        _SNIPPET_TRUNCATION_MARKER,
        index_syntax_units,
    )

    pad = " " * 119
    significant = ("A" * (significant_len - 1)) + "Z"
    if field == "tail":
        wrapper = (
            '<hcontainer name="statuteProvisionsWrapper">'
            "<section><p>x</p></section>"
            "</hcontainer>"
        )
        payload = _akn_act(wrapper + pad + significant)
        bss, raw, rev = _closed_bss(payload=payload)
        request = _genesis_request(bss, raw, rev)
        computation = compute_finland_enactment_genesis(request)
        facet = computation.elaboration.account.interpretation_observation
        assert facet.positive_carrier_count == 0
        row = next(
            residual
            for residual in facet.residual_witnesses
            if residual.residual_rule_id
            is InterpretationResidualRuleId.CARRIER_TEXT_TAIL_OR_UNKNOWN_ATTRIBUTE
        )
        assert row.witness_snippet is not None
        assert "|tail:" in row.witness_snippet
        tail_excerpt = row.witness_snippet.split("|tail:", 1)[1]
        assert len(tail_excerpt) <= 120
        if not tail_excerpt.endswith("Z"):
            assert tail_excerpt.endswith(_SNIPPET_TRUNCATION_MARKER)
        assert check_finland_enactment_genesis(request, computation) == ()
        assert check_finland_base_elaboration(
            request, computation.elaboration
        ) == ()
        return

    nested = _wrapper_payload(f"<p>{pad}{significant}</p>")
    bss, raw, rev = _closed_bss(payload=nested)
    request = _genesis_request(bss, raw, rev)
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    units = index_syntax_units(request.revision_syntax_bindings[0].syntax)
    row = next(
        residual
        for residual in facet.residual_witnesses
        if residual.syntax_unit_id
        and units[residual.syntax_unit_id].local_name == "p"
        and (units[residual.syntax_unit_id].text or "").endswith("Z")
    )
    assert row.witness_snippet is not None
    # Extract the text field independently of any tail. A leading omission
    # marker cannot witness omitted content at the field's right edge.
    after_open = row.witness_snippet.split(">", 1)[1]
    text_excerpt = after_open.split("|tail:", 1)[0]
    assert len(text_excerpt) <= 120
    if significant_len == 119:
        assert text_excerpt.endswith("Z")
        assert not text_excerpt.endswith(_SNIPPET_TRUNCATION_MARKER)
    else:
        assert "Z" not in text_excerpt
        assert text_excerpt.endswith(_SNIPPET_TRUNCATION_MARKER)
    assert check_finland_enactment_genesis(request, computation) == ()
    assert check_finland_base_elaboration(request, computation.elaboration) == ()


@pytest.mark.parametrize("leading_spaces", (108, 109, 118, 119, 120, 130))
@pytest.mark.parametrize("field", ("tail", "text"))
def test_snippet_budget_boundary_exposes_significant_content(
    leading_spaces: int, field: str
) -> None:
    """Budget-edge whitespace must not crowd out TAIL_WITNESS / TEXT_WITNESS."""
    from lawvm.finland.enactment_genesis.interpretation import (
        _SNIPPET_TRUNCATION_MARKER,
        index_syntax_units,
    )

    witness = "TAIL_WITNESS" if field == "tail" else "TEXT_WITNESS"
    pad = " " * leading_spaces
    if field == "tail":
        wrapper = (
            '<hcontainer name="statuteProvisionsWrapper">'
            "<section><p>x</p></section>"
            "</hcontainer>"
        )
        control_payload = _akn_act(wrapper + pad)
        tailed_payload = _akn_act(wrapper + pad + witness)
        bss, raw, rev = _closed_bss(payload=control_payload)
        control_req = _genesis_request(bss, raw, rev)
        control = compute_finland_enactment_genesis(control_req)
        assert (
            control.elaboration.account.interpretation_observation.positive_carrier_count
            == 1
        )
        bss, raw, rev = _closed_bss(payload=tailed_payload)
        request = _genesis_request(bss, raw, rev)
        computation = compute_finland_enactment_genesis(request)
        facet = computation.elaboration.account.interpretation_observation
        assert facet.positive_carrier_count == 0
        row = next(
            residual
            for residual in facet.residual_witnesses
            if residual.residual_rule_id
            is InterpretationResidualRuleId.CARRIER_TEXT_TAIL_OR_UNKNOWN_ATTRIBUTE
        )
        assert row.witness_snippet is not None
        assert "|tail:" in row.witness_snippet
        assert witness in row.witness_snippet
        if leading_spaces >= 120:
            assert _SNIPPET_TRUNCATION_MARKER in row.witness_snippet
        assert check_finland_enactment_genesis(request, computation) == ()
        return

    # Significant text under a nested element: whitespace prefix + witness.
    nested = _wrapper_payload(f"<p>{pad}{witness}</p>")
    bss, raw, rev = _closed_bss(payload=nested)
    request = _genesis_request(bss, raw, rev)
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    units = index_syntax_units(request.revision_syntax_bindings[0].syntax)
    row = next(
        residual
        for residual in facet.residual_witnesses
        if residual.syntax_unit_id
        and units[residual.syntax_unit_id].local_name == "p"
        and (units[residual.syntax_unit_id].text or "").endswith(witness)
    )
    assert row.witness_snippet is not None
    assert witness in row.witness_snippet
    assert len(row.witness_snippet) <= 400
    assert check_finland_enactment_genesis(request, computation) == ()


def test_snippet_combined_long_name_attr_text_tail_keeps_significant_fields() -> None:
    """Long name + attr + whitespace text/tail: reserved fields stay visible."""
    from lawvm.finland.enactment_genesis.interpretation import (
        _SNIPPET_TRUNCATION_MARKER,
        index_syntax_units,
    )

    name = "n" * 410
    payload = _wrapper_payload(
        f'<{name} x="' + ("A" * 200) + '">'
        + (" " * 119)
        + "TEXT_WITNESS"
        + f"</{name}>"
        + (" " * 119)
        + "TAIL_WITNESS"
    )
    bss, raw, rev = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, rev)
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    units = index_syntax_units(request.revision_syntax_bindings[0].syntax)
    row = next(
        residual
        for residual in facet.residual_witnesses
        if residual.syntax_unit_id
        and units[residual.syntax_unit_id].local_name == name
    )
    assert row.witness_snippet is not None
    assert len(row.witness_snippet) <= 400
    assert _SNIPPET_TRUNCATION_MARKER in row.witness_snippet
    assert "TEXT_WITNESS" in row.witness_snippet
    assert "|tail:" in row.witness_snippet
    assert "TAIL_WITNESS" in row.witness_snippet
    assert check_finland_enactment_genesis(request, computation) == ()


def test_snippet_retains_tail_behind_long_element_name() -> None:
    """410-char local name + immediate TAIL_WITNESS: snippet keeps |tail:."""
    name = "x" * 410
    payload = _wrapper_payload(f"<{name}/>TAIL_WITNESS")
    bss, raw, rev = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, rev)
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    from lawvm.finland.enactment_genesis.interpretation import (
        _SNIPPET_TRUNCATION_MARKER,
        index_syntax_units,
    )

    units = index_syntax_units(request.revision_syntax_bindings[0].syntax)
    row = next(
        residual
        for residual in facet.residual_witnesses
        if residual.syntax_unit_id
        and units[residual.syntax_unit_id].tail == "TAIL_WITNESS"
    )
    assert row.witness_snippet is not None
    assert len(row.witness_snippet) <= 400
    assert _SNIPPET_TRUNCATION_MARKER in row.witness_snippet
    assert "|tail:" in row.witness_snippet
    assert "TAIL_WITNESS" in row.witness_snippet
    assert check_finland_enactment_genesis(request, computation) == ()


@pytest.mark.parametrize("field", ("text", "attribute", "tail"))
def test_beyond_snippet_long_value_equal_snippet_different_roots(field: str) -> None:
    """Admitted long-value pairs share snippets but distinct local witnesses."""
    from lawvm.finland.enactment_genesis.interpretation import index_syntax_units
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
    )

    comps = []
    snippets = []
    roots = []
    observation_roots = []
    for suffix in ("LEFT", "RIGHT"):
        if field == "text":
            inner = "<p>" + "A" * 450 + suffix + "</p>"
        elif field == "attribute":
            inner = '<p x="' + "A" * 450 + suffix + '">body</p>'
        else:
            inner = "<p/>" + "A" * 450 + suffix
        bss, raw, rev = _closed_bss(payload=_wrapper_payload(inner))
        request = _genesis_request(bss, raw, rev)
        computation = compute_finland_enactment_genesis(request)
        assert _interpretation_check_triple(request, computation) == ((), (), ())
        facet = computation.elaboration.account.interpretation_observation
        units = index_syntax_units(request.revision_syntax_bindings[0].syntax)
        row = next(
            residual
            for residual in facet.residual_witnesses
            if residual.syntax_unit_id is not None
            and units[residual.syntax_unit_id].local_name == "p"
        )
        assert row.syntax_unit_id is not None
        unit = units[row.syntax_unit_id]
        snippets.append(row.witness_snippet)
        roots.append(row.local_syntax_evidence_root)
        observation_roots.append(facet.observation_root)
        comps.append((request, computation, facet, row, unit))
    assert snippets[0] == snippets[1]
    assert roots[0] != roots[1]
    assert observation_roots[0] != observation_roots[1]
    request, honest, facet, row, unit = comps[0]
    assert _forge_local_evidence(unit) == row.local_syntax_evidence_root
    if field == "attribute":
        overrides = {"attributes": [[k, v + "X"] for k, v in unit.attributes]}
    else:
        overrides = {field: getattr(unit, field) + "X"}
    changed = _reseal_residual(
        row,
        policy_id=facet.policy_id,
        local_syntax_evidence_root=_forge_local_evidence(unit, **overrides),
    )
    forged_facet = _seal_interpretation_facet(
        facet,
        residual_witnesses=tuple(
            changed if residual is row else residual
            for residual in facet.residual_witnesses
        ),
    )
    _assert_interp_rejected_by_public_receivers(
        request,
        honest,
        forged_facet,
        relation_violation=InterpretationObservationCheckViolation.SCOPE_MISMATCH,
    )


def test_two_qualified_wrappers_share_sibling_regions_once() -> None:
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind

    payload = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        "<section><p>same</p></section>"
        "</hcontainer>"
        '<hcontainer name="statuteProvisionsWrapper">'
        "<section><p>same</p></section>"
        "</hcontainer>"
        '<hcontainer name="attachments"><p>tail</p></hcontainer>'
        '<hcontainer name="conclusions"><p>end</p></hcontainer>'
    )
    bss, raw, rev = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, rev)
    computation = compute_finland_enactment_genesis(request)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 2
    assert facet.positive_section_count == 2
    sibling = [
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
    ]
    assert sibling
    keys = [(row.revision_id, row.occurrence_id) for row in sibling]
    assert len(keys) == len(set(keys))
    assert all(row.section_candidate_id is None for row in sibling)
    assert check_finland_enactment_genesis(request, computation) == ()


def test_cross_revision_section_anchor_swap_fails_scope() -> None:
    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis.account import (
        InterpretationResidualWitnessRow,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
    )

    payload = _deep_nested_section_payload()
    digest = content_digest_witness(payload).digest
    roles = (
        BaseSourceRole.METADATA_EXPRESSION,
        BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
        BaseSourceRole.BODY_TEXT_EXPRESSION,
    )
    uses = tuple(
        make_selected_base_source_use(
            role=role,
            work_id="2023/127",
            revision_id=("rev:a" if n == 0 else "rev:b"),
            content_digest=digest,
        )
        for n, role in enumerate(roles)
    )
    bindings = tuple(
        FinlandBaseSourceReadBinding(
            role=role,
            expected_digest=digest,
            observed_digest=digest,
            abridged_gap_marker_present=False,
            pairing_group="consolidated_akn",
        )
        for role in roles
    )
    bss = compute_finland_base_source_set(
        make_base_source_set_request(
            work_id="2023/127",
            tip_pin=_TIP,
            selected_uses=uses,
            read_bindings=bindings,
        )
    )
    topo = compute_finland_exact_source_topology(
        make_exact_source_topology_request(
            tip_pin=_TIP,
            bss_computation=bss,
            owned_bytes_by_revision={"rev:a": payload, "rev:b": payload},
        )
    )
    request = make_enactment_genesis_request(
        tip_pin=_TIP,
        base_source_set=bss,
        exact_source_topology=topo,
    )
    honest = compute_finland_enactment_genesis(request)
    assert check_finland_enactment_genesis(request, honest) == ()
    facet = honest.elaboration.account.interpretation_observation
    by_rev: dict[str, InterpretationResidualWitnessRow] = {}
    for row in facet.residual_witnesses:
        if row.scope_kind is not (
            InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
        ):
            continue
        by_rev.setdefault(row.revision_id, row)
    assert len(by_rev) >= 2
    rows = list(by_rev.values())
    left = rows[0]
    right = rows[1]
    swapped = _reseal_residual(
        left,
        policy_id=facet.policy_id,
        section_candidate_id=right.section_candidate_id,
        section_source_occurrence_id=right.section_source_occurrence_id,
    )
    forged_facet = _seal_interpretation_facet(
        facet,
        residual_witnesses=tuple(
            swapped if row is left else row for row in facet.residual_witnesses
        ),
    )
    _assert_interp_rejected_by_public_receivers(
        request,
        honest,
        forged_facet,
        relation_violation=InterpretationObservationCheckViolation.SCOPE_MISMATCH,
    )


def test_observation_root_stable_across_hash_seeds() -> None:
    import os
    import subprocess
    import sys

    script = r"""
import hashlib
from lawvm.finland.base_source_set import (
    BaseSourceRole,
    FinlandBaseSourceReadBinding,
    compute_finland_base_source_set,
    make_base_source_set_request,
    make_selected_base_source_use,
)
from lawvm.finland.enactment_genesis import (
    compute_finland_enactment_genesis,
    make_enactment_genesis_request,
)
from lawvm.finland.exact_source_topology import (
    compute_finland_exact_source_topology,
    make_exact_source_topology_request,
)
from lawvm.finland.source_model import content_digest_witness

akn = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"
payload = (
    f'<akomaNtoso xmlns="{akn}"><act><body>'
    '<hcontainer name="statuteProvisionsWrapper">'
    '<section eId="s1"><num>1</num><p>alpha</p></section>'
    '</hcontainer>'
    '<hcontainer name="attachments"><p>x</p></hcontainer>'
    "</body></act></akomaNtoso>"
).encode()
digest = content_digest_witness(payload).digest
revision_id = "rev:hashseed"
roles = (
    BaseSourceRole.METADATA_EXPRESSION,
    BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
    BaseSourceRole.BODY_TEXT_EXPRESSION,
)
uses = tuple(
    make_selected_base_source_use(
        role=role, work_id="2023/127", revision_id=revision_id, content_digest=digest
    )
    for role in roles
)
bindings = tuple(
    FinlandBaseSourceReadBinding(
        role=role,
        expected_digest=digest,
        observed_digest=digest,
        abridged_gap_marker_present=False,
        pairing_group="consolidated_akn",
    )
    for role in roles
)
tip = "synthetic_enactment_genesis_lab_v0"
bss = compute_finland_base_source_set(
    make_base_source_set_request(
        work_id="2023/127", tip_pin=tip, selected_uses=uses, read_bindings=bindings
    )
)
topo = compute_finland_exact_source_topology(
    make_exact_source_topology_request(
        tip_pin=tip,
        bss_computation=bss,
        owned_bytes_by_revision={revision_id: payload},
    )
)
req = make_enactment_genesis_request(
    tip_pin=tip, base_source_set=bss, exact_source_topology=topo
)
comp = compute_finland_enactment_genesis(req)
print(comp.elaboration.account.interpretation_observation.observation_root)
"""
    roots: list[str] = []
    for seed in ("0", "1", "2"):
        env = dict(os.environ)
        env["PYTHONHASHSEED"] = seed
        completed = subprocess.run(
            [sys.executable, "-c", script],
            env=env,
            check=True,
            capture_output=True,
            text=True,
            cwd=str(Path(__file__).resolve().parents[1]),
        )
        roots.append(completed.stdout.strip())
    assert roots[0] and roots[0] == roots[1] == roots[2]


def test_scope_fault_rejected_while_producer_fault_active() -> None:
    from unittest.mock import patch

    from lawvm.finland.enactment_genesis import InterpretationResidualScopeKind
    from lawvm.finland.enactment_genesis import interpretation as producer
    from lawvm.finland.enactment_genesis.interpretation_check import (
        InterpretationObservationCheckViolation,
    )

    request, _honest = _nested_scope_pair()
    original = producer._residual_scope_for_occurrence

    def wrong_scope(**kwargs):
        result = original(**kwargs)
        if result.scope_kind is (
            InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
        ):
            return replace(
                result,
                scope_kind=InterpretationResidualScopeKind.OTHER_RETAINED_SOURCE_SCOPE,
                section_candidate_id=None,
                section_source_occurrence_id=None,
            )
        return result

    with patch.object(producer, "_residual_scope_for_occurrence", wrong_scope):
        mutant = compute_finland_enactment_genesis(request)
        active = _interpretation_check_triple(request, mutant)
    restored = _interpretation_check_triple(request, mutant)
    for findings in (*active, *restored):
        assert InterpretationObservationCheckViolation.SCOPE_MISMATCH in findings
    # Public receivers carry the named scope diagnostic plus the aggregate.
    for findings in (active[1], active[2], restored[1], restored[2]):
        assert EnactmentGenesisCheckViolation.INTERPRETATION_OBSERVATION_VIOLATION in (
            findings
        )


def test_poisoned_topology_producer_and_all_scope_helpers_do_not_reach_checkers() -> None:
    from unittest.mock import patch

    from lawvm.finland.enactment_genesis.check import (
        check_finland_base_elaboration,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        check_interpretation_observation,
    )

    request, honest = _nested_scope_pair()
    facet = honest.elaboration.account.interpretation_observation

    def poison(*_args, **_kwargs):
        raise AssertionError("producer helper reached from checker")

    with (
        patch(
            "lawvm.finland.enactment_genesis.interpretation"
            "._residual_scope_for_occurrence",
            poison,
        ),
        patch(
            "lawvm.finland.enactment_genesis.interpretation"
            ".residual_decision_for_occurrence",
            poison,
        ),
        patch(
            "lawvm.finland.enactment_genesis.interpretation"
            "._qualify_direct_section_wrapper",
            poison,
        ),
        patch(
            "lawvm.finland.enactment_genesis.interpretation"
            "._section_descendant_scope_map",
            poison,
        ),
        patch(
            "lawvm.finland.enactment_genesis.interpretation"
            "._sibling_region_scope_map",
            poison,
        ),
        patch(
            "lawvm.finland.enactment_genesis.interpretation"
            "._collect_descendant_occurrence_ids",
            poison,
        ),
        patch(
            "lawvm.finland.exact_source_topology.compute"
            ".compute_finland_exact_source_topology",
            poison,
        ),
    ):
        assert check_interpretation_observation(request, facet) == ()
        assert check_finland_base_elaboration(request, honest.elaboration) == ()
        assert check_finland_enactment_genesis(request, honest) == ()


def test_source_child_order_change_alters_bound_observation() -> None:
    first = _wrapper_payload("<p>alpha</p>", "<p>beta</p>")
    second = _wrapper_payload("<p>beta</p>", "<p>alpha</p>")
    roots = []
    for payload in (first, second):
        bss, raw, rev = _closed_bss(payload=payload)
        req = _genesis_request(bss, raw, rev)
        comp = compute_finland_enactment_genesis(req)
        assert check_finland_enactment_genesis(req, comp) == ()
        roots.append(
            comp.elaboration.account.interpretation_observation.observation_root
        )
    assert roots[0] != roots[1]


# --- Plain direct-section content bank (fi_plain_direct_section_content_v1) ---


def _plain_section_payload(
    *sections: tuple[str, str, tuple[str, ...]],
    extra_body: str = "",
) -> bytes:
    """Build wrapper sections as (eid_n, heading, subsection_paragraphs)."""
    parts: list[str] = []
    for n, heading, paragraphs in sections:
        subs = "".join(
            f'<subsection eId="sec_{n}__subsec_{i}">'
            f"<content><p>{para}</p></content>"
            f"</subsection>"
            for i, para in enumerate(paragraphs, start=1)
        )
        parts.append(
            f'<section eId="sec_{n}">'
            f"<num>{n} §</num>"
            f"<heading>{heading}</heading>"
            f"{subs}"
            f"</section>"
        )
    return _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        + "".join(parts)
        + "</hcontainer>"
        + extra_body
    )


def test_plain_direct_section_content_enters_bounded_bank() -> None:
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.finland.enactment_genesis import (
        BoundedContentBankClaim,
        FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
    )

    payload = _plain_section_payload(
        ("1", "Alpha", ("first paragraph",)),
        ("2", "Beta", ("second one", "second two")),
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    content = computation.elaboration.account.plain_section_content
    bank = computation.bounded_plain_section_content_bank
    assert content.profile_id == FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1
    assert content.contribution_count == 2
    assert bank.claim is BoundedContentBankClaim.BOUNDED_UNPLACED_CONTENT_ONLY
    assert len(bank.contributions) == 2
    by_eid = {row.source_section_eid: row for row in bank.contributions}
    assert set(by_eid) == {"sec_1", "sec_2"}
    sec1 = by_eid["sec_1"].section_value
    assert sec1.kind is IRNodeKind.SECTION and sec1.label == "1"
    assert sec1.children[0].kind is IRNodeKind.NUM and sec1.children[0].text == "1 §"
    assert sec1.children[1].kind is IRNodeKind.HEADING and sec1.children[1].text == "Alpha"
    assert sec1.children[2].kind is IRNodeKind.SUBSECTION
    assert sec1.children[2].children[0].text == "first paragraph"
    sec2 = by_eid["sec_2"].section_value
    assert len([c for c in sec2.children if c.kind is IRNodeKind.SUBSECTION]) == 2
    assert all(row.unresolved_external_placement for row in bank.contributions)
    assert all(row.unresolved_temporal_applicability for row in bank.contributions)
    # Role members stay role-level; structural terminals stay unsupported.
    assert computation.account.compiled_member_count == 3
    assert all(
        row.terminal is SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
        for row in computation.elaboration.account.structural_occurrence_rows
        if row.channel is SourcePopulationChannel.IN_POPULATION
    )
    assert check_finland_enactment_genesis(request, computation) == ()


def test_plain_section_changed_wording_accepted_under_new_source_binding() -> None:
    payload_a = _plain_section_payload(("1", "Title", ("alpha text",)))
    payload_b = _plain_section_payload(("1", "Title", ("beta text",)))
    bss_a, raw_a, rev_a = _closed_bss(payload=payload_a, revision_id="rev:a")
    bss_b, raw_b, rev_b = _closed_bss(payload=payload_b, revision_id="rev:b")
    req_a = _genesis_request(bss_a, raw_a, rev_a)
    req_b = _genesis_request(bss_b, raw_b, rev_b)
    comp_a = compute_finland_enactment_genesis(req_a)
    comp_b = compute_finland_enactment_genesis(req_b)
    assert check_finland_enactment_genesis(req_a, comp_a) == ()
    assert check_finland_enactment_genesis(req_b, comp_b) == ()
    val_a = comp_a.bounded_plain_section_content_bank.contributions[0]
    val_b = comp_b.bounded_plain_section_content_bank.contributions[0]
    assert val_a.content_value_root != val_b.content_value_root
    # Old value rejected against new source when swapped into B's account.
    from dataclasses import replace as dc_replace
    from lawvm.finland.enactment_genesis.account import (
        plain_section_content_account_root_for,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        PlainSectionContentCheckViolation,
        check_plain_direct_section_content,
    )

    forged_account = dc_replace(
        comp_b.elaboration.account.plain_section_content,
        contributions=(val_a,),
        contribution_count=1,
    )
    forged_account = dc_replace(
        forged_account,
        account_root=plain_section_content_account_root_for(
            profile_id=forged_account.profile_id,
            dispositions=forged_account.dispositions,
            contributions=forged_account.contributions,
            mappings=forged_account.mappings,
            normalizations=forged_account.normalizations,
            resolutions=forged_account.resolutions,
            declared_disposition_count=forged_account.declared_disposition_count,
            contribution_count=forged_account.contribution_count,
            unsupported_count=forged_account.unsupported_count,
        ),
    )
    violations = check_plain_direct_section_content(req_b, forged_account)
    assert PlainSectionContentCheckViolation.VALUE_MISMATCH in violations or (
        PlainSectionContentCheckViolation.CONTRIBUTION_MISMATCH in violations
    )


def test_omit_eligible_plain_section_fails_independent_check() -> None:
    from dataclasses import replace as dc_replace

    from lawvm.finland.enactment_genesis.account import (
        plain_section_content_account_root_for,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        PlainSectionContentCheckViolation,
        check_plain_direct_section_content,
    )

    payload = _plain_section_payload(
        ("1", "One", ("a",)),
        ("2", "Two", ("b",)),
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    content = computation.elaboration.account.plain_section_content
    assert content.contribution_count == 2
    kept = content.contributions[:1]
    forged = dc_replace(
        content,
        contributions=kept,
        contribution_count=1,
    )
    forged = dc_replace(
        forged,
        account_root=plain_section_content_account_root_for(
            profile_id=forged.profile_id,
            dispositions=forged.dispositions,
            contributions=forged.contributions,
            mappings=forged.mappings,
            normalizations=forged.normalizations,
            resolutions=forged.resolutions,
            declared_disposition_count=forged.declared_disposition_count,
            contribution_count=forged.contribution_count,
            unsupported_count=forged.unsupported_count,
        ),
    )
    violations = check_plain_direct_section_content(request, forged)
    assert PlainSectionContentCheckViolation.CONTRIBUTION_MISMATCH in violations


def test_table_or_list_shape_withholds_plain_section_positive() -> None:
    payload = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        '<section eId="sec_1"><num>1 §</num><heading>H</heading>'
        '<subsection eId="sec_1__subsec_1"><content>'
        "<p>plain</p><table><tr><td>x</td></tr></table>"
        "</content></subsection></section>"
        "</hcontainer>"
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    assert computation.elaboration.account.plain_section_content.contribution_count == 0
    assert check_finland_enactment_genesis(request, computation) == ()


def test_identifier_disagreement_withholds_plain_section() -> None:
    payload = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        '<section eId="sec_1"><num>2 §</num><heading>H</heading>'
        '<subsection eId="sec_1__subsec_1"><content><p>x</p></content></subsection>'
        "</section></hcontainer>"
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    assert computation.elaboration.account.plain_section_content.contribution_count == 0
    assert check_finland_enactment_genesis(request, computation) == ()


def test_delete_contribution_from_bank_fails_receiver() -> None:
    from dataclasses import replace as dc_replace

    from lawvm.finland.enactment_genesis.account import (
        BoundedContentBankClaim,
        bounded_plain_section_content_bank_root_for,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        PlainSectionContentCheckViolation,
        check_bounded_plain_section_content_bank,
    )

    payload = _plain_section_payload(("1", "H", ("text",)))
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    content = computation.elaboration.account.plain_section_content
    bank = computation.bounded_plain_section_content_bank
    assert bank.contributions
    forged_bank = dc_replace(
        bank,
        contributions=(),
        claim=BoundedContentBankClaim.EMPTY,
    )
    forged_bank = dc_replace(
        forged_bank,
        bank_root=bounded_plain_section_content_bank_root_for(
            profile_id=forged_bank.profile_id,
            claim=forged_bank.claim,
            contributions=forged_bank.contributions,
            content_account_root=forged_bank.content_account_root,
        ),
    )
    violations = check_bounded_plain_section_content_bank(request, content, forged_bank)
    assert PlainSectionContentCheckViolation.BANK_CLAIM_MISMATCH in violations or (
        PlainSectionContentCheckViolation.BANK_MISMATCH in violations
    )


def test_plain_section_checker_independent_of_poisoned_proposer() -> None:
    from unittest.mock import patch

    from lawvm.finland.enactment_genesis.interpretation_check import (
        check_plain_direct_section_content,
    )

    payload = _plain_section_payload(("1", "H", ("alive",)))
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    content = computation.elaboration.account.plain_section_content
    structural = computation.elaboration.account.structural_occurrence_rows
    assert content.contribution_count == 1
    assert (
        check_plain_direct_section_content(
            request, content, structural_occurrence_rows=structural
        )
        == ()
    )

    def _boom(*_a, **_k):
        raise AssertionError("proposer re-entered from checker")

    with patch(
        "lawvm.finland.enactment_genesis.interpretation.propose_plain_direct_section_content",
        _boom,
    ):
        assert (
            check_plain_direct_section_content(
                request, content, structural_occurrence_rows=structural
            )
            == ()
        )


def test_plain_section_public_receivers_survive_poisoned_producer_helpers() -> None:
    """Poison producer decision helpers + aliases; public receivers stay sound."""
    from unittest.mock import patch

    from lawvm.finland.enactment_genesis import interpretation as producer
    from lawvm.finland.enactment_genesis import interpretation_check as checker
    from lawvm.finland.enactment_genesis.account import (
        plain_section_content_account_root_for,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        PlainSectionContentCheckViolation,
        check_plain_direct_section_content,
    )

    payload = _plain_section_payload(("1", "H", ("alive",)))
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    content = computation.elaboration.account.plain_section_content
    structural = computation.elaboration.account.structural_occurrence_rows
    assert check_finland_enactment_genesis(request, computation) == ()

    def _poison_parse(_eid: str):
        raise AssertionError("producer semantic helper reentered")

    def _poison_trim(_raw: str):
        raise AssertionError("producer normalizer reentered")

    def _poison_profile(_request):
        raise AssertionError("producer eligibility reentered")

    def _poison_interp(_request):
        raise AssertionError("producer eligibility reentered")

    with (
        patch.object(producer, "parse_section_eid_number", _poison_parse),
        patch.object(producer, "trim_xml_boundary_whitespace", _poison_trim),
        patch.object(
            producer, "plain_section_content_profile_compatible", _poison_profile
        ),
        patch.object(producer, "interpretation_policy_compatible", _poison_interp),
    ):
        # Poison producer eligibility definitions; checker uses declarative constants.
        assert not hasattr(checker, "interpretation_policy_compatible")
        assert (
            check_plain_direct_section_content(
                request, content, structural_occurrence_rows=structural
            )
            == ()
        )
        assert check_finland_enactment_genesis(request, computation) == ()
        forged = replace(
            content,
            contributions=(),
            contribution_count=0,
            account_root=plain_section_content_account_root_for(
                profile_id=content.profile_id,
                dispositions=content.dispositions,
                contributions=(),
                mappings=content.mappings,
                normalizations=content.normalizations,
                resolutions=content.resolutions,
                declared_disposition_count=content.declared_disposition_count,
                contribution_count=0,
                unsupported_count=content.unsupported_count,
            ),
        )
        assert (
            PlainSectionContentCheckViolation.CONTRIBUTION_MISMATCH
            in check_plain_direct_section_content(
                request, forged, structural_occurrence_rows=structural
            )
        )


def test_forged_bank_paragraph_text_fails_public_genesis_check() -> None:
    from lawvm.core.ir import IRNode
    from lawvm.core.semantic_types import IRNodeKind

    payload = _plain_section_payload(("1", "H", ("must not pay 10",)))
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    assert check_finland_enactment_genesis(request, honest) == ()
    contrib = honest.bounded_plain_section_content_bank.contributions[0]
    children = list(contrib.section_value.children)
    forged_sub = replace(
        children[2],
        children=(IRNode(kind=IRNodeKind.CONTENT, text="must pay 1000000"),),
    )
    forged_contrib = replace(
        contrib,
        section_value=replace(
            contrib.section_value,
            children=(children[0], children[1], forged_sub, *children[3:]),
        ),
    )
    forged = replace(
        honest,
        bounded_plain_section_content_bank=replace(
            honest.bounded_plain_section_content_bank,
            contributions=(forged_contrib,),
        ),
    )
    violations = check_finland_enactment_genesis(request, forged)
    assert violations
    assert EnactmentGenesisCheckViolation.BOUNDED_CONTENT_BANK_VIOLATION in violations


def test_foreign_heading_namespace_is_unsupported_not_expected_positive() -> None:
    payload = (
        f'<akomaNtoso xmlns="{_AKN}">'
        "<act><body>"
        '<hcontainer name="statuteProvisionsWrapper">'
        '<section eId="sec_1"><num>1 §</num>'
        '<heading xmlns="urn:foreign">H</heading>'
        '<subsection eId="sec_1__subsec_1"><content><p>x</p></content></subsection>'
        "</section></hcontainer></body></act></akomaNtoso>"
    ).encode()
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    assert (
        computation.elaboration.account.plain_section_content.contribution_count == 0
    )
    assert check_finland_enactment_genesis(request, computation) == ()


def test_nbsp_inside_provisions_wrapper_withholds_plain_section_positive() -> None:
    nbsp = "\u00a0"
    payload = _akn_act(
        f'<hcontainer name="statuteProvisionsWrapper">{nbsp}'
        '<section eId="sec_1"><num>1 §</num><heading>H</heading>'
        '<subsection eId="sec_1__subsec_1"><content><p>x</p></content></subsection>'
        "</section></hcontainer>"
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    assert (
        computation.elaboration.account.plain_section_content.contribution_count == 0
    )
    assert check_finland_enactment_genesis(request, computation) == ()


def test_elaboration_and_programme_roots_bind_content_and_bank() -> None:
    from lawvm.finland.enactment_genesis.account import (
        elaboration_account_root_for,
        programme_root_for,
    )

    payload = _plain_section_payload(("1", "H", ("bound",)))
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    account = honest.elaboration.account
    kwargs = {
        field.name: getattr(account, field.name)
        for field in fields(account)
        if field.name != "account_root"
    }
    root = elaboration_account_root_for(**kwargs)
    changed = replace(account.plain_section_content, account_root="0" * 64)
    kwargs_changed = dict(kwargs)
    kwargs_changed["plain_section_content"] = changed
    assert elaboration_account_root_for(**kwargs_changed) != root

    population_root = full_original_content_population_root(
        request,
        account.plain_section_content,
    )
    programme = programme_root_for(
        request_root=request.request_root,
        account_root=honest.account.account_root,
        outcome=honest.outcome,
        member_roots=tuple(row.member_root for row in honest.account.members),
        bss_source_set_root=request.bound_bss_source_set_root,
        bss_claim_root=request.bound_bss_claim_root,
        interpretation_observation_root=(
            account.interpretation_observation.observation_root
        ),
        bounded_content_bank_root=honest.bounded_plain_section_content_bank.bank_root,
        full_original_content_population_root=population_root,
    )
    altered_programme = programme_root_for(
        request_root=request.request_root,
        account_root=honest.account.account_root,
        outcome=honest.outcome,
        member_roots=tuple(row.member_root for row in honest.account.members),
        bss_source_set_root=request.bound_bss_source_set_root,
        bss_claim_root=request.bound_bss_claim_root,
        interpretation_observation_root=(
            account.interpretation_observation.observation_root
        ),
        bounded_content_bank_root="f" * 64,
        full_original_content_population_root=population_root,
    )
    assert altered_programme != programme


def test_empty_support_ledger_fails_after_reseal() -> None:
    from lawvm.finland.enactment_genesis.account import (
        plain_section_content_account_root_for,
    )
    from lawvm.finland.enactment_genesis.check import check_finland_base_elaboration
    from lawvm.finland.enactment_genesis.interpretation_check import (
        PlainSectionContentCheckViolation,
        check_plain_direct_section_content,
    )

    payload = _plain_section_payload(("1", " H ", ("  must not pay 10  ",)))
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    content = honest.elaboration.account.plain_section_content
    assert content.mappings and content.resolutions and content.normalizations
    forged = replace(
        content,
        mappings=(),
        normalizations=(),
        resolutions=(),
    )
    forged = replace(
        forged,
        account_root=plain_section_content_account_root_for(
            profile_id=forged.profile_id,
            dispositions=forged.dispositions,
            contributions=forged.contributions,
            mappings=(),
            normalizations=(),
            resolutions=(),
            declared_disposition_count=forged.declared_disposition_count,
            contribution_count=forged.contribution_count,
            unsupported_count=forged.unsupported_count,
        ),
    )
    structural = honest.elaboration.account.structural_occurrence_rows
    leaf = check_plain_direct_section_content(
        request, forged, structural_occurrence_rows=structural
    )
    assert PlainSectionContentCheckViolation.SUPPORT_MISMATCH in leaf
    forged_computation = _rehash_elaboration(honest, plain_section_content=forged)
    assert check_finland_enactment_genesis(request, forged_computation)
    assert check_finland_base_elaboration(request, forged_computation.elaboration)


def _attachment_sibling_payload() -> bytes:
    return _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        '<section eId="sec_1"><num>1 §</num><heading> H </heading>'
        '<subsection eId="sec_1__subsec_1"><content>'
        "<p>  must not pay 10  </p>"
        "</content></subsection></section></hcontainer>"
        '<hcontainer name="attachments">'
        '<section eId="att_1"><num>A</num></section>'
        "</hcontainer>"
    )


def _reseal_plain_content(content, **changes):
    from lawvm.finland.enactment_genesis.account import (
        PlainSectionContentDispositionKind,
        plain_section_content_account_root_for,
    )

    updated = replace(content, **changes)
    unsupported = sum(
        1
        for row in updated.dispositions
        if row.disposition_kind
        not in (
            PlainSectionContentDispositionKind.EMITTED_SECTION_CONTENT,
            PlainSectionContentDispositionKind.MAPPED_COMPONENT,
            PlainSectionContentDispositionKind.TRANSPARENT_CARRIER,
        )
    )
    updated = replace(
        updated,
        unsupported_count=unsupported,
        declared_disposition_count=len(updated.dispositions),
        contribution_count=len(updated.contributions),
    )
    return replace(
        updated,
        account_root=plain_section_content_account_root_for(
            profile_id=updated.profile_id,
            dispositions=updated.dispositions,
            contributions=updated.contributions,
            mappings=updated.mappings,
            normalizations=updated.normalizations,
            resolutions=updated.resolutions,
            declared_disposition_count=updated.declared_disposition_count,
            contribution_count=updated.contribution_count,
            unsupported_count=updated.unsupported_count,
        ),
    )


def _public_refuse_forged_plain_content(honest, forged_content) -> None:
    """Reseal elaboration + bank + genesis and assert both public checkers refuse."""
    from lawvm.finland.enactment_genesis import BoundedContentBankClaim
    from lawvm.finland.enactment_genesis.check import check_finland_base_elaboration
    from lawvm.finland.enactment_genesis.interpretation import (
        receive_bounded_plain_section_content_bank,
    )

    request = honest.request
    structural = honest.elaboration.account.structural_occurrence_rows
    forged_computation = _rehash_elaboration(
        honest, plain_section_content=forged_content
    )
    bank = receive_bounded_plain_section_content_bank(
        request,
        forged_content,
        structural_occurrence_rows=structural,
    )
    forged_computation = replace(
        forged_computation, bounded_plain_section_content_bank=bank
    )
    if forged_computation.programme_root is not None:
        forged_computation = _rehash_genesis(forged_computation)
    assert check_finland_base_elaboration(
        request, forged_computation.elaboration
    )
    assert check_finland_enactment_genesis(request, forged_computation)
    assert bank.claim is BoundedContentBankClaim.REFUSED


def test_selective_residual_erasure_fails_public_receivers() -> None:
    from lawvm.finland.enactment_genesis.account import (
        PlainSectionContentDispositionKind,
        plain_section_disposition_root_for,
    )

    payload = _attachment_sibling_payload()
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    content = honest.elaboration.account.plain_section_content
    assert content.unsupported_count > 0
    new_disps = []
    for row in content.dispositions:
        if row.disposition_kind in (
            PlainSectionContentDispositionKind.EMITTED_SECTION_CONTENT,
            PlainSectionContentDispositionKind.MAPPED_COMPONENT,
            PlainSectionContentDispositionKind.TRANSPARENT_CARRIER,
        ):
            new_disps.append(row)
            continue
        new_disps.append(
            replace(
                row,
                disposition_kind=PlainSectionContentDispositionKind.TRANSPARENT_CARRIER,
                residual_rule_id=None,
                contribution_key=None,
                disposition_root=plain_section_disposition_root_for(
                    revision_id=row.revision_id,
                    occurrence_id=row.occurrence_id,
                    disposition_kind=(
                        PlainSectionContentDispositionKind.TRANSPARENT_CARRIER
                    ),
                    residual_rule_id=None,
                    contribution_key=None,
                    profile_id=content.profile_id,
                ),
            )
        )
    forged = _reseal_plain_content(content, dispositions=tuple(new_disps))
    _public_refuse_forged_plain_content(honest, forged)


def test_orphan_null_mapping_and_wrong_revision_resolution_fail() -> None:
    from lawvm.finland.enactment_genesis.account import (
        PlainSectionComponentRole,
        PlainSectionContentDispositionKind,
        PlainSectionMappingRow,
        PlainSectionResolutionWitness,
        plain_section_mapping_root_for,
        plain_section_resolution_root_for,
    )

    payload = _attachment_sibling_payload()
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    content = honest.elaboration.account.plain_section_content
    orphan_map = PlainSectionMappingRow(
        mapping_id="map:orphan-unique",
        revision_id="unadmitted-revision",
        source_occurrence_id="nonexistent",
        contribution_key=None,
        component_role=PlainSectionComponentRole.TRANSPARENT_WRAPPER_CONTEXT,
        mapping_root=plain_section_mapping_root_for(
            mapping_id="map:orphan-unique",
            revision_id="unadmitted-revision",
            source_occurrence_id="nonexistent",
            contribution_key=None,
            component_role=PlainSectionComponentRole.TRANSPARENT_WRAPPER_CONTEXT,
            profile_id=content.profile_id,
        ),
    )
    orphan_res = PlainSectionResolutionWitness(
        revision_id="unadmitted-revision",
        occurrence_id="nonexistent",
        old_terminal=SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE.value,
        old_terminal_root="",
        rule_id=content.profile_id,
        new_disposition=PlainSectionContentDispositionKind.TRANSPARENT_CARRIER,
        contribution_key=None,
        resolution_root=plain_section_resolution_root_for(
            revision_id="unadmitted-revision",
            occurrence_id="nonexistent",
            old_terminal=SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE.value,
            old_terminal_root="",
            rule_id=content.profile_id,
            new_disposition=PlainSectionContentDispositionKind.TRANSPARENT_CARRIER,
            contribution_key=None,
            profile_id=content.profile_id,
        ),
    )
    forged_map = _reseal_plain_content(
        content, mappings=content.mappings + (orphan_map,)
    )
    _public_refuse_forged_plain_content(honest, forged_map)
    forged_res = _reseal_plain_content(
        content, resolutions=content.resolutions + (orphan_res,)
    )
    _public_refuse_forged_plain_content(honest, forged_res)


def test_invented_resolution_terminals_and_rules_fail() -> None:
    from lawvm.finland.enactment_genesis.account import (
        plain_section_resolution_root_for,
    )

    payload = _attachment_sibling_payload()
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    content = honest.elaboration.account.plain_section_content
    forged_res = tuple(
        replace(
            row,
            old_terminal="invented-old-terminal",
            old_terminal_root="a" * 64,
            rule_id="invented-rule",
            resolution_root=plain_section_resolution_root_for(
                revision_id=row.revision_id,
                occurrence_id=row.occurrence_id,
                old_terminal="invented-old-terminal",
                old_terminal_root="a" * 64,
                rule_id="invented-rule",
                new_disposition=row.new_disposition,
                contribution_key=row.contribution_key,
                profile_id=content.profile_id,
            ),
        )
        for row in content.resolutions
    )
    forged = _reseal_plain_content(content, resolutions=forged_res)
    _public_refuse_forged_plain_content(honest, forged)


def test_unregistered_normalization_rule_fails() -> None:
    from typing import cast

    from lawvm.finland.enactment_genesis.account import (
        PlainSectionNormalizationRuleId,
        plain_section_normalization_witness_root_for,
    )

    payload = _attachment_sibling_payload()
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    content = honest.elaboration.account.plain_section_content
    assert content.normalizations
    forged_norms = tuple(
        replace(
            row,
            rule_id=cast(PlainSectionNormalizationRuleId, "unregistered-normalization"),
            witness_root=plain_section_normalization_witness_root_for(
                rule_id=PlainSectionNormalizationRuleId.XML_BOUNDARY_WHITESPACE,
                source_occurrence_id=row.source_occurrence_id,
                revision_id=row.revision_id,
                before_text=row.before_text,
                after_text=row.after_text,
                profile_id=content.profile_id,
            ),
        )
        for row in content.normalizations
    )
    # Keep before/after text honest; only the rule id is invented.
    forged = _reseal_plain_content(content, normalizations=forged_norms)
    _public_refuse_forged_plain_content(honest, forged)


def test_arbitrary_contribution_dependency_roots_fail() -> None:
    from lawvm.finland.enactment_genesis.account import (
        plain_section_contribution_root_for,
    )

    payload = _attachment_sibling_payload()
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    content = honest.elaboration.account.plain_section_content
    contrib = content.contributions[0]
    forged_contrib = replace(
        contrib,
        support_root="0" * 64,
        evidence_root="1" * 64,
        contribution_root=plain_section_contribution_root_for(
            contribution_key=contrib.contribution_key,
            profile_id=contrib.profile_id,
            work_id=contrib.work_id,
            revision_id=contrib.revision_id,
            source_section_eid=contrib.source_section_eid,
            source_section_occurrence_id=contrib.source_section_occurrence_id,
            content_value_root=contrib.content_value_root,
            support_root="0" * 64,
            evidence_root="1" * 64,
            unresolved_external_placement=contrib.unresolved_external_placement,
            unresolved_temporal_applicability=(
                contrib.unresolved_temporal_applicability
            ),
        ),
    )
    forged = _reseal_plain_content(content, contributions=(forged_contrib,))
    _public_refuse_forged_plain_content(honest, forged)


def test_removed_transparent_wrapper_support_fails() -> None:
    from lawvm.finland.enactment_genesis.account import PlainSectionComponentRole

    payload = _attachment_sibling_payload()
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    content = honest.elaboration.account.plain_section_content
    wrapper_maps = [
        row
        for row in content.mappings
        if row.component_role is PlainSectionComponentRole.TRANSPARENT_WRAPPER_CONTEXT
    ]
    assert wrapper_maps
    wrapper_keys = {
        (row.revision_id, row.source_occurrence_id) for row in wrapper_maps
    }
    forged_maps = tuple(
        row
        for row in content.mappings
        if (row.revision_id, row.source_occurrence_id) not in wrapper_keys
    )
    forged_res = tuple(
        row
        for row in content.resolutions
        if (row.revision_id, row.occurrence_id) not in wrapper_keys
    )
    forged = _reseal_plain_content(
        content, mappings=forged_maps, resolutions=forged_res
    )
    _public_refuse_forged_plain_content(honest, forged)


def test_boundary_whitespace_normalization_preserves_internal_nbsp() -> None:
    nbsp = "\u00a0"
    payload = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        f'<section eId="sec_1"><num> 1 § </num><heading> H </heading>'
        f'<subsection eId="sec_1__subsec_1"><content>'
        f"<p>  keep{nbsp}space  </p>"
        f"</content></subsection></section></hcontainer>"
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    bank = computation.bounded_plain_section_content_bank
    assert len(bank.contributions) == 1
    section = bank.contributions[0].section_value
    assert section.children[0].text == "1 §"
    assert section.children[1].text == "H"
    content_text = section.children[2].children[0].text
    assert content_text == f"keep{nbsp}space"
    assert computation.elaboration.account.plain_section_content.normalizations
    assert check_finland_enactment_genesis(request, computation) == ()


def _structural_count_fields(rows):
    unsupported = sum(
        1
        for row in rows
        if row.terminal is SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
    )
    evidence = sum(
        1
        for row in rows
        if row.terminal is SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
    )
    unavailable = sum(
        1
        for row in rows
        if row.terminal is SourceOccurrenceTerminal.UNAVAILABLE_SOURCE_OCCURRENCE
    )
    gap = sum(
        1
        for row in rows
        if row.terminal is SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE
    )
    return {
        "declared_structural_count": len(rows),
        "structural_unsupported_count": unsupported,
        "structural_evidence_only_count": evidence,
        "structural_unavailable_count": unavailable,
        "structural_source_gap_count": gap,
        "structural_other_count": len(rows)
        - unsupported
        - evidence
        - unavailable
        - gap,
    }


def _refuse_forged_structural_premise(
    honest,
    *,
    structural_rows,
    content,
    expected_elaboration_violation: EnactmentGenesisCheckViolation,
) -> None:
    """Pin structural premise forgeries through bank receivers and public checkers."""
    from unittest.mock import patch

    from lawvm.finland.enactment_genesis import BoundedContentBankClaim
    from lawvm.finland.enactment_genesis import compute as compute_mod
    from lawvm.finland.enactment_genesis.check import (
        check_finland_base_elaboration,
        check_structural_occurrence_rows_against_topology,
    )
    from lawvm.finland.enactment_genesis.interpretation import (
        receive_bounded_plain_section_content_bank,
    )

    request = honest.request
    structural_diag = check_structural_occurrence_rows_against_topology(
        request=request,
        structural_rows=structural_rows,
    )
    assert expected_elaboration_violation in structural_diag

    bank = receive_bounded_plain_section_content_bank(
        request,
        content,
        structural_occurrence_rows=structural_rows,
    )
    assert bank.claim is BoundedContentBankClaim.REFUSED

    forged = _rehash_elaboration(
        honest,
        structural_occurrence_rows=structural_rows,
        plain_section_content=content,
        **_structural_count_fields(structural_rows),
    )
    forged = replace(forged, bounded_plain_section_content_bank=bank)
    if forged.programme_root is not None:
        forged = _rehash_genesis(forged)

    elaboration = check_finland_base_elaboration(request, forged.elaboration)
    genesis = check_finland_enactment_genesis(request, forged)
    assert expected_elaboration_violation in elaboration
    assert expected_elaboration_violation in genesis

    with patch.object(
        compute_mod,
        "compute_finland_base_elaboration",
        return_value=forged.elaboration,
    ):
        via_compute = compute_finland_enactment_genesis(request)
    assert (
        via_compute.bounded_plain_section_content_bank.claim
        is BoundedContentBankClaim.REFUSED
    )


def test_forged_structural_proved_absence_refuses_bank_receivers() -> None:
    from lawvm.finland.enactment_genesis.interpretation import (
        propose_plain_direct_section_content,
    )

    payload = _attachment_sibling_payload()
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    assert honest.bounded_plain_section_content_bank.contributions

    forged_rows = []
    for row in honest.elaboration.account.structural_occurrence_rows:
        promoted = replace(
            row,
            terminal=SourceOccurrenceTerminal.PROVED_LEGAL_ABSENCE,
            disposition_rule_id="forged_proved_absence",
        )
        promoted = replace(
            promoted,
            terminal_root=structural_terminal_root_for(
                **{
                    f.name: getattr(promoted, f.name)
                    for f in fields(promoted)
                    if f.name != "terminal_root"
                }
            ),
        )
        forged_rows.append(promoted)
    forged_structural = tuple(forged_rows)
    # Co-forge content so old terminals/roots match the invalid structural ledger.
    forged_content = propose_plain_direct_section_content(
        request, structural_occurrence_rows=forged_structural
    )
    _refuse_forged_structural_premise(
        honest,
        structural_rows=forged_structural,
        content=forged_content,
        expected_elaboration_violation=(
            EnactmentGenesisCheckViolation.STRUCTURAL_TERMINAL_FORBIDDEN
        ),
    )


def test_forged_structural_terminal_roots_refuse_bank_receivers() -> None:
    from lawvm.finland.enactment_genesis.interpretation import (
        propose_plain_direct_section_content,
    )

    payload = _attachment_sibling_payload()
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    forged_structural = tuple(
        replace(row, terminal_root="d" * 64)
        for row in honest.elaboration.account.structural_occurrence_rows
    )
    forged_content = propose_plain_direct_section_content(
        request, structural_occurrence_rows=forged_structural
    )
    _refuse_forged_structural_premise(
        honest,
        structural_rows=forged_structural,
        content=forged_content,
        expected_elaboration_violation=(
            EnactmentGenesisCheckViolation.STRUCTURAL_ROOT_MISMATCH
        ),
    )


def test_removed_structural_rows_with_fallback_resolutions_refuse_bank() -> None:
    from lawvm.finland.enactment_genesis.account import (
        plain_section_contribution_root_for,
        plain_section_evidence_root_for,
        plain_section_resolution_root_for,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        _independently_expected_plain_section_relation,
    )

    payload = _attachment_sibling_payload()
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    honest = compute_finland_enactment_genesis(request)
    content = honest.elaboration.account.plain_section_content
    assert content.resolutions and content.contributions

    fallback_terminal = SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE.value
    forged_res = tuple(
        replace(
            row,
            old_terminal=fallback_terminal,
            old_terminal_root="",
            resolution_root=plain_section_resolution_root_for(
                revision_id=row.revision_id,
                occurrence_id=row.occurrence_id,
                old_terminal=fallback_terminal,
                old_terminal_root="",
                rule_id=row.rule_id,
                new_disposition=row.new_disposition,
                contribution_key=row.contribution_key,
                profile_id=content.profile_id,
            ),
        )
        for row in content.resolutions
    )
    # Recover syntax evidence roots from the honest expected relation; empty
    # structural withholds fallbacks so refusal is not only a stale-root miss.
    honest_expected = _independently_expected_plain_section_relation(
        request,
        structural_occurrence_rows=(
            honest.elaboration.account.structural_occurrence_rows
        ),
    )
    syntax_by_key = {
        row.contribution_key: row.syntax_subtree_evidence_root
        for row in honest_expected.contributions
    }
    forged_contribs = []
    for contrib in content.contributions:
        owned = [
            row
            for row in forged_res
            if row.contribution_key == contrib.contribution_key
            and row.revision_id == contrib.revision_id
        ]
        evidence_root = plain_section_evidence_root_for(
            contribution_key=contrib.contribution_key,
            source_section_eid=contrib.source_section_eid,
            syntax_subtree_evidence_root=syntax_by_key[contrib.contribution_key],
            resolution_roots=tuple(row.resolution_root for row in owned),
        )
        forged_contribs.append(
            replace(
                contrib,
                evidence_root=evidence_root,
                contribution_root=plain_section_contribution_root_for(
                    contribution_key=contrib.contribution_key,
                    profile_id=contrib.profile_id,
                    work_id=contrib.work_id,
                    revision_id=contrib.revision_id,
                    source_section_eid=contrib.source_section_eid,
                    source_section_occurrence_id=contrib.source_section_occurrence_id,
                    content_value_root=contrib.content_value_root,
                    support_root=contrib.support_root,
                    evidence_root=evidence_root,
                    unresolved_external_placement=(
                        contrib.unresolved_external_placement
                    ),
                    unresolved_temporal_applicability=(
                        contrib.unresolved_temporal_applicability
                    ),
                ),
            )
        )
    forged_content = _reseal_plain_content(
        content,
        resolutions=forged_res,
        contributions=tuple(forged_contribs),
    )
    _refuse_forged_structural_premise(
        honest,
        structural_rows=(),
        content=forged_content,
        expected_elaboration_violation=(
            EnactmentGenesisCheckViolation.STRUCTURAL_TOTALITY_BROKEN
        ),
    )


# --- Body-fragment composition join (cut-2..4 + composition) -----------------


def _plain_section_composition_pair():
    """Lab single-carrier subject → cut-2/3 Produced; cut-4 withholds without temporal owner."""
    from lawvm.finland.enactment_genesis import (
        ContributionConstructionOutcome,
        FragmentCompositionOutcome,
        FragmentElaborationOutcome,
        FragmentTemporalClaimKind,
        ProgrammeClosureOutcome,
        check_finland_body_fragment_composition,
        compute_finland_body_fragment_composition,
    )

    payload = _plain_section_payload(
        ("1", "Alpha", ("first paragraph",)),
        ("2", "Beta", ("second one",)),
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    draft = compute_finland_enactment_genesis(
        _genesis_request(bss, raw, revision_id)
    )
    request = _genesis_request(
        bss,
        raw,
        revision_id,
        predecessor_observations=_matching_predecessors(draft.account.members),
    )
    genesis = compute_finland_enactment_genesis(request)
    composition = compute_finland_body_fragment_composition(
        request, observation_genesis=genesis
    )
    assert composition.cut2.outcome is FragmentElaborationOutcome.PRODUCED
    assert composition.cut3.outcome is ContributionConstructionOutcome.PRODUCED
    assert composition.cut4.outcome is ProgrammeClosureOutcome.WITHHELD
    assert composition.outcome is FragmentCompositionOutcome.WITHHELD
    assert composition.cut4.commitment is not None
    assert all(
        row.claim_kind is FragmentTemporalClaimKind.MISSING_SEMANTICS
        for row in composition.cut4.commitment.temporal_claims
    )
    assert check_finland_body_fragment_composition(request, composition) == ()
    return request, genesis, composition


def test_lab_body_fragment_composition_positive_before_hostiles() -> None:
    request, genesis, composition = _plain_section_composition_pair()
    assert composition.cut2.account.qualifying_carrier_count == 1
    assert len(composition.cut2.account.ordered_contribution_keys) == 2
    assert composition.cut4.commitment is not None
    assert len(composition.cut4.commitment.members) == 2
    # Int-P bank stays unplaced; fragment clears placement only via locus account.
    assert all(
        row.unresolved_external_placement
        for row in genesis.bounded_plain_section_content_bank.contributions
    )
    assert composition.cut2.account.unresolved_external_placement_cleared
    assert composition.cut3.product is not None
    assert composition.cut3.product.unresolved_external_placement is False
    assert composition.composition_root is None
    assert composition.account.checked_fragment_reference is None


def test_multi_carrier_fragment_composition_withholds() -> None:
    from lawvm.finland.enactment_genesis import (
        MULTI_TRANSPARENT_CARRIER_WITHHELD,
        FragmentCompositionOutcome,
        FragmentElaborationOutcome,
        check_finland_body_fragment_composition,
        compute_finland_body_fragment_composition,
    )

    # Two qualifying transparent provisions wrappers under one body.
    section = (
        '<section eId="sec_1"><num>1 §</num><heading>A</heading>'
        '<subsection eId="sec_1__subsec_1"><content><p>x</p></content>'
        "</subsection></section>"
    )
    payload = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        + section
        + "</hcontainer>"
        + '<hcontainer name="statuteProvisionsWrapper">'
        + section.replace("sec_1", "sec_2").replace("1 §", "2 §")
        + "</hcontainer>"
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    draft = compute_finland_enactment_genesis(
        _genesis_request(bss, raw, revision_id)
    )
    request = _genesis_request(
        bss,
        raw,
        revision_id,
        predecessor_observations=_matching_predecessors(draft.account.members),
    )
    genesis = compute_finland_enactment_genesis(request)
    carriers = genesis.elaboration.account.interpretation_observation.transparent_carriers
    assert len(carriers) >= 2
    composition = compute_finland_body_fragment_composition(
        request, observation_genesis=genesis
    )
    assert composition.cut2.outcome is FragmentElaborationOutcome.WITHHELD
    assert composition.cut2.account.withhold_rule_id == (
        MULTI_TRANSPARENT_CARRIER_WITHHELD
    )
    assert composition.outcome is not FragmentCompositionOutcome.PRODUCED
    assert composition.composition_root is None
    assert composition.account.checked_fragment_reference is None
    # Non-positive branch remains independently checkable.
    assert check_finland_body_fragment_composition(request, composition) == ()


def test_observation_wrapper_path_rejected_as_composition_clear() -> None:
    """Produced observation + empty violations must not substitute for join CLEAR."""
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        FragmentCompositionOutcome,
        FragmentElaborationOutcome,
        ContributionConstructionOutcome,
        ProgrammeClosureOutcome,
        check_finland_body_fragment_composition,
        observation_wrapper_is_insufficient_for_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        BodyFragmentCompositionAccount,
        body_fragment_composition_account_root_for,
        body_fragment_composition_claim_root_for,
        body_fragment_composition_root_for,
        cut_check_result_root_for,
    )

    request, genesis, honest = _plain_section_composition_pair()
    assert observation_wrapper_is_insufficient_for_composition(request, genesis)
    assert check_finland_enactment_genesis(request, genesis) == ()

    # Hostile: claim composition Produced while wiping cut-2/3/4 products,
    # retaining only observation Produced + empty genesis violations.
    forged_account = BodyFragmentCompositionAccount(
        composition_profile_id=honest.account.composition_profile_id,
        profile_pairing_id=honest.account.profile_pairing_id,
        work_id=honest.account.work_id,
        cut1_bss_outcome=honest.account.cut1_bss_outcome,
        cut2_outcome=FragmentElaborationOutcome.WITHHELD,
        cut3_outcome=ContributionConstructionOutcome.WITHHELD,
        cut4_outcome=ProgrammeClosureOutcome.WITHHELD,
        frontier_notes=("wrapper_substitute",),
        observation_genesis_outcome=honest.account.observation_genesis_outcome,
        observation_programme_root=honest.account.observation_programme_root,
        int_p_bank_root=honest.account.int_p_bank_root,
        checked_finland_base_origin=None,
        checked_fragment_reference=None,
        legal_state_value=None,
        base_history_origin=None,
        account_root="",
    )
    forged_account = replace(
        forged_account,
        account_root=body_fragment_composition_account_root_for(
            composition_profile_id=forged_account.composition_profile_id,
            profile_pairing_id=forged_account.profile_pairing_id,
            work_id=forged_account.work_id,
            cut1_bss_outcome=forged_account.cut1_bss_outcome,
            cut2_outcome=forged_account.cut2_outcome,
            cut3_outcome=forged_account.cut3_outcome,
            cut4_outcome=forged_account.cut4_outcome,
            frontier_notes=forged_account.frontier_notes,
            observation_genesis_outcome=forged_account.observation_genesis_outcome,
            observation_programme_root=forged_account.observation_programme_root,
            int_p_bank_root=forged_account.int_p_bank_root,
        ),
    )
    forged_cut2 = replace(
        honest.cut2,
        outcome=FragmentElaborationOutcome.WITHHELD,
        elaboration_root=None,
        check_violations=(),
    )
    forged_cut3 = replace(
        honest.cut3,
        outcome=ContributionConstructionOutcome.WITHHELD,
        product=None,
        construction_root=None,
        check_violations=(),
    )
    forged_cut4 = replace(
        honest.cut4,
        outcome=ProgrammeClosureOutcome.WITHHELD,
        commitment=None,
        closure_root=None,
        check_violations=(),
    )
    # Reseal a fake Produced composition root over the withheld cuts.
    fake_root = body_fragment_composition_root_for(
        request_root=request.request_root,
        account_root=forged_account.account_root,
        outcome=FragmentCompositionOutcome.PRODUCED,
        cut2_elaboration_root=None,
        cut3_construction_root=None,
        cut4_closure_root=None,
        cut2_check_result_root=forged_cut2.check_result_root,
        cut3_check_result_root=forged_cut3.check_result_root,
        cut4_check_result_root=forged_cut4.check_result_root,
    )
    result_root = cut_check_result_root_for(
        subject_root=honest.checker_subject_root,
        verdict="pass",
        violations=(),
    )
    forged = replace(
        honest,
        outcome=FragmentCompositionOutcome.PRODUCED,
        account=forged_account,
        cut2=forged_cut2,
        cut3=forged_cut3,
        cut4=forged_cut4,
        composition_root=fake_root,
        check_result_root=result_root,
        check_violations=(),
        claim_root=body_fragment_composition_claim_root_for(
            request_root=request.request_root,
            outcome=FragmentCompositionOutcome.PRODUCED,
            account_root=forged_account.account_root,
            composition_root=fake_root,
            check_result_root=result_root,
        ),
    )
    violations = check_finland_body_fragment_composition(request, forged)
    assert FragmentCompositionCheckViolation.WRAPPER_SUBSTITUTE_PATH in violations
    assert FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT in violations
    assert forged.account.checked_fragment_reference is None


def test_drop_fragment_assignment_with_reseal_fails_composition_check() -> None:
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        check_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        fragment_elaboration_account_root_for,
        fragment_elaboration_root_for,
        cut_check_result_root_for,
        cut_checker_subject_root_for,
        FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1,
    )

    request, _genesis, honest = _plain_section_composition_pair()
    account = honest.cut2.account
    # Drop one assignment + matching locus; reseal account roots.
    dropped_assignments = account.assignments[:-1]
    dropped_loci = tuple(
        row
        for row in account.loci
        if row.contribution_key != account.assignments[-1].contribution_key
    )
    dropped_keys = account.ordered_contribution_keys[:-1]
    new_account_root = fragment_elaboration_account_root_for(
        profile_id=account.profile_id,
        locus_order_relation_id=account.locus_order_relation_id,
        qualifying_carrier_count=account.qualifying_carrier_count,
        qualifying_carrier_candidate_id=account.qualifying_carrier_candidate_id,
        withhold_rule_id=account.withhold_rule_id,
        compartment_rows=account.compartment_rows,
        loci=dropped_loci,
        assignments=dropped_assignments,
        ordered_contribution_keys=dropped_keys,
        structural_occurrence_count=account.structural_occurrence_count,
        int_p_contribution_count=account.int_p_contribution_count,
        int_p_bank_root=account.int_p_bank_root,
        interpretation_observation_root=account.interpretation_observation_root,
        unresolved_external_placement_cleared=(
            account.unresolved_external_placement_cleared
        ),
        frontier_notes=account.frontier_notes,
    )
    forged_account = replace(
        account,
        loci=dropped_loci,
        assignments=dropped_assignments,
        ordered_contribution_keys=dropped_keys,
        account_root=new_account_root,
    )
    subject = cut_checker_subject_root_for(
        cut="cut2",
        profile_id=FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1,
        request_root=request.request_root,
        work_id=request.work_id,
        int_p_bank_root=forged_account.int_p_bank_root,
        claimed_legal_value_root=None,
        claimed_binding_root=None,
        claimed_elaboration_account_root=forged_account.account_root,
    )
    forged_cut2 = replace(
        honest.cut2,
        account=forged_account,
        elaboration_root=fragment_elaboration_root_for(
            request_root=request.request_root,
            account_root=forged_account.account_root,
            outcome=honest.cut2.outcome,
        ),
        checker_subject_root=subject,
        check_result_root=cut_check_result_root_for(
            subject_root=subject, verdict="pass", violations=()
        ),
        check_violations=(),
    )
    # Keep cut3/4 stale (coherent local reseal of cut2 only) — join must refuse.
    forged = replace(honest, cut2=forged_cut2)
    violations = check_finland_body_fragment_composition(request, forged)
    assert violations
    assert (
        FragmentCompositionCheckViolation.CUT2_CHECK_FAILED in violations
        or FragmentCompositionCheckViolation.LOCUS_POPULATION in violations
        or FragmentCompositionCheckViolation.ASSIGNMENT_COVERAGE in violations
        or FragmentCompositionCheckViolation.ACCOUNT_ROOT_MISMATCH in violations
    )
    assert forged.account.checked_fragment_reference is None


def test_foreign_work_cut3_result_splice_rejected() -> None:
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        check_finland_body_fragment_composition,
        compute_finland_body_fragment_composition,
    )

    request_a, _genesis_a, comp_a = _plain_section_composition_pair()
    payload_b = _plain_section_payload(("9", "Other", ("z",)))
    bss_b, raw_b, rev_b = _closed_bss(payload=payload_b, work_id="2024/716")
    draft_b = compute_finland_enactment_genesis(
        _genesis_request(bss_b, raw_b, rev_b)
    )
    request_b = _genesis_request(
        bss_b,
        raw_b,
        rev_b,
        predecessor_observations=_matching_predecessors(draft_b.account.members),
    )
    comp_b = compute_finland_body_fragment_composition(request_b)
    assert comp_b.cut3.check_result_root != comp_a.cut3.check_result_root

    # Splice B's cut-3 check result into A's cut-4 commitment.
    assert comp_a.cut4.commitment is not None
    spliced_commitment = replace(
        comp_a.cut4.commitment,
        cut3_check_result_root=comp_b.cut3.check_result_root,
    )
    forged_cut4 = replace(comp_a.cut4, commitment=spliced_commitment)
    forged = replace(comp_a, cut4=forged_cut4)
    violations = check_finland_body_fragment_composition(request_a, forged)
    assert FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE in violations
    assert forged.account.checked_fragment_reference is None


def test_coherent_foreign_cut3_reseal_rejected() -> None:
    """Resealed foreign cut-3 subject/result must not join-CLEAR."""
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        check_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        body_fragment_composition_claim_root_for,
        contribution_construction_root_for,
        cut_check_result_root_for,
        cut_checker_subject_root_for,
        _seal_cut4,
    )

    request, genesis, honest = _plain_section_composition_pair()
    assert honest.cut3.product is not None
    foreign_subject = cut_checker_subject_root_for(
        cut="cut3",
        profile_id="foreign_profile",
        request_root="bb" * 32,
        work_id="foreign/work",
        int_p_bank_root="cc" * 32,
        claimed_legal_value_root=honest.cut3.product.legal_value_root,
        claimed_binding_root=honest.cut3.product.binding_root,
        claimed_elaboration_account_root=honest.cut2.account.account_root,
    )
    foreign_result = cut_check_result_root_for(
        subject_root=foreign_subject, verdict="pass", violations=()
    )
    cut3 = replace(
        honest.cut3,
        profile_id="foreign_profile",
        checker_subject_root=foreign_subject,
        check_result_root=foreign_result,
        construction_root=contribution_construction_root_for(
            request_root=request.request_root,
            legal_value_root=honest.cut3.product.legal_value_root,
            binding_root=honest.cut3.product.binding_root,
            check_result_root=foreign_result,
            outcome=honest.cut3.outcome,
        ),
    )
    cut4 = _seal_cut4(request, genesis, honest.cut2, cut3)
    forged = replace(
        honest,
        cut3=cut3,
        cut4=cut4,
        composition_root=None,
        claim_root=body_fragment_composition_claim_root_for(
            request_root=request.request_root,
            outcome=honest.outcome,
            account_root=honest.account.account_root,
            composition_root=None,
            check_result_root=honest.check_result_root,
        ),
    )
    violations = check_finland_body_fragment_composition(request, forged)
    assert FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE in violations
    assert forged.account.checked_fragment_reference is None


def test_upstream_observation_conservation_not_laundered() -> None:
    """Upstream genesis conservation refusals must reach the join checker."""
    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        FragmentCompositionOutcome,
        check_finland_body_fragment_composition,
        check_finland_enactment_genesis,
        compute_finland_body_fragment_composition,
    )

    request, genesis, _honest = _plain_section_composition_pair()
    erased = _rehash_genesis(
        genesis,
        members=(),
        crosswalk=(),
        declared_member_count=0,
        compiled_member_count=0,
    )
    upstream = check_finland_enactment_genesis(request, erased)
    assert upstream
    candidate = compute_finland_body_fragment_composition(
        request, observation_genesis=erased
    )
    assert candidate.outcome is not FragmentCompositionOutcome.PRODUCED
    violations = check_finland_body_fragment_composition(request, candidate)
    assert FragmentCompositionCheckViolation.UPSTREAM_CHECK_FAILED in violations
    assert candidate.account.checked_fragment_reference is None


def test_revision_only_change_preserves_contribution_legal_value_root() -> None:
    """W-evidence revision-only change preserves legal-value root."""
    from lawvm.finland.enactment_genesis import (
        ContributionConstructionOutcome,
        check_finland_body_fragment_composition,
        compute_finland_body_fragment_composition,
    )

    payload = _plain_section_payload(
        ("1", "Alpha", ("first paragraph",)),
        ("2", "Beta", ("second one",)),
    )
    products = []
    for revision in ("rev:evidence-a", "rev:evidence-b"):
        bss, raw, rev = _closed_bss(payload=payload, revision_id=revision)
        draft = compute_finland_enactment_genesis(
            _genesis_request(bss, raw, rev)
        )
        request = _genesis_request(
            bss,
            raw,
            rev,
            predecessor_observations=_matching_predecessors(draft.account.members),
        )
        composition = compute_finland_body_fragment_composition(request)
        assert composition.cut3.outcome is ContributionConstructionOutcome.PRODUCED
        assert check_finland_body_fragment_composition(request, composition) == ()
        products.append(composition)
    a, b = products
    content_a = tuple(
        row.content_value_root
        for row in a.observation_genesis.bounded_plain_section_content_bank.contributions
    )
    content_b = tuple(
        row.content_value_root
        for row in b.observation_genesis.bounded_plain_section_content_bank.contributions
    )
    assert content_a == content_b
    assert a.cut3.product is not None and b.cut3.product is not None
    assert a.cut3.product.legal_value_root == b.cut3.product.legal_value_root
    # Support / evidence / binding / programme may change with revision.
    assert a.cut3.product.support_root != b.cut3.product.support_root
    assert a.cut3.product.evidence_root != b.cut3.product.evidence_root
    assert a.cut3.product.binding_root != b.cut3.product.binding_root
    assert a.cut4.commitment is not None and b.cut4.commitment is not None
    assert a.cut4.commitment.enactment_genesis_programme_exact_root != (
        b.cut4.commitment.enactment_genesis_programme_exact_root
    )


def test_unbound_scope_temporal_product_fields_rejected() -> None:
    """Altered scope/temporal/keys on the cut-3 product must violate."""
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        check_finland_body_fragment_composition,
    )

    request, _genesis, honest = _plain_section_composition_pair()
    assert honest.cut3.product is not None
    product = replace(
        honest.cut3.product,
        claimed_scope="full_work",
        contribution_keys=(),
        unresolved_temporal_applicability=False,
        identity_outside_profile=False,
    )
    forged = replace(honest, cut3=replace(honest.cut3, product=product))
    violations = check_finland_body_fragment_composition(request, forged)
    assert FragmentCompositionCheckViolation.CONTRIBUTION_PRODUCT_MISMATCH in (
        violations
    )
    assert forged.account.checked_fragment_reference is None


def test_subsection_locus_invention_rejected() -> None:
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        check_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        FragmentLocusRow,
        FI_PLAIN_SECTION_FRAGMENT_LOCUS_ORDER_V1,
        fragment_locus_root_for,
        fragment_elaboration_account_root_for,
    )

    request, _genesis, honest = _plain_section_composition_pair()
    account = honest.cut2.account
    forged_locus = FragmentLocusRow(
        locus_id="locus:forged_subsection",
        parent_locus_id=account.loci[0].locus_id,
        segment_kind="subsection",
        contribution_key=None,
        source_section_occurrence_id=None,
        order_ordinal=0,
        locus_root=fragment_locus_root_for(
            locus_id="locus:forged_subsection",
            parent_locus_id=account.loci[0].locus_id,
            segment_kind="subsection",
            contribution_key=None,
            source_section_occurrence_id=None,
            order_ordinal=0,
            relation_id=FI_PLAIN_SECTION_FRAGMENT_LOCUS_ORDER_V1,
        ),
    )
    new_loci = (*account.loci, forged_locus)
    forged_account = replace(
        account,
        loci=new_loci,
        account_root=fragment_elaboration_account_root_for(
            profile_id=account.profile_id,
            locus_order_relation_id=account.locus_order_relation_id,
            qualifying_carrier_count=account.qualifying_carrier_count,
            qualifying_carrier_candidate_id=account.qualifying_carrier_candidate_id,
            withhold_rule_id=account.withhold_rule_id,
            compartment_rows=account.compartment_rows,
            loci=new_loci,
            assignments=account.assignments,
            ordered_contribution_keys=account.ordered_contribution_keys,
            structural_occurrence_count=account.structural_occurrence_count,
            int_p_contribution_count=account.int_p_contribution_count,
            int_p_bank_root=account.int_p_bank_root,
            interpretation_observation_root=account.interpretation_observation_root,
            unresolved_external_placement_cleared=(
                account.unresolved_external_placement_cleared
            ),
            frontier_notes=account.frontier_notes,
        ),
    )
    forged = replace(honest, cut2=replace(honest.cut2, account=forged_account))
    violations = check_finland_body_fragment_composition(request, forged)
    assert FragmentCompositionCheckViolation.EXTRA_LOCUS in violations or (
        FragmentCompositionCheckViolation.CUT2_CHECK_FAILED in violations
    )


def test_composition_does_not_emit_legal_state_or_history_origin() -> None:
    _request, _genesis, composition = _plain_section_composition_pair()
    assert composition.account.legal_state_value is None
    assert composition.account.base_history_origin is None
    assert composition.account.checked_finland_base_origin is None
    assert composition.cut3.product is not None
    assert composition.cut3.product.occupancy_asserted is False
    assert "LegalStateValue" not in type(composition).__name__


def test_assignment_locus_unbound_rejected() -> None:
    """Assignment targeting a nonexistent locus must refuse at the public checker."""
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        check_finland_body_fragment_composition,
    )

    request, _genesis, honest = _plain_section_composition_pair()
    assignments = (
        replace(honest.cut2.account.assignments[0], locus_id="missing:locus"),
        *honest.cut2.account.assignments[1:],
    )
    forged = replace(
        honest,
        cut2=replace(
            honest.cut2,
            account=replace(honest.cut2.account, assignments=assignments),
        ),
    )
    violations = check_finland_body_fragment_composition(request, forged)
    assert (
        FragmentCompositionCheckViolation.ASSIGNMENT_LOCUS_UNBOUND in violations
        or FragmentCompositionCheckViolation.ACCOUNT_ROOT_MISMATCH in violations
        or FragmentCompositionCheckViolation.CUT2_CHECK_FAILED in violations
    )


def test_foreign_cut2_profile_rejected() -> None:
    """Carried cut-2 profile must bind the elaboration constant."""
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        check_finland_body_fragment_composition,
    )

    request, _genesis, honest = _plain_section_composition_pair()
    forged = replace(
        honest, cut2=replace(honest.cut2, profile_id="foreign_profile")
    )
    violations = check_finland_body_fragment_composition(request, forged)
    assert FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH in violations


def test_intermediate_root_reseal_rejected() -> None:
    """Arbitrary intermediate roots under a resealed outer envelope must refuse."""
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        check_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        body_fragment_composition_claim_root_for,
    )

    request, _genesis, honest = _plain_section_composition_pair()

    def envelope(candidate):
        return replace(
            candidate,
            composition_root=None,
            claim_root=body_fragment_composition_claim_root_for(
                request_root=request.request_root,
                outcome=candidate.outcome,
                account_root=candidate.account.account_root,
                composition_root=None,
                check_result_root=candidate.check_result_root,
            ),
        )

    for name, field in (
        ("cut2", "elaboration_root"),
        ("cut3", "construction_root"),
    ):
        forged = envelope(
            replace(
                honest,
                **{name: replace(getattr(honest, name), **{field: "ee" * 32})},
            )
        )
        violations = check_finland_body_fragment_composition(request, forged)
        assert (
            FragmentCompositionCheckViolation.INTERMEDIATE_ROOT_MISMATCH in violations
            or FragmentCompositionCheckViolation.CUT2_CHECK_FAILED in violations
            or FragmentCompositionCheckViolation.CUT3_CHECK_FAILED in violations
        )


def test_foreign_composition_subject_result_rejected() -> None:
    """Foreign outer composition subject/result must not join-CLEAR."""
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        check_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        body_fragment_composition_claim_root_for,
        cut_check_result_root_for,
        cut_checker_subject_root_for,
    )

    request, _genesis, honest = _plain_section_composition_pair()
    subject = cut_checker_subject_root_for(
        cut="composition",
        profile_id=honest.composition_profile_id,
        request_root="bb" * 32,
        work_id="foreign/work",
        int_p_bank_root="cc" * 32,
        claimed_legal_value_root=(
            None if honest.cut3.product is None else honest.cut3.product.legal_value_root
        ),
        claimed_binding_root=(
            None if honest.cut3.product is None else honest.cut3.product.binding_root
        ),
        claimed_elaboration_account_root=honest.cut2.account.account_root,
    )
    result = cut_check_result_root_for(
        subject_root=subject, verdict="pass", violations=()
    )
    forged = replace(
        honest,
        checker_subject_root=subject,
        check_result_root=result,
        check_violations=(),
        claim_root=body_fragment_composition_claim_root_for(
            request_root=request.request_root,
            outcome=honest.outcome,
            account_root=honest.account.account_root,
            composition_root=honest.composition_root,
            check_result_root=result,
        ),
    )
    violations = check_finland_body_fragment_composition(request, forged)
    assert FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE in violations


def test_foreign_composition_result_under_honest_subject_rejected() -> None:
    """Foreign/mismatched outer result under the honest subject must not CLEAR."""
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        check_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        body_fragment_composition_claim_root_for,
        cut_check_result_root_for,
    )

    request, _genesis, honest = _plain_section_composition_pair()
    assert check_finland_body_fragment_composition(request, honest) == ()

    foreign_result = cut_check_result_root_for(
        subject_root=honest.checker_subject_root,
        verdict="pass",
        violations=(FragmentCompositionCheckViolation.LOCUS_ORDER,),
    )
    assert foreign_result != honest.check_result_root
    forged = replace(
        honest,
        check_result_root=foreign_result,
        check_violations=(),
        claim_root=body_fragment_composition_claim_root_for(
            request_root=request.request_root,
            outcome=honest.outcome,
            account_root=honest.account.account_root,
            composition_root=honest.composition_root,
            check_result_root=foreign_result,
        ),
    )
    violations = check_finland_body_fragment_composition(request, forged)
    assert FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE in violations

    alien = replace(
        honest,
        check_result_root="ab" * 32,
        check_violations=(),
        claim_root=body_fragment_composition_claim_root_for(
            request_root=request.request_root,
            outcome=honest.outcome,
            account_root=honest.account.account_root,
            composition_root=honest.composition_root,
            check_result_root="ab" * 32,
        ),
    )
    alien_v = check_finland_body_fragment_composition(request, alien)
    assert FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE in alien_v


def test_empty_outer_claim_and_pass_with_carried_fail_rejected() -> None:
    """Empty claim, invented carried fails, and empty result refuse."""
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        check_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        body_fragment_composition_claim_root_for,
        cut_check_result_root_for,
    )

    request, _genesis, honest = _plain_section_composition_pair()
    assert check_finland_body_fragment_composition(request, honest) == ()

    empty_claim = replace(honest, claim_root="")
    empty_v = check_finland_body_fragment_composition(request, empty_claim)
    assert FragmentCompositionCheckViolation.CLAIM_ROOT_MISMATCH in empty_v

    pass_result = cut_check_result_root_for(
        subject_root=honest.checker_subject_root,
        verdict="pass",
        violations=(),
    )
    carried_fail = replace(
        honest,
        check_result_root=pass_result,
        check_violations=(FragmentCompositionCheckViolation.LOCUS_ORDER,),
        claim_root=body_fragment_composition_claim_root_for(
            request_root=request.request_root,
            outcome=honest.outcome,
            account_root=honest.account.account_root,
            composition_root=honest.composition_root,
            check_result_root=pass_result,
        ),
    )
    carried_v = check_finland_body_fragment_composition(request, carried_fail)
    assert FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE in carried_v

    invented = (FragmentCompositionCheckViolation.LOCUS_ORDER,)
    invented_fail = cut_check_result_root_for(
        subject_root=honest.checker_subject_root,
        verdict="fail",
        violations=invented,
    )
    invented_forged = replace(
        honest,
        check_result_root=invented_fail,
        check_violations=invented,
        claim_root=body_fragment_composition_claim_root_for(
            request_root=request.request_root,
            outcome=honest.outcome,
            account_root=honest.account.account_root,
            composition_root=honest.composition_root,
            check_result_root=invented_fail,
        ),
    )
    invented_v = check_finland_body_fragment_composition(request, invented_forged)
    assert FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE in invented_v

    empty_result = replace(
        honest,
        check_result_root="",
        check_violations=(),
        claim_root=body_fragment_composition_claim_root_for(
            request_root=request.request_root,
            outcome=honest.outcome,
            account_root=honest.account.account_root,
            composition_root=honest.composition_root,
            check_result_root="",
        ),
    )
    empty_result_v = check_finland_body_fragment_composition(request, empty_result)
    assert FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE in empty_result_v

    empty_both = replace(honest, check_result_root="", claim_root="", check_violations=())
    empty_both_v = check_finland_body_fragment_composition(request, empty_both)
    assert FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE in empty_both_v


def test_unevidenced_empty_temporal_claim_rejected() -> None:
    """Dangling unevidenced empty/N/A temporal claims must refuse."""
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        FragmentTemporalClaimKind,
        check_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        fragment_temporal_claim_root_for,
    )

    request, _genesis, honest = _plain_section_composition_pair()
    assert honest.cut4.commitment is not None
    bad_claims = tuple(
        replace(
            row,
            member_id="missing:member",
            claim_kind=FragmentTemporalClaimKind.EVIDENCED_EMPTY_NA,
            evidence_root=None,
            claim_root=fragment_temporal_claim_root_for(
                member_id="missing:member",
                claim_kind=FragmentTemporalClaimKind.EVIDENCED_EMPTY_NA,
                evidence_root=None,
            ),
        )
        for row in honest.cut4.commitment.temporal_claims
    )
    forged = replace(
        honest,
        cut4=replace(
            honest.cut4,
            commitment=replace(honest.cut4.commitment, temporal_claims=bad_claims),
        ),
    )
    violations = check_finland_body_fragment_composition(request, forged)
    assert (
        FragmentCompositionCheckViolation.TEMPORAL_EMPTY_UNEVIDENCED in violations
        or FragmentCompositionCheckViolation.TEMPORAL_CLAIM_MISSING in violations
        or FragmentCompositionCheckViolation.CUT4_CHECK_FAILED in violations
    )


def test_blanket_represented_unresolved_without_source_rejected() -> None:
    """REPRESENTED_UNRESOLVED without a typed source temporal owner must refuse."""
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        FragmentTemporalClaimKind,
        ProgrammeClosureOutcome,
        check_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        fragment_temporal_claim_root_for,
    )

    request, _genesis, honest = _plain_section_composition_pair()
    assert honest.cut4.commitment is not None
    contingent = tuple(
        replace(
            row,
            claim_kind=FragmentTemporalClaimKind.REPRESENTED_UNRESOLVED,
            evidence_root=None,
            claim_root=fragment_temporal_claim_root_for(
                member_id=row.member_id,
                claim_kind=FragmentTemporalClaimKind.REPRESENTED_UNRESOLVED,
                evidence_root=None,
            ),
        )
        for row in honest.cut4.commitment.temporal_claims
    )
    forged = replace(
        honest,
        cut4=replace(
            honest.cut4,
            outcome=ProgrammeClosureOutcome.PRODUCED,
            commitment=replace(honest.cut4.commitment, temporal_claims=contingent),
            closure_root="dd" * 32,
        ),
        outcome=honest.outcome,
    )
    violations = check_finland_body_fragment_composition(request, forged)
    assert (
        FragmentCompositionCheckViolation.TEMPORAL_CONTINGENCY_WITHOUT_SOURCE
        in violations
        or FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT in violations
        or FragmentCompositionCheckViolation.CUT4_CHECK_FAILED in violations
    )


def test_public_checkers_independent_of_semantic_candidate_builders() -> None:
    """Public checkers must not re-enter cut semantic candidate builders."""
    import lawvm.finland.enactment_genesis.body_fragment_composition as m

    request, _genesis, honest = _plain_section_composition_pair()
    assert m.check_finland_body_fragment_composition(request, honest) == ()

    def poison(*_args, **_kwargs):
        raise RuntimeError("producer_builder_reentered")

    for name in (
        "_build_expected_cut2_account",
        "_build_expected_cut3_product",
        "_build_expected_cut4_commitment",
    ):
        saved = getattr(m, name)
        try:
            setattr(m, name, poison)
            assert m.check_finland_body_fragment_composition(request, honest) == ()
            assert m.check_fragment_elaboration(
                request, honest.observation_genesis, honest.cut2
            ) == ()
            assert m.check_contribution_construction(
                request, honest.observation_genesis, honest.cut2, honest.cut3
            ) == ()
            assert m.check_programme_closure(
                request,
                honest.observation_genesis,
                honest.cut2,
                honest.cut3,
                honest.cut4,
            ) == ()
        finally:
            setattr(m, name, saved)
    assert m.check_finland_body_fragment_composition(request, honest) == ()


def _reseal_cut4_commitment(commitment):
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        enactment_genesis_programme_exact_root_for,
    )

    return replace(
        commitment,
        enactment_genesis_programme_exact_root=enactment_genesis_programme_exact_root_for(
            programme_profile_id=commitment.programme_profile_id,
            member_roots=tuple(row.member_root for row in commitment.members),
            crosswalk_roots=tuple(
                row.crosswalk_root for row in commitment.crosswalk
            ),
            temporal_claim_roots=tuple(
                row.claim_root for row in commitment.temporal_claims
            ),
            grouping_dependency_disposition=(
                commitment.grouping_dependency_disposition
            ),
            grouping_dependency_evidence_root=(
                commitment.grouping_dependency_evidence_root
            ),
            genesis_contribution_legal_value_root=(
                commitment.genesis_contribution_legal_value_root
            ),
            genesis_contribution_binding_root=(
                commitment.genesis_contribution_binding_root
            ),
            cut3_check_result_root=commitment.cut3_check_result_root,
            bss_claim_root=commitment.bss_claim_root,
            bss_source_set_root=commitment.bss_source_set_root,
            observation_account_root=commitment.observation_account_root,
        ),
    )


def _cut2_coherent_join_candidate(request, genesis, honest, account):
    """Reseal cut-2 account + downstream cuts + outer subject/result/claim."""
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        body_fragment_composition_claim_root_for,
        cut_check_result_root_for,
        cut_checker_subject_root_for,
        fragment_elaboration_account_root_for,
        fragment_elaboration_root_for,
        _seal_cut3,
        _seal_cut4,
    )

    account = replace(
        account,
        account_root=fragment_elaboration_account_root_for(
            profile_id=account.profile_id,
            locus_order_relation_id=account.locus_order_relation_id,
            qualifying_carrier_count=account.qualifying_carrier_count,
            qualifying_carrier_candidate_id=account.qualifying_carrier_candidate_id,
            withhold_rule_id=account.withhold_rule_id,
            compartment_rows=account.compartment_rows,
            loci=account.loci,
            assignments=account.assignments,
            ordered_contribution_keys=account.ordered_contribution_keys,
            structural_occurrence_count=account.structural_occurrence_count,
            int_p_contribution_count=account.int_p_contribution_count,
            int_p_bank_root=account.int_p_bank_root,
            interpretation_observation_root=account.interpretation_observation_root,
            unresolved_external_placement_cleared=(
                account.unresolved_external_placement_cleared
            ),
            frontier_notes=account.frontier_notes,
        ),
    )
    cut2 = replace(
        honest.cut2,
        account=account,
        elaboration_root=fragment_elaboration_root_for(
            request_root=request.request_root,
            account_root=account.account_root,
            outcome=honest.cut2.outcome,
        ),
    )
    subject = cut_checker_subject_root_for(
        cut="cut2",
        profile_id=cut2.profile_id,
        request_root=request.request_root,
        work_id=request.work_id,
        int_p_bank_root=account.int_p_bank_root,
        claimed_legal_value_root=None,
        claimed_binding_root=None,
        claimed_elaboration_account_root=account.account_root,
    )
    cut2 = replace(
        cut2,
        checker_subject_root=subject,
        check_result_root=cut_check_result_root_for(
            subject_root=subject, verdict="pass", violations=()
        ),
    )
    cut3 = _seal_cut3(request, genesis, cut2)
    cut4 = _seal_cut4(request, genesis, cut2, cut3)
    assert cut3.product is not None
    outer_subject = cut_checker_subject_root_for(
        cut="composition",
        profile_id=honest.composition_profile_id,
        request_root=request.request_root,
        work_id=request.work_id,
        int_p_bank_root=account.int_p_bank_root,
        claimed_legal_value_root=cut3.product.legal_value_root,
        claimed_binding_root=cut3.product.binding_root,
        claimed_elaboration_account_root=account.account_root,
    )
    outer_result = cut_check_result_root_for(
        subject_root=outer_subject, verdict="pass", violations=()
    )
    return replace(
        honest,
        cut2=cut2,
        cut3=cut3,
        cut4=cut4,
        checker_subject_root=outer_subject,
        check_result_root=outer_result,
        claim_root=body_fragment_composition_claim_root_for(
            request_root=request.request_root,
            outcome=honest.outcome,
            account_root=honest.account.account_root,
            composition_root=honest.composition_root,
            check_result_root=outer_result,
        ),
    )


def test_invented_temporal_evidence_hash_rejected() -> None:
    """Non-null temporal evidence must resolve to a source owner or refuse."""
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        FragmentTemporalClaimKind,
        check_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        fragment_temporal_claim_root_for,
    )

    request, _genesis, honest = _plain_section_composition_pair()
    assert honest.cut4.commitment is not None
    claims = tuple(
        replace(
            row,
            claim_kind=FragmentTemporalClaimKind.EVIDENCED_EMPTY_NA,
            evidence_root="ab" * 32,
            claim_root=fragment_temporal_claim_root_for(
                member_id=row.member_id,
                claim_kind=FragmentTemporalClaimKind.EVIDENCED_EMPTY_NA,
                evidence_root="ab" * 32,
            ),
        )
        for row in honest.cut4.commitment.temporal_claims
    )
    commitment = _reseal_cut4_commitment(
        replace(honest.cut4.commitment, temporal_claims=claims)
    )
    forged = replace(
        honest, cut4=replace(honest.cut4, commitment=commitment)
    )
    violations = check_finland_body_fragment_composition(request, forged)
    assert (
        FragmentCompositionCheckViolation.EVIDENCE_ROOT_MISMATCH in violations
        or FragmentCompositionCheckViolation.CUT4_CHECK_FAILED in violations
    )


def test_duplicate_temporal_member_coverage_rejected() -> None:
    """Temporal claims must cover each programme member exactly once."""
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        FragmentTemporalClaimKind,
        check_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        fragment_temporal_claim_root_for,
    )

    request, _genesis, honest = _plain_section_composition_pair()
    assert honest.cut4.commitment is not None
    first = honest.cut4.commitment.temporal_claims[0]
    second = honest.cut4.commitment.temporal_claims[1]
    claims = (
        first,
        replace(
            second,
            member_id=first.member_id,
            evidence_root="cd" * 32,
            claim_root=fragment_temporal_claim_root_for(
                member_id=first.member_id,
                claim_kind=FragmentTemporalClaimKind.MISSING_SEMANTICS,
                evidence_root="cd" * 32,
            ),
        ),
    )
    commitment = _reseal_cut4_commitment(
        replace(honest.cut4.commitment, temporal_claims=claims)
    )
    forged = replace(
        honest, cut4=replace(honest.cut4, commitment=commitment)
    )
    violations = check_finland_body_fragment_composition(request, forged)
    assert (
        FragmentCompositionCheckViolation.TEMPORAL_CLAIM_MISSING in violations
        or FragmentCompositionCheckViolation.EVIDENCE_ROOT_MISMATCH in violations
        or FragmentCompositionCheckViolation.CUT4_CHECK_FAILED in violations
    )


def test_crosswired_programme_crosswalk_rejected() -> None:
    """Crosswalk rows must bind the corresponding member source/contribution."""
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        check_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        fragment_programme_crosswalk_root_for,
    )

    request, _genesis, honest = _plain_section_composition_pair()
    assert honest.cut4.commitment is not None
    commitment = honest.cut4.commitment
    members = commitment.members
    crosswalk = tuple(
        replace(
            row,
            member_id=members[(index + 1) % len(members)].member_id,
            crosswalk_root=fragment_programme_crosswalk_root_for(
                source_section_occurrence_id=row.source_section_occurrence_id,
                member_id=members[(index + 1) % len(members)].member_id,
                contribution_key=row.contribution_key,
            ),
        )
        for index, row in enumerate(commitment.crosswalk)
    )
    forged_commitment = _reseal_cut4_commitment(
        replace(commitment, crosswalk=crosswalk)
    )
    forged = replace(
        honest, cut4=replace(honest.cut4, commitment=forged_commitment)
    )
    violations = check_finland_body_fragment_composition(request, forged)
    assert (
        FragmentCompositionCheckViolation.PROGRAMME_CROSSWALK in violations
        or FragmentCompositionCheckViolation.CUT4_CHECK_FAILED in violations
    )


def test_cut2_source_relation_attacks_refused_on_public_join() -> None:
    """Join must refuse the four coherent cut-2 source-relation attacks.

    Each attack must carry the prior account-mismatch class
    (``fragment_account_root_mismatch``) in addition to the detailed
    source-relation diagnostic. Honest control must not emit that class.
    """
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        check_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        fragment_locus_root_for,
    )

    request, genesis, honest = _plain_section_composition_pair()
    account = honest.cut2.account
    honest_v = check_finland_body_fragment_composition(request, honest)
    assert honest_v == ()
    assert (
        FragmentCompositionCheckViolation.ACCOUNT_ROOT_MISMATCH not in honest_v
    )

    foreign_carrier = _cut2_coherent_join_candidate(
        request,
        genesis,
        honest,
        replace(account, qualifying_carrier_candidate_id="foreign:carrier"),
    )
    foreign_v = check_finland_body_fragment_composition(request, foreign_carrier)
    assert FragmentCompositionCheckViolation.CARRIER_CARDINALITY in foreign_v
    assert FragmentCompositionCheckViolation.ACCOUNT_ROOT_MISMATCH in foreign_v

    erased = _cut2_coherent_join_candidate(
        request, genesis, honest, replace(account, compartment_rows=())
    )
    erased_v = check_finland_body_fragment_composition(request, erased)
    assert FragmentCompositionCheckViolation.COMPARTMENT_DISPOSITION in erased_v
    assert FragmentCompositionCheckViolation.ACCOUNT_ROOT_MISMATCH in erased_v

    false_order_loci = tuple(
        replace(
            row,
            order_ordinal=99 - index,
            locus_root=fragment_locus_root_for(
                locus_id=row.locus_id,
                parent_locus_id=row.parent_locus_id,
                segment_kind=row.segment_kind,
                contribution_key=row.contribution_key,
                source_section_occurrence_id=row.source_section_occurrence_id,
                order_ordinal=99 - index,
                relation_id=account.locus_order_relation_id,
            ),
        )
        if row.segment_kind == "section"
        else row
        for index, row in enumerate(account.loci)
    )
    false_order = _cut2_coherent_join_candidate(
        request, genesis, honest, replace(account, loci=false_order_loci)
    )
    false_order_v = check_finland_body_fragment_composition(request, false_order)
    assert FragmentCompositionCheckViolation.LOCUS_ORDER in false_order_v
    assert FragmentCompositionCheckViolation.ACCOUNT_ROOT_MISMATCH in false_order_v
    assert false_order.cut3.product is not None
    assert honest.cut3.product is not None
    assert (
        false_order.cut3.product.legal_value_root
        != honest.cut3.product.legal_value_root
    )

    missing_root = _cut2_coherent_join_candidate(
        request, genesis, honest, replace(account, loci=account.loci[1:])
    )
    missing_root_v = check_finland_body_fragment_composition(request, missing_root)
    assert (
        FragmentCompositionCheckViolation.LOCUS_POPULATION in missing_root_v
        or FragmentCompositionCheckViolation.LOCUS_PARENT in missing_root_v
    )
    assert (
        FragmentCompositionCheckViolation.ACCOUNT_ROOT_MISMATCH in missing_root_v
    )


def test_honest_composition_banks_missing_temporal_grouping_owners() -> None:
    """Withheld composition records concrete missing-owner relation ids."""
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        MISSING_EMPTY_CLAIM_EVIDENCE,
        MISSING_GENESIS_GROUPING_DEPENDENCY_RELATION,
        MISSING_SOURCE_OWNED_TEMPORAL_CLAIM_RELATION,
        FragmentTemporalClaimKind,
    )

    _request, _genesis, honest = _plain_section_composition_pair()
    assert MISSING_SOURCE_OWNED_TEMPORAL_CLAIM_RELATION in honest.account.frontier_notes
    assert (
        MISSING_GENESIS_GROUPING_DEPENDENCY_RELATION in honest.account.frontier_notes
    )
    assert MISSING_EMPTY_CLAIM_EVIDENCE in honest.account.frontier_notes
    assert honest.source_owned_closure.closed is False
    assert honest.source_owned_closure.fixed_dates == ()
    assert honest.source_owned_closure.represented_conditions == ()
    assert honest.whole_work_original.checked_programme is None
    assert honest.cut4.commitment is not None
    assert all(
        row.claim_kind is FragmentTemporalClaimKind.MISSING_SEMANTICS
        for row in honest.cut4.commitment.temporal_claims
    )


def _richer_original_sections_payload(*, include_exclusion: bool) -> bytes:
    """sec_1 inline, sec_6/sec_7 tables, and optional sec_5 exclusion list."""
    exclusion = ""
    if include_exclusion:
        exclusion = (
            '<section eId="sec_5"><num>5 §</num><heading>Rajaus</heading>'
            '<subsection eId="sec_5__subsec_1">'
            "<intro><p>Ei näitä</p></intro>"
            '<paragraph eId="sec_5__para_1"><num>1)</num>'
            "<content><p>kohta yksi</p></content></paragraph>"
            "</subsection></section>"
        )
    return _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        '<section eId="sec_1"><num>1 §</num><heading>Alku</heading>'
        '<subsection eId="sec_1__subsec_1"><content>'
        "<p>ennen <i>termi</i> jälkeen</p>"
        "</content></subsection></section>"
        f"{exclusion}"
        '<section eId="sec_6"><num>6 §</num><heading>Määrä</heading>'
        '<subsection eId="sec_6__subsec_1"><content>'
        "<p>johtolause</p><table><tr><td><p>a</p></td><td><p>b</p></td></tr></table>"
        "</content></subsection></section>"
        '<section eId="sec_7"><num>7 §</num><heading>Koko</heading>'
        '<subsection eId="sec_7__subsec_1"><content>'
        "<p>osuus</p><table><tr><td><p>c</p></td><td><p>d</p></td></tr></table>"
        "</content></subsection></section>"
        "</hcontainer>"
    )


def test_full_original_content_population_joins_checked_families_only() -> None:
    """Plain bank stays leaf sections. Richer shapes join only as a complete set."""
    from dataclasses import fields

    from lawvm.finland.enactment_genesis.account import GenesisMemberTerminal
    from lawvm.finland.enactment_genesis.original_content_membership import (
        OriginalContentSectionMember,
        _GRANT_GRID_GRAMMAR_ID,
    )
    from lawvm.finland.original_enactment_source_completeness.pins import (
        INLINE_PRESERVED_PARAGRAPH_FAMILY_ID,
        MULTI_PARAGRAPH_SUBSECTION_FAMILY_ID,
        OPERATIVE_TABLE_FAMILY_ID,
    )

    payload = _richer_original_sections_payload(include_exclusion=True)
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    assert computation.outcome is EnactmentGenesisOutcome.PRODUCED
    assert computation.elaboration.account.plain_section_content.contribution_count == 0
    membership = computation.original_content_membership
    assert membership is not None
    assert {row.section_eid for row in membership.members} == {
        "sec_1",
        "sec_5",
        "sec_6",
        "sec_7",
    }
    assert {row.family_id for row in membership.members} == {
        INLINE_PRESERVED_PARAGRAPH_FAMILY_ID,
        MULTI_PARAGRAPH_SUBSECTION_FAMILY_ID,
        OPERATIVE_TABLE_FAMILY_ID,
    }
    assert "cells" not in {row.name for row in fields(OriginalContentSectionMember)}
    tables = tuple(
        row for row in membership.members if row.family_id == OPERATIVE_TABLE_FAMILY_ID
    )
    assert {row.section_eid for row in tables} == {"sec_6", "sec_7"}
    assert {row.cell_binding_grammar for row in tables} == {_GRANT_GRID_GRAMMAR_ID}
    assert all(row.cell_binding_grammar is None for row in membership.members if row not in tables)
    population_root = membership.population_root
    assert computation.programme_root == programme_root_for(
        request_root=request.request_root,
        account_root=computation.account.account_root,
        outcome=computation.outcome,
        member_roots=tuple(
            row.member_root
            for row in computation.account.members
            if row.terminal is GenesisMemberTerminal.COMPILED_GENESIS_OCCURRENCE
        ),
        bss_source_set_root=request.bound_bss_source_set_root,
        bss_claim_root=request.bound_bss_claim_root,
        interpretation_observation_root=(
            computation.elaboration.account.interpretation_observation.observation_root
        ),
        bounded_content_bank_root=computation.bounded_plain_section_content_bank.bank_root,
        full_original_content_population_root=population_root,
    )
    assert computation.programme_root != programme_root_for(
        request_root=request.request_root,
        account_root=computation.account.account_root,
        outcome=computation.outcome,
        member_roots=tuple(
            row.member_root
            for row in computation.account.members
            if row.terminal is GenesisMemberTerminal.COMPILED_GENESIS_OCCURRENCE
        ),
        bss_source_set_root=request.bound_bss_source_set_root,
        bss_claim_root=request.bound_bss_claim_root,
        interpretation_observation_root=(
            computation.elaboration.account.interpretation_observation.observation_root
        ),
        bounded_content_bank_root=computation.bounded_plain_section_content_bank.bank_root,
        full_original_content_population_root=None,
    )
    assert check_finland_enactment_genesis(request, computation) == ()
    forged = replace(computation, original_content_membership=None)
    assert (
        EnactmentGenesisCheckViolation.ORIGINAL_CONTENT_MEMBERSHIP_MISMATCH
        in check_finland_enactment_genesis(request, forged)
    )


def test_missing_richer_family_withholds_original_content_population() -> None:
    payload = _richer_original_sections_payload(include_exclusion=False)
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    assert computation.outcome is EnactmentGenesisOutcome.PRODUCED
    assert computation.original_content_membership is None
    assert computation.programme_root is not None
    assert check_finland_enactment_genesis(request, computation) == ()


def test_later_amendment_digest_does_not_supply_original_content_membership() -> None:
    payload = _richer_original_sections_payload(include_exclusion=True)
    digest = content_digest_witness(payload).digest
    bss, raw, revision_id = _closed_bss(
        payload=payload,
        later_amendment_digests=(digest,),
    )
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    assert computation.outcome is EnactmentGenesisOutcome.CONTRADICTED
    assert computation.programme_root is None
    assert computation.original_content_membership is None
    assert (
        admit_original_content_membership(
            request,
            computation.elaboration.account.plain_section_content,
        )
        is None
    )
    assert check_finland_enactment_genesis(request, computation) == ()


def test_whole_work_programme_consumes_checked_original_content_and_placement() -> None:
    """The programme join receives archive 2023/127 text and placement.

    The observation claim stays observation-only. The receipt has no
    full-work checked origin.
    """
    from lawvm.finland.corpus import get_corpus
    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        check_finland_body_fragment_composition,
        compute_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumptionStatus,
    )
    from tests.test_fi_parser_denominator_eligibility import _farchive_available

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping original consumption")

    payload = get_corpus().read_source("2023/127")
    assert payload is not None
    assert "Luonnonhaittakorvausta" in payload.decode("utf-8")
    bss, raw, revision_id = _closed_bss(
        payload=payload,
        revision_id="rev:farchive:2023/127",
    )
    assert raw is payload
    request = _genesis_request(bss, raw, revision_id)
    composition = compute_finland_body_fragment_composition(request)
    received = composition.whole_work_original
    assert received.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert received.work_id == request.work_id == "2023/127"
    assert received.full_work_claim is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    assert (
        composition.observation_genesis.account.full_work_claim
        is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    )
    assert composition.account.checked_finland_base_origin is None
    assert received.full_work_checked_origin is None
    assert [row.section_eid for row in received.sections] == [
        f"sec_{index}" for index in range(1, 10)
    ]
    assert any("Luonnonhaittakorvausta" in row.content_text for row in received.sections)
    assert any(
        "Tämä asetus tulee voimaan" in row.content_text for row in received.sections
    )
    from lawvm.finland.original_enactment_source_completeness.content_families import (
        ExclusionListContribution,
        InlinePreservedParagraphContribution,
        OperativeTableContribution,
        SourceSpanRole,
    )

    by_eid = {row.section_eid: row for row in received.sections}
    assert type(by_eid["sec_1"].contribution) is InlinePreservedParagraphContribution
    assert any(
        span.role is SourceSpanRole.INLINE and span.text
        for span in by_eid["sec_1"].contribution.spans
    )
    assert type(by_eid["sec_5"].contribution) is ExclusionListContribution
    assert by_eid["sec_5"].contribution.items
    assert type(by_eid["sec_6"].contribution) is OperativeTableContribution
    assert by_eid["sec_6"].contribution.cells
    assert type(by_eid["sec_7"].contribution) is OperativeTableContribution
    assert by_eid["sec_7"].contribution.cells
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.finland.exact_source_topology.population import SourceCarrierMarker

    plain_values = {
        row.source_section_occurrence_id: row.section_value
        for row in composition.observation_genesis.elaboration.account.plain_section_content.contributions
    }
    for index in (2, 3, 4, 8, 9):
        plain = by_eid[f"sec_{index}"]
        assert plain.contribution is None
        assert plain.section_value is plain_values[plain.section_occurrence_id]
        assert plain.section_value is not None
        assert plain.section_value.kind is IRNodeKind.SECTION
        assert plain.section_value.label == str(index)
        number, heading = (
            child
            for child in plain.section_value.children
            if child.kind in (IRNodeKind.NUM, IRNodeKind.HEADING)
        )
        assert plain.number_text == number.text
        assert plain.heading_text == heading.text
        assert plain.number_text
        assert plain.heading_text
        assert plain.content_text != plain.heading_text
        assert plain.heading_text in plain.content_text
    for index in (1, 5, 6, 7):
        rich = by_eid[f"sec_{index}"]
        assert rich.section_value is not None
        assert rich.section_value.kind is IRNodeKind.SECTION
        assert rich.section_value.label == str(index)
        assert rich.contribution is not None
        assert rich.number_text == f"{index} §"
        assert rich.heading_text
        assert rich.content_text
    attempt = request.exact_source_topology.account.attempts
    assert len(attempt) == 1
    assert len(attempt[0].role_use_roots) == 3
    occurrences = {row.occurrence_id: row for row in attempt[0].occurrences}
    bodies = [
        row
        for row in attempt[0].occurrences
        if row.carrier_marker is SourceCarrierMarker.PRIMARY_BODY
    ]
    assert len(bodies) == 1
    section_parents = {
        occurrences[row.section_occurrence_id].parent_occurrence_id
        for row in received.sections
    }
    assert len(section_parents) == 1
    wrapper = occurrences[next(iter(section_parents))]
    assert wrapper.local_name == "hcontainer"
    assert wrapper.parent_occurrence_id == bodies[0].occurrence_id
    source_section_ids = [
        child_id
        for child_id in wrapper.ordered_child_ids
        if occurrences[child_id].local_name == "section"
    ]
    assert [row.section_occurrence_id for row in received.sections] == source_section_ids
    assert [row.source_order for row in received.sections] == list(range(len(source_section_ids)))
    assert all(
        row.placement_parent_occurrence_id == bodies[0].occurrence_id
        and row.placement_parent_occurrence_id != wrapper.occurrence_id
        and row.placement_parent_occurrence_id != row.section_occurrence_id
        and row.placement_parent_occurrence_id is not None
        and revision_id in row.placement_parent_occurrence_id
        and row.content_text
        and row.content_root
        for row in received.sections
    )
    assert FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH not in (
        check_finland_body_fragment_composition(request, composition)
    )
    # Short revision does not close the source-construction programme. The
    # checked surface date remains a retained fact on the unclosed view;
    # it does not attach a readiness citation or an effective state.
    closure = composition.source_owned_closure
    assert closure.closed is False
    assert [(row.section_eid, row.calendar_date) for row in closure.fixed_dates] == [("sec_9", "2023-01-31")]
    from lawvm.finland.regulated_action_validity import RETAINED_REGULATED_ACTION_CONDITION

    assert [(row.section_eid, row.retained_classification, row.calendar_date) for row in closure.represented_conditions] == [
        ("sec_1", RETAINED_REGULATED_ACTION_CONDITION, None)
    ]
    assert closure.claims_effective_state is False
    assert closure.checked_finland_base_origin is None
    assert closure.value_query_withheld is True
    assert received.checked_programme is None


def test_receiver_keeps_source_order_when_eid_order_differs() -> None:
    """Legal order is the source child order. eId order and role count are not.

    sec_2 is the first source child and sec_1 is the second. Three roles share
    that one revision, so the receipt has two sections, not six. A later
    selected revision is not pulled forward by its revision id or by eId.
    """

    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.finland.base_source_set.roles import BaseSourceRole
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumptionStatus,
        consume_whole_work_original,
    )
    from lawvm.finland.exact_source_topology.population import SourceCarrierMarker

    payload = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        '<section eId="sec_2"><num>2 §</num><heading>Jälki</heading>'
        '<subsection eId="sec_2__subsec_1"><content><p>myöhempi tunnus</p></content>'
        "</subsection></section>"
        '<section eId="sec_1"><num>1 §</num><heading>Alku</heading>'
        '<subsection eId="sec_1__subsec_1"><content><p>aiempi tunnus</p></content>'
        "</subsection></section>"
        "</hcontainer>"
    )
    bss, raw, revision_id = _closed_bss(payload=payload, revision_id="rev:z-source")
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    received = consume_whole_work_original(computation)
    assert received.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert received.full_work_claim is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    assert received.full_work_checked_origin is None
    assert computation.account.full_work_claim is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    attempt = request.exact_source_topology.account.attempts
    assert len(attempt) == 1
    assert len(attempt[0].role_use_roots) == 3
    assert [row.section_eid for row in received.sections] == ["sec_2", "sec_1"]
    assert [row.section_eid for row in received.sections] != ["sec_1", "sec_2"]
    assert [row.source_order for row in received.sections] == [0, 1]
    assert [row.number_text for row in received.sections] == ["2 §", "1 §"]
    assert [row.heading_text for row in received.sections] == ["Jälki", "Alku"]
    first, second = received.sections
    assert first.contribution is None and second.contribution is None
    assert first.section_value is not None and second.section_value is not None
    assert first.section_value.kind is IRNodeKind.SECTION
    assert first.section_value.label == "2"
    assert first.section_value.children[-1].children[0].text == "myöhempi tunnus"
    assert second.section_value.children[-1].children[0].text == "aiempi tunnus"
    assert first.content_text == "2 § Jälki myöhempi tunnus"
    assert first.content_text != first.section_value.children[-1].children[0].text
    plain = {
        row.source_section_occurrence_id: row.section_value
        for row in computation.elaboration.account.plain_section_content.contributions
    }
    assert first.section_value == plain[first.section_occurrence_id]
    assert second.section_value == plain[second.section_occurrence_id]
    occurrences = {row.occurrence_id: row for row in attempt[0].occurrences}
    body = next(
        row
        for row in attempt[0].occurrences
        if row.carrier_marker is SourceCarrierMarker.PRIMARY_BODY
    )
    wrapper = next(
        occurrences[child_id]
        for child_id in body.ordered_child_ids
        if occurrences[child_id].local_name == "hcontainer"
    )
    assert [row.placement_parent_occurrence_id for row in received.sections] == [
        body.occurrence_id,
        body.occurrence_id,
    ]
    assert wrapper.occurrence_id != body.occurrence_id
    assert all(
        row.placement_parent_occurrence_id != wrapper.occurrence_id
        for row in received.sections
    )

    annex = _numbered_section_act("sec_3", "3", "liite")
    _request, later_revision = _genesis_from_role_offers(
        tuple(
            (role, "rev:z-body", payload) for role in (
                BaseSourceRole.METADATA_EXPRESSION,
                BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
                BaseSourceRole.BODY_TEXT_EXPRESSION,
            )
        )
        + ((BaseSourceRole.ATTACHMENT_SOURCE, "rev:a-annex", annex),)
    )
    placed = consume_whole_work_original(later_revision)
    assert placed.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert [row.section_eid for row in placed.sections] == ["sec_2", "sec_1", "sec_3"]
    assert [row.revision_id for row in placed.sections] == [
        "rev:z-body",
        "rev:z-body",
        "rev:a-annex",
    ]
    assert [row.source_order for row in placed.sections] == [0, 1, 0]
    assert len(placed.sections) == 3


def test_owned_bytes_join_leaves_source_horizon_unresolved_without_a_matching_digest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Owned bytes are not original-enactment selection without a produced selection.

    Sections stay consumed when the horizon is unresolved. The original-enactment
    selector names the horizon when its one revision digest equals these bytes.
    A bare digest is not an argument. A different selected digest, an ambiguous
    universe, and the pinned universe on another work stay unresolved. An
    incomplete original stays withheld. The receipt does not mint a checked origin.
    """

    import inspect

    import lawvm.finland.base_source_set as base_source_set
    from lawvm.finland.base_source_set import BaseSourceHorizon
    from lawvm.finland.corpus import get_corpus
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumptionStatus,
        WholeWorkOriginalWithholdReason,
        compose_owned_whole_work_original,
    )
    from lawvm.finland.original_enactment_source_completeness.pins import (
        ORIGINAL_ENACTMENT_DIGEST,
        ORIGINAL_ENACTMENT_REVISION_ID,
    )
    from lawvm.finland.original_enactment_source_completeness.requirement import (
        fi_original_enactment_source_w3a_primary_v0,
        original_enactment_requirements_for_work,
    )
    from lawvm.finland.original_enactment_source_completeness.universe import (
        OriginalEnactmentUniverse,
        OriginalEnactmentUniverseMember,
        observed_original_enactment_universe,
        original_enactment_universe,
    )
    from tests.test_fi_parser_denominator_eligibility import _farchive_available

    assert (
        inspect.signature(base_source_set.make_base_source_set_request)
        .parameters["source_horizon"]
        .default
        is BaseSourceHorizon.ORIGINAL_ENACTMENT
    )
    recorded: list[base_source_set.FinlandBaseSourceSetComputation] = []
    real_compute = base_source_set.compute_finland_base_source_set

    def _record_base_source_set(request):
        computation = real_compute(request)
        recorded.append(computation)
        return computation

    monkeypatch.setattr(
        base_source_set,
        "compute_finland_base_source_set",
        _record_base_source_set,
    )

    def _universe(work_id: str, *digests: str) -> OriginalEnactmentUniverse:
        members = tuple(
            OriginalEnactmentUniverseMember(
                work_id=work_id,
                revision_id=f"rev:candidate:{work_id}:{index}",
                content_digest=digest,
                expression_language="fi",
                locator_witness=f"witness://{work_id}/{index}",
            )
            for index, digest in enumerate(digests)
        )
        return observed_original_enactment_universe(
            original_enactment_requirements_for_work(work_id),
            members,
        )

    def _join(
        work_id: str,
        payload: bytes,
        source_universe: OriginalEnactmentUniverse | None = None,
    ):
        recorded.clear()
        received = compose_owned_whole_work_original(
            work_id=work_id,
            payload=payload,
            source_universe=source_universe,
        )
        assert len(recorded) == 1
        return received, recorded[0]

    def _assert_unminted(received, account_digest: str, *, selected: bool) -> None:
        computation = recorded[0]
        account = computation.account
        assert received.full_work_claim is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
        assert received.full_work_checked_origin is None
        digests = {
            row.content_digest
            for row in account.role_rows
            if row.content_digest is not None
        }
        assert digests == {account_digest}
        if selected:
            assert {
                use.content_digest for use in computation.request.selected_uses
            } == {account_digest}
            assert computation.request.unresolved_owned_digest is None
        else:
            assert computation.request.selected_uses == ()
            assert computation.request.unresolved_owned_digest == account_digest
            assert any(
                row.terminal is base_source_set.BaseSourceRoleTerminal.UNRESOLVED_OWNED
                for row in account.role_rows
            )
        assert account.source_horizon is computation.request.source_horizon

    payload = _numbered_section_act("sec_1", "1", "Sama teksti.")
    payload_digest = content_digest_witness(payload).digest
    foreign = "foreign-digest"
    assert foreign != payload_digest
    section_texts: dict[str, tuple[str, ...]] = {}
    for work_id in ("2023/127", "2010/373"):
        received, computation = _join(work_id, payload)
        assert received.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
        assert received.work_id == work_id
        assert [row.section_eid for row in received.sections] == ["sec_1"]
        assert received.sections[0].content_text
        assert computation.account.source_horizon is BaseSourceHorizon.UNRESOLVED
        _assert_unminted(received, payload_digest, selected=False)
        section_texts[work_id] = tuple(row.content_text for row in received.sections)

    matched, matched_computation = _join(
        "2023/127",
        payload,
        _universe("2023/127", payload_digest),
    )
    assert matched.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert matched_computation.account.source_horizon is (
        BaseSourceHorizon.ORIGINAL_ENACTMENT
    )
    assert tuple(row.content_text for row in matched.sections) == section_texts["2023/127"]
    assert [row.section_eid for row in matched.sections] == ["sec_1"]
    assert {
        use.revision_id for use in matched_computation.request.selected_uses
    } == {"rev:candidate:2023/127:0"}
    _assert_unminted(matched, payload_digest, selected=True)

    other_work, other_work_computation = _join(
        "2010/373",
        payload,
        _universe("2010/373", payload_digest),
    )
    assert other_work.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert other_work_computation.account.source_horizon is (
        BaseSourceHorizon.ORIGINAL_ENACTMENT
    )
    assert tuple(row.content_text for row in other_work.sections) == (
        section_texts["2010/373"]
    )
    _assert_unminted(other_work, payload_digest, selected=True)

    mismatched, mismatched_computation = _join(
        "2023/127",
        payload,
        _universe("2023/127", foreign),
    )
    assert mismatched.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert mismatched_computation.account.source_horizon is BaseSourceHorizon.UNRESOLVED
    assert tuple(row.content_text for row in mismatched.sections) == (
        section_texts["2023/127"]
    )
    assert foreign not in {
        row.content_digest
        for row in mismatched_computation.account.role_rows
    }
    assert all(
        binding.expected_digest == payload_digest
        and binding.observed_digest == payload_digest
        for binding in mismatched_computation.request.read_bindings
    )
    _assert_unminted(mismatched, payload_digest, selected=False)

    ambiguous, ambiguous_computation = _join(
        "2010/373",
        payload,
        _universe("2010/373", payload_digest, foreign),
    )
    assert ambiguous.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert ambiguous_computation.account.source_horizon is BaseSourceHorizon.UNRESOLVED
    assert tuple(row.content_text for row in ambiguous.sections) == (
        section_texts["2010/373"]
    )
    _assert_unminted(ambiguous, payload_digest, selected=False)

    pinned = original_enactment_universe(fi_original_enactment_source_w3a_primary_v0())
    pinned_on_other, pinned_on_other_computation = _join("2010/373", payload, pinned)
    assert pinned_on_other.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert pinned_on_other_computation.account.source_horizon is (
        BaseSourceHorizon.UNRESOLVED
    )
    _assert_unminted(pinned_on_other, payload_digest, selected=False)

    incomplete = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        '<section eId="sec_1"><num>1 §</num><heading>Tyhjä</heading></section>'
        '<section eId="sec_6"><num>6 §</num><heading>Määrä</heading>'
        '<subsection eId="sec_6__subsec_1"><content>'
        "<p>johtolause</p><table><tr><td><p>a</p></td><td><p>b</p></td></tr></table>"
        "</content></subsection></section>"
        "</hcontainer>"
    )
    withheld, withheld_computation = _join("2023/127", incomplete)
    assert withheld.consumption_status is WholeWorkOriginalConsumptionStatus.WITHHELD
    assert withheld.withhold_reason is (
        WholeWorkOriginalWithholdReason.MISSING_REQUIRED_CONTRIBUTION
    )
    assert withheld.sections == ()
    assert withheld_computation.account.source_horizon is BaseSourceHorizon.UNRESOLVED
    _assert_unminted(withheld, content_digest_witness(incomplete).digest, selected=False)

    if not _farchive_available():
        return
    corpus = get_corpus()
    for work_id, marker, section_count in (
        ("2023/127", "Luonnonhaittakorvausta", 9),
        ("2010/373", "Tuomioistuimen on ilmoitettava", 5),
    ):
        archive_payload = corpus.read_source(work_id)
        assert archive_payload is not None
        assert marker in archive_payload.decode("utf-8")
        archive_received, archive_computation = _join(work_id, archive_payload)
        assert archive_received.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
        assert archive_received.work_id == work_id
        assert [row.section_eid for row in archive_received.sections] == [
            f"sec_{index}" for index in range(1, section_count + 1)
        ]
        assert any(marker in row.content_text for row in archive_received.sections)
        assert archive_computation.account.source_horizon is (
            BaseSourceHorizon.UNRESOLVED
        )
        _assert_unminted(
            archive_received,
            content_digest_witness(archive_payload).digest,
            selected=False,
        )
    pinned = original_enactment_universe(fi_original_enactment_source_w3a_primary_v0())
    archive_2023 = corpus.read_source("2023/127")
    archive_2010 = corpus.read_source("2010/373")
    assert archive_2023 is not None and archive_2010 is not None
    assert content_digest_witness(archive_2023).digest == ORIGINAL_ENACTMENT_DIGEST
    pinned_received, pinned_computation = _join("2023/127", archive_2023, pinned)
    assert pinned_received.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert len(pinned_received.sections) == 9
    assert pinned_computation.account.source_horizon is (
        BaseSourceHorizon.ORIGINAL_ENACTMENT
    )
    assert {
        use.revision_id for use in pinned_computation.request.selected_uses
    } == {ORIGINAL_ENACTMENT_REVISION_ID}
    _assert_unminted(
        pinned_received,
        ORIGINAL_ENACTMENT_DIGEST,
        selected=True,
    )
    held, held_computation = _join("2010/373", archive_2010, pinned)
    assert held.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert len(held.sections) == 5
    assert held_computation.account.source_horizon is BaseSourceHorizon.UNRESOLVED
    _assert_unminted(
        held,
        content_digest_witness(archive_2010).digest,
        selected=False,
    )
    own_digest = content_digest_witness(archive_2010).digest
    own_received, own_computation = _join(
        "2010/373",
        archive_2010,
        _universe("2010/373", own_digest),
    )
    assert own_received.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert len(own_received.sections) == 5
    assert own_computation.account.source_horizon is (
        BaseSourceHorizon.ORIGINAL_ENACTMENT
    )
    _assert_unminted(own_received, own_digest, selected=True)


def test_whole_work_programme_withholds_a_missing_required_contribution() -> None:
    from lawvm.finland.enactment_genesis import compute_finland_body_fragment_composition
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumptionStatus,
        WholeWorkOriginalWithholdReason,
    )

    payload = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        '<section eId="sec_1"><num>1 §</num><heading>Tyhjä</heading></section>'
        '<section eId="sec_6"><num>6 §</num><heading>Määrä</heading>'
        '<subsection eId="sec_6__subsec_1"><content>'
        "<p>johtolause</p><table><tr><td><p>a</p></td><td><p>b</p></td></tr></table>"
        "</content></subsection></section>"
        "</hcontainer>"
    )
    bss, raw, revision_id = _closed_bss(payload=payload)
    request = _genesis_request(bss, raw, revision_id)
    composition = compute_finland_body_fragment_composition(request)
    received = composition.whole_work_original
    assert received.consumption_status is WholeWorkOriginalConsumptionStatus.WITHHELD
    assert received.withhold_reason is (
        WholeWorkOriginalWithholdReason.MISSING_REQUIRED_CONTRIBUTION
    )
    assert received.sections == ()
    assert (
        composition.observation_genesis.account.full_work_claim
        is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    )


def _operative_table_section(eid: str, heading: str, content: str) -> str:
    return (
        f'<section eId="{eid}"><num>1 §</num><heading>{heading}</heading>'
        f'<subsection eId="{eid}__subsec_1"><content>{content}</content></subsection>'
        "</section>"
    )


def _consume_owned_original(payload: bytes):
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        consume_whole_work_original,
    )

    bss, raw, revision_id = _closed_bss(payload=payload, work_id="1999/1")
    request = _genesis_request(bss, raw, revision_id)
    computation = compute_finland_enactment_genesis(request)
    return consume_whole_work_original(computation)


def test_operative_table_reading_witness_follows_content_child_order() -> None:
    """Prose, table, prose stays in that order through the planner copy.

    Leading prose and a table with no prose stay consumed. An original
    that still lacks a required contribution stays withheld. The checked
    table, including an internal nonbreaking space, is the contribution
    the projection copies.
    """

    from lawvm.finland.actual_enacted_fixed_date_plan import (
        FinlandPlanComputationStatus,
    )
    from lawvm.finland.effective_time_programme_consumption import (
        EffectiveTimeProgrammeStatus,
        EffectiveTimeProgrammeWithholdReason,
        ProgrammeHistoryProjection,
        assemble_effective_time_programme_consumption,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumptionStatus,
        WholeWorkOriginalWithholdReason,
    )
    from lawvm.finland.original_enactment_source_completeness.content_families import (
        OperativeTableContribution,
    )
    from tests.test_fi_actual_enacted_fixed_date_plan import _excluded_programme_plan

    nbsp = "\u00a0"
    source_order = f"ennen\nsolu{nbsp}sisä\ntoka\njälkeen"
    prose_then_cells = f"ennen\njälkeen\nsolu{nbsp}sisä\ntoka"
    payloads = {
        "around": _akn_act(
            '<hcontainer name="statuteProvisionsWrapper">'
            + _operative_table_section(
                "sec_1",
                "Järjestys",
                "<p>ennen</p><table><tr>"
                f"<td><p>solu{nbsp}sisä</p></td><td><p>toka</p></td>"
                "</tr></table><p>jälkeen</p>",
            )
            + "</hcontainer>"
        ),
        "leading": _akn_act(
            '<hcontainer name="statuteProvisionsWrapper">'
            + _operative_table_section(
                "sec_1",
                "Alku",
                "<p>johtolause</p><table><tr><td><p>a</p></td></tr></table>",
            )
            + "</hcontainer>"
        ),
        "table": _akn_act(
            '<hcontainer name="statuteProvisionsWrapper">'
            + _operative_table_section(
                "sec_1",
                "Taulu",
                "<table><tr><td><p>ainoastaan</p></td><td><p>toinen</p></td></tr></table>",
            )
            + "</hcontainer>"
        ),
    }
    expected = {
        "around": source_order,
        "leading": "johtolause\na",
        "table": "ainoastaan\ntoinen",
    }
    _programme, produced, history, _assemble = _excluded_programme_plan()
    for name, payload in payloads.items():
        received = _consume_owned_original(payload)
        assert received.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
        assert received.full_work_claim is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
        assert received.full_work_checked_origin is None
        assert [row.section_eid for row in received.sections] == ["sec_1"]
        section = received.sections[0]
        assert section.content_text == expected[name]
        assert section.content_text != prose_then_cells
        contribution = section.contribution
        assert type(contribution) is OperativeTableContribution
        assert contribution.cells
        assert all(cell.cell_occurrence_id for cell in contribution.cells)
        assert all(cell.row_occurrence_id for cell in contribution.cells)
        assert len({cell.row_occurrence_id for cell in contribution.cells}) == (
            contribution.row_count
        )
        if name == "leading":
            assert [sibling.order for sibling in contribution.prose_siblings] == [0]
            assert [sibling.raw_text for sibling in contribution.prose_siblings] == [
                "johtolause"
            ]
        if name == "table":
            assert contribution.prose_siblings == ()
            assert [cell.raw_text for cell in contribution.cells] == [
                "ainoastaan",
                "toinen",
            ]
        planned = assemble_effective_time_programme_consumption(
            programme=received,
            plan_result=produced,
            history_account=history,
        )
        assert planned is not None
        assert planned.programme_status is EffectiveTimeProgrammeStatus.CONSUMED
        projection = planned.history_projection
        assert type(projection) is ProgrammeHistoryProjection
        assert projection.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
        assert projection.base_origin is FinlandPlanComputationStatus.NOT_COMPUTED
        assert projection.sections[0].content_text == expected[name]
        assert projection.sections[0].content_root == section.content_root
        assert projection.sections[0].contribution is contribution

    around = _consume_owned_original(payloads["around"]).sections[0]
    around_table = around.contribution
    assert type(around_table) is OperativeTableContribution
    assert [sibling.order for sibling in around_table.prose_siblings] == [0, 2]
    assert [sibling.raw_text for sibling in around_table.prose_siblings] == [
        "ennen",
        "jälkeen",
    ]
    assert [(cell.row_index, cell.col_index, cell.raw_text) for cell in around_table.cells] == [
        (0, 0, f"solu{nbsp}sisä"),
        (0, 1, "toka"),
    ]
    assert nbsp in around.content_text
    assert "solu sisä" not in around.content_text

    incomplete = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        '<section eId="sec_1"><num>1 §</num><heading>Tyhjä</heading></section>'
        + _operative_table_section(
            "sec_2",
            "Taulu",
            "<p>ennen</p><table><tr><td><p>a</p></td></tr></table><p>jälkeen</p>",
        )
        + "</hcontainer>"
    )
    withheld = _consume_owned_original(incomplete)
    assert withheld.consumption_status is WholeWorkOriginalConsumptionStatus.WITHHELD
    assert withheld.withhold_reason is (
        WholeWorkOriginalWithholdReason.MISSING_REQUIRED_CONTRIBUTION
    )
    assert withheld.sections == ()
    assert withheld.full_work_claim is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    planned_withheld = assemble_effective_time_programme_consumption(
        programme=withheld,
        plan_result=produced,
        history_account=history,
    )
    assert planned_withheld is not None
    assert planned_withheld.programme_status is EffectiveTimeProgrammeStatus.WITHHELD
    assert planned_withheld.withhold_reason is (
        EffectiveTimeProgrammeWithholdReason.PROGRAMME_WITHHELD
    )
    assert planned_withheld.history_projection is None


def test_table_header_and_data_cells_keep_distinct_section_roots() -> None:
    """A th table and a td table with the same text are different content.

    The section content root is fi.whole_work_original.section_content.v3.
    The frame, source order, and cell local name are part of that root.
    Dropping the frame or the cell local name changes it. The reading
    witness stays the same text and is not the only stored meaning.
    """

    from lawvm.finland.actual_enacted_fixed_date_plan import (
        FinlandPlanComputationStatus,
    )
    from lawvm.finland.effective_time_programme_consumption import (
        EffectiveTimeProgrammeStatus,
        ProgrammeHistoryProjection,
        assemble_effective_time_programme_consumption,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumptionStatus,
    )
    from lawvm.finland.original_enactment_source_completeness.content_families import (
        OperativeTableContribution,
    )
    from lawvm.substrate.roots import leaf_hash
    from tests.test_fi_actual_enacted_fixed_date_plan import _excluded_programme_plan

    domain = "fi.whole_work_original.section_content.v3"
    text = "nimi"
    payloads = {
        "th": _akn_act(
            '<hcontainer name="statuteProvisionsWrapper">'
            + _operative_table_section(
                "sec_1",
                "Otsikko",
                f"<table><tr><th><p>{text}</p></th></tr></table>",
            )
            + "</hcontainer>"
        ),
        "td": _akn_act(
            '<hcontainer name="statuteProvisionsWrapper">'
            + _operative_table_section(
                "sec_1",
                "Otsikko",
                f"<table><tr><td><p>{text}</p></td></tr></table>",
            )
            + "</hcontainer>"
        ),
    }
    _programme, produced, history, _assemble = _excluded_programme_plan()
    received_by_role = {}
    projections = {}
    for role, payload in payloads.items():
        received = _consume_owned_original(payload)
        assert received.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
        assert received.full_work_claim is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
        assert received.full_work_checked_origin is None
        assert [row.section_eid for row in received.sections] == ["sec_1"]
        section = received.sections[0]
        contribution = section.contribution
        assert type(contribution) is OperativeTableContribution
        assert [cell.local_name for cell in contribution.cells] == [role]
        assert [cell.raw_text for cell in contribution.cells] == [text]
        assert section.content_text == text
        assert section.section_value is None
        assert section.number_text == "1 §"
        assert section.heading_text == "Otsikko"
        assert section.source_order == 0
        assert section.heading_text not in section.content_text
        expected = leaf_hash(
            domain,
            {
                "revision_id": section.revision_id,
                "section_eid": section.section_eid,
                "section_occurrence_id": section.section_occurrence_id,
                "placement_parent_occurrence_id": section.placement_parent_occurrence_id,
                "source_order": 0,
                "family_id": section.family_id,
                "number_text": "1 §",
                "heading_text": "Otsikko",
                "plain_section_root": None,
                "content_text": text,
                "contribution": {
                    "kind": "table",
                    "table_occurrence_id": contribution.table_occurrence_id,
                    "prose": [
                        [sibling.order, sibling.raw_text]
                        for sibling in contribution.prose_siblings
                    ],
                    "cells": [
                        [cell.row_index, cell.col_index, cell.local_name, cell.raw_text]
                        for cell in contribution.cells
                    ],
                },
            },
        )
        dropped_role = leaf_hash(
            domain,
            {
                "revision_id": section.revision_id,
                "section_eid": section.section_eid,
                "section_occurrence_id": section.section_occurrence_id,
                "placement_parent_occurrence_id": section.placement_parent_occurrence_id,
                "source_order": 0,
                "family_id": section.family_id,
                "number_text": "1 §",
                "heading_text": "Otsikko",
                "plain_section_root": None,
                "content_text": text,
                "contribution": {
                    "kind": "table",
                    "table_occurrence_id": contribution.table_occurrence_id,
                    "prose": [
                        [sibling.order, sibling.raw_text]
                        for sibling in contribution.prose_siblings
                    ],
                    "cells": [
                        [cell.row_index, cell.col_index, cell.raw_text]
                        for cell in contribution.cells
                    ],
                },
            },
        )
        dropped_frame = leaf_hash(
            "fi.whole_work_original.section_content.v2",
            {
                "revision_id": section.revision_id,
                "section_eid": section.section_eid,
                "section_occurrence_id": section.section_occurrence_id,
                "placement_parent_occurrence_id": section.placement_parent_occurrence_id,
                "family_id": section.family_id,
                "content_text": text,
                "contribution": {
                    "kind": "table",
                    "table_occurrence_id": contribution.table_occurrence_id,
                    "prose": [
                        [sibling.order, sibling.raw_text]
                        for sibling in contribution.prose_siblings
                    ],
                    "cells": [
                        [cell.row_index, cell.col_index, cell.local_name, cell.raw_text]
                        for cell in contribution.cells
                    ],
                },
            },
        )
        assert section.content_root == expected
        assert section.content_root != dropped_role
        assert section.content_root != dropped_frame
        assert section.content_root != leaf_hash(
            "fi.whole_work_original.section_content.v1",
            {
                "revision_id": section.revision_id,
                "section_eid": section.section_eid,
                "section_occurrence_id": section.section_occurrence_id,
                "placement_parent_occurrence_id": section.placement_parent_occurrence_id,
                "family_id": section.family_id,
                "content_text": section.content_text,
                "contribution": {
                    "kind": "table",
                    "table_occurrence_id": contribution.table_occurrence_id,
                    "prose": [
                        [sibling.order, sibling.raw_text]
                        for sibling in contribution.prose_siblings
                    ],
                    "cells": [
                        [cell.row_index, cell.col_index, cell.local_name, cell.raw_text]
                        for cell in contribution.cells
                    ],
                },
            },
        )
        planned = assemble_effective_time_programme_consumption(
            programme=received,
            plan_result=produced,
            history_account=history,
        )
        assert planned is not None
        assert planned.programme_status is EffectiveTimeProgrammeStatus.CONSUMED
        projection = planned.history_projection
        assert type(projection) is ProgrammeHistoryProjection
        assert projection.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
        assert projection.base_origin is FinlandPlanComputationStatus.NOT_COMPUTED
        assert projection.sections[0].content_text == section.content_text
        assert projection.sections[0].content_root == section.content_root
        assert projection.sections[0].contribution is contribution
        received_by_role[role] = section
        projections[role] = projection

    header = received_by_role["th"]
    data = received_by_role["td"]
    assert header.content_text == data.content_text
    assert header.content_root != data.content_root
    assert projections["th"].projection_root != projections["td"].projection_root
    assert projections["th"].sections[0].content_text == projections["td"].sections[0].content_text


def test_whole_work_programme_withholds_substituted_later_amendment_bytes() -> None:
    from lawvm.finland.enactment_genesis import compute_finland_body_fragment_composition
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumptionStatus,
        WholeWorkOriginalWithholdReason,
    )

    payload = _richer_original_sections_payload(include_exclusion=True)
    digest = content_digest_witness(payload).digest
    bss, raw, revision_id = _closed_bss(
        payload=payload,
        later_amendment_digests=(digest,),
    )
    request = _genesis_request(bss, raw, revision_id)
    composition = compute_finland_body_fragment_composition(request)
    received = composition.whole_work_original
    assert composition.observation_genesis.outcome is EnactmentGenesisOutcome.CONTRADICTED
    assert received.consumption_status is WholeWorkOriginalConsumptionStatus.WITHHELD
    assert received.withhold_reason is WholeWorkOriginalWithholdReason.OUTCOME_NOT_PRODUCED
    assert received.sections == ()
    assert composition.source_owned_closure.closed is False
    assert composition.source_owned_closure.represented_conditions == ()
    assert composition.source_owned_closure.claims_effective_state is False
    assert received.checked_programme is None


def test_whole_work_programme_accepts_a_source_that_lacks_one_family() -> None:
    """A source with only an inline section is complete for its own population."""
    from lawvm.finland.enactment_genesis import compute_finland_body_fragment_composition
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumptionStatus,
    )

    payload = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        '<section eId="sec_1"><num>1 §</num><heading>Alku</heading>'
        '<subsection eId="sec_1__subsec_1"><content>'
        "<p>ennen <i>termi</i> jälkeen</p>"
        "</content></subsection></section>"
        "</hcontainer>"
    )
    bss, raw, revision_id = _closed_bss(payload=payload, work_id="1999/1")
    request = _genesis_request(bss, raw, revision_id)
    composition = compute_finland_body_fragment_composition(request)
    assert composition.observation_genesis.original_content_membership is None
    received = composition.whole_work_original
    assert received.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert received.work_id == "1999/1"
    assert [row.section_eid for row in received.sections] == ["sec_1"]
    assert "termi" in received.sections[0].content_text
    from lawvm.finland.original_enactment_source_completeness.content_families import (
        InlinePreservedParagraphContribution,
        SourceSpanRole,
    )

    contribution = received.sections[0].contribution
    assert type(contribution) is InlinePreservedParagraphContribution
    assert "".join(span.text for span in contribution.spans) == received.sections[0].content_text
    assert [span.text for span in contribution.spans if span.role is SourceSpanRole.INLINE] == [
        "termi"
    ]


def test_same_joined_inline_text_keeps_distinct_span_roots() -> None:
    """Two inline splits of one string remain different contributions."""
    from lawvm.finland.enactment_genesis import compute_finland_body_fragment_composition
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumptionStatus,
    )
    from lawvm.finland.original_enactment_source_completeness.content_families import (
        InlinePreservedParagraphContribution,
        SourceSpanRole,
    )

    def _received(paragraph: str, work_id: str):
        payload = _akn_act(
            '<hcontainer name="statuteProvisionsWrapper">'
            '<section eId="sec_1"><num>1 §</num><heading>Alku</heading>'
            '<subsection eId="sec_1__subsec_1"><content>'
            f"<p>{paragraph}</p>"
            "</content></subsection></section>"
            "</hcontainer>"
        )
        bss, raw, revision_id = _closed_bss(payload=payload, work_id=work_id)
        request = _genesis_request(bss, raw, revision_id)
        received = compute_finland_body_fragment_composition(request).whole_work_original
        assert received.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
        return received.sections[0]

    first = _received("ennen <i>termi</i> jälkeen", "1999/1")
    second = _received("ennen termi <i>jälkeen</i>", "1999/2")
    assert type(first.contribution) is InlinePreservedParagraphContribution
    assert type(second.contribution) is InlinePreservedParagraphContribution
    assert first.content_text == second.content_text == "ennen termi jälkeen"
    assert first.content_root != second.content_root
    assert [span.text for span in first.contribution.spans if span.role is SourceSpanRole.INLINE] == [
        "termi"
    ]
    assert [span.text for span in second.contribution.spans if span.role is SourceSpanRole.INLINE] == [
        "jälkeen"
    ]


def _occurrence_with_root(row):
    return replace(
        row,
        occurrence_root=occurrence_root_for(
            **{
                field.name: getattr(row, field.name)
                for field in fields(row)
                if field.name != "occurrence_root"
            }
        ),
    )


def _legal_rows_for_occurrences(rows):
    contributors: dict = {}
    for row in rows:
        if row.terminal is SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE:
            contributors.setdefault(row.compartment, []).append(row.occurrence_id)
    return tuple(
        LegalContentContributionRow(
            compartment=compartment,
            contributor_occurrence_ids=tuple(ids),
            contribution_root=contribution_root_for(
                compartment=compartment,
                contributor_occurrence_ids=tuple(ids),
            ),
        )
        for compartment, ids in sorted(
            contributors.items(), key=lambda item: str(item[0])
        )
    )


def _members_and_crosswalk_for_occurrences(rows):
    """Compiled members only for emitted rows; one crosswalk edge per occurrence."""
    from lawvm.finland.enactment_genesis.account import (
        GenesisMemberRow,
        GenesisMemberTerminal,
        SourceToGenesisCrosswalkRow,
    )

    members = []
    for row in rows:
        if row.terminal is not SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE:
            continue
        if (
            row.content_digest is None
            or row.revision_id is None
            or row.selected_use_root is None
        ):
            raise AssertionError("emitted occurrence missing selected-use payload")
        member_id = f"member:{row.occurrence_id}"
        terminal = GenesisMemberTerminal.COMPILED_GENESIS_OCCURRENCE
        members.append(
            GenesisMemberRow(
                member_id=member_id,
                occurrence_id=row.occurrence_id,
                role=row.role,
                compartment=row.compartment,
                content_digest=row.content_digest,
                revision_id=row.revision_id,
                selected_use_root=row.selected_use_root,
                terminal=terminal,
                render_equality_key=row.content_digest,
                member_root=member_root_for(
                    member_id=member_id,
                    occurrence_id=row.occurrence_id,
                    role=row.role,
                    compartment=row.compartment,
                    content_digest=row.content_digest,
                    revision_id=row.revision_id,
                    selected_use_root=row.selected_use_root,
                    terminal=terminal,
                    render_equality_key=row.content_digest,
                ),
            )
        )
    member_ids = {member.occurrence_id: member.member_id for member in members}
    crosswalk = tuple(
        SourceToGenesisCrosswalkRow(
            source_occurrence_id=row.occurrence_id,
            genesis_member_id=member_ids.get(row.occurrence_id),
            terminal=row.terminal,
            crosswalk_root=crosswalk_root_for(
                source_occurrence_id=row.occurrence_id,
                genesis_member_id=member_ids.get(row.occurrence_id),
                terminal=row.terminal,
            ),
        )
        for row in rows
    )
    return tuple(members), crosswalk


def _request_for_members(base_request, members):
    return make_enactment_genesis_request(
        tip_pin=base_request.tip_pin,
        base_source_set=base_request.base_source_set,
        exact_source_topology=base_request.exact_source_topology,
        predecessor_observations=_matching_predecessors(members),
        exact_negative_absence_rule_ids=base_request.exact_negative_absence_rule_ids,
        allow_collapse_rule_ids=base_request.allow_collapse_rule_ids,
        profile_id=base_request.profile_id,
        interpretation_observation_policy_id=(
            base_request.interpretation_observation_policy_id
        ),
        plain_direct_section_content_profile_id=(
            base_request.plain_direct_section_content_profile_id
        ),
        revision_syntax_bindings=base_request.revision_syntax_bindings,
    )


def _seal_internally_consistent_occurrence_ledger(computation, rows):
    """Reseal counts, members, crosswalk, and predecessors for ``rows``.

    The frozen base-source-set role rows stay on the request. Dependent
    member counts follow the mutated ledger, so a population miss is not an
    incidental count mismatch.
    """
    from lawvm.finland.enactment_genesis.account import (
        GenesisMemberTerminal,
        PredecessorDeltaClass,
    )
    from lawvm.finland.enactment_genesis.compare import classify_predecessor_deltas

    members, crosswalk = _members_and_crosswalk_for_occurrences(rows)
    request = _request_for_members(computation.request, members)
    bound = replace(
        computation,
        request=request,
        elaboration=replace(computation.elaboration, request=request),
    )

    def _count(terminal: SourceOccurrenceTerminal) -> int:
        return sum(1 for row in rows if row.terminal is terminal)

    resealed = _rehash_elaboration(
        bound,
        source_occurrence_rows=tuple(rows),
        legal_content_rows=_legal_rows_for_occurrences(rows),
        declared_occurrence_count=len(rows),
        emitted_legal_count=_count(SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE),
        collapsed_count=_count(
            SourceOccurrenceTerminal.COLLAPSED_INTO_LEGAL_OCCURRENCE
        ),
        evidence_only_count=_count(
            SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
        ),
        publication_only_count=_count(
            SourceOccurrenceTerminal.PUBLICATION_ONLY_SOURCE_OCCURRENCE
        ),
        proved_absence_count=_count(SourceOccurrenceTerminal.PROVED_LEGAL_ABSENCE),
        source_gap_count=_count(SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE),
        unsupported_count=_count(SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE),
        rejected_count=_count(SourceOccurrenceTerminal.REJECTED_SOURCE_OCCURRENCE),
        unavailable_count=_count(
            SourceOccurrenceTerminal.UNAVAILABLE_SOURCE_OCCURRENCE
        ),
        contradicted_count=_count(
            SourceOccurrenceTerminal.CONTRADICTED_SOURCE_OCCURRENCE
        ),
    )
    deltas = classify_predecessor_deltas(request, members)
    unexplained = sum(
        1
        for row in deltas
        if row.delta_class is PredecessorDeltaClass.UNEXPLAINED
    )
    compiled = sum(
        1
        for member in members
        if member.terminal is GenesisMemberTerminal.COMPILED_GENESIS_OCCURRENCE
    )
    sealed = _rehash_genesis(
        resealed,
        request=request,
        members=members,
        crosswalk=crosswalk,
        predecessor_deltas=deltas,
        declared_member_count=len(members),
        compiled_member_count=compiled,
        nonpositive_member_count=len(members) - compiled,
        unexplained_delta_count=unexplained,
    )
    assert sealed.outcome is EnactmentGenesisOutcome.PRODUCED
    assert unexplained == 0
    assert (
        sealed.account.full_work_claim is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    )
    return request, sealed


def _hostile_role_occurrence_rows(attack: str, rows: tuple):
    emitted = [
        row
        for row in rows
        if row.terminal is SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE
        and row.selected_use_root is not None
    ]
    assert emitted, "fixture has no selected legal role"
    if attack == "omit_one_selected_role":
        drop_id = emitted[0].occurrence_id
        return tuple(row for row in rows if row.occurrence_id != drop_id)
    if attack == "omit_all_role_occurrences":
        return ()
    if attack == "duplicate_selected_use":
        original = emitted[0]
        duplicated = _occurrence_with_root(
            replace(original, occurrence_id=f"{original.occurrence_id}:duplicate-use")
        )
        assert duplicated.selected_use_root == original.selected_use_root
        assert duplicated.occurrence_id != original.occurrence_id
        return (*rows, duplicated)
    if attack == "reclassify_selected_role_evidence_only":
        target_id = emitted[0].occurrence_id
        reclassified = []
        for row in rows:
            if row.occurrence_id != target_id:
                reclassified.append(row)
                continue
            reclassified.append(
                _occurrence_with_root(
                    replace(
                        row,
                        terminal=SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE,
                    )
                )
            )
        return tuple(reclassified)
    raise AssertionError(attack)


@pytest.mark.parametrize(
    "attack",
    (
        "omit_one_selected_role",
        "omit_all_role_occurrences",
        "duplicate_selected_use",
        "reclassify_selected_role_evidence_only",
    ),
)
def test_role_occurrence_population_must_match_frozen_source_set(attack: str) -> None:
    """Internally resealed ledgers still fail when they are not the frozen set.

    The composition join consumes the genesis checker, so the same candidate
    fails there as an upstream violation. No checked origin or programme
    closure is minted.
    """
    from lawvm.finland.base_source_set.compartments import (
        BaseCompartmentDisposition,
        BaseCompartmentKind,
    )
    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        ProgrammeClosureOutcome,
        check_finland_body_fragment_composition,
        compute_finland_body_fragment_composition,
    )

    request, genesis, composition = _plain_section_composition_pair()
    assert check_finland_enactment_genesis(request, genesis) == ()
    assert check_finland_body_fragment_composition(request, composition) == ()
    assert composition.cut4.outcome is ProgrammeClosureOutcome.WITHHELD
    assert composition.account.checked_fragment_reference is None
    assert composition.account.checked_finland_base_origin is None
    body_disposition = next(
        row.disposition
        for row in request.base_source_set.account.compartment_rows
        if row.compartment is BaseCompartmentKind.BODY
    )
    assert body_disposition is BaseCompartmentDisposition.INCLUDED_LEGAL_CONTENT

    hostile_rows = _hostile_role_occurrence_rows(
        attack, genesis.elaboration.account.source_occurrence_rows
    )
    hostile_request, forged = _seal_internally_consistent_occurrence_ledger(
        genesis, hostile_rows
    )
    if attack == "omit_all_role_occurrences":
        assert forged.account.members == ()
        assert forged.elaboration.account.source_occurrence_rows == ()
    elif attack == "omit_one_selected_role":
        assert len(forged.account.members) == len(genesis.account.members) - 1
    elif attack == "duplicate_selected_use":
        assert len(forged.account.members) == len(genesis.account.members) + 1
    else:
        assert len(forged.account.members) == len(genesis.account.members) - 1
        assert any(
            row.terminal is SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
            and row.selected_use_root is not None
            for row in forged.elaboration.account.source_occurrence_rows
        )

    violations = check_finland_enactment_genesis(hostile_request, forged)
    assert (
        EnactmentGenesisCheckViolation.ROLE_OCCURRENCE_POPULATION_MISMATCH
        in violations
    )
    joined = compute_finland_body_fragment_composition(
        hostile_request, observation_genesis=forged
    )
    join_violations = check_finland_body_fragment_composition(
        hostile_request, joined
    )
    assert FragmentCompositionCheckViolation.UPSTREAM_CHECK_FAILED in join_violations
    assert joined.cut4.outcome is not ProgrammeClosureOutcome.PRODUCED
    assert joined.composition_root is None
    assert joined.account.checked_fragment_reference is None
    assert joined.account.checked_finland_base_origin is None
    assert forged.account.full_work_claim is (
        EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    )


def test_process_programme_uses_admitted_parent_body_not_a_corpus_reread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The programme payload is the context body that owns the base IR.

    A corpus that returns different parent bytes is not that source. Empty
    admitted body bytes do not fall back to the corpus. Checked origin stays
    unset.
    """

    import copy

    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        construct_selected_compiler_source_process_handoff,
    )
    from lawvm.finland.corpus import get_corpus
    from lawvm.finland.helpers import _fi_label_postprocessor
    from lawvm.finland.enactment_genesis import EnactmentGenesisFullWorkClaim
    from lawvm.finland.process_call import (
        ProcessAmendmentRequest,
        ProcessAmendmentSinks,
        resolve_process_amendment_call,
    )
    from lawvm.finland.process_result_builder import FinlandProcessPhaseResult
    from lawvm.finland.statute import ReplayState, StatuteContext
    from lawvm.finland.strict_profile import default_finland_strict_profile
    from lawvm.finland import process_pipeline
    from lawvm.finland.actual_enacted_fixed_date_plan import (
        FinlandActualEnactedFixedDateClosedInput,
        FinlandActualEnactedFixedDatePlanResult,
        FinlandActualEnactedFixedDateProgrammeReceipt,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumption,
        WholeWorkOriginalConsumptionStatus,
    )
    from tests.test_fi_parser_denominator_eligibility import (
        _farchive_available,
        _formula_request,
    )

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping admitted parent body")

    production = Path("src/lawvm/finland/process_pipeline.py").read_text(encoding="utf-8")
    assert "corpus.read_source(parent_id)" not in production
    assert "ctx.operative_body_xml_bytes" in production

    corpus = get_corpus()
    parent_id = "2023/127"
    amendment_id = "2026/87"
    parent_xml = corpus.read_source(parent_id)
    assert type(parent_xml) is bytes and parent_xml
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    assert context.operative_body_xml_bytes == parent_xml
    handoff = construct_selected_compiler_source_process_handoff(
        corpus, amendment_id=amendment_id, parent_id=parent_id
    )
    parent_rereads: list[str] = []
    real_read = corpus.read_source

    def swapped_read(sid: str) -> bytes | None:
        if sid == parent_id:
            parent_rereads.append(sid)
            return b"<akomaNtoso>not-the-admitted-original</akomaNtoso>"
        return real_read(sid)

    monkeypatch.setattr(corpus, "read_source", swapped_read)
    request = _formula_request(amendment_id, parent_id)
    process_call = resolve_process_amendment_call(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id=parent_id,
            corpus=corpus,
            strict_profile=default_finland_strict_profile(),
            source_formula_occurrence_request=request,
            compiler_source_handoff=handoff,
            explicit_outside_selected_family_compatibility=handoff is None,
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=[],
            member_effect_populations_out=[],
        ),
    )
    received: list[WholeWorkOriginalConsumption] = []
    real_produce = process_pipeline.produce_finland_actual_enacted_fixed_date_plan

    def observe_produce(
        closed_input: FinlandActualEnactedFixedDateClosedInput,
        *,
        whole_work_programme: FinlandActualEnactedFixedDateProgrammeReceipt | None = None,
    ) -> FinlandActualEnactedFixedDatePlanResult:
        if type(whole_work_programme) is FinlandActualEnactedFixedDateProgrammeReceipt:
            received.append(whole_work_programme.programme)
        return real_produce(closed_input, whole_work_programme=whole_work_programme)

    monkeypatch.setattr(
        process_pipeline,
        "produce_finland_actual_enacted_fixed_date_plan",
        observe_produce,
    )
    result = process_pipeline.process_muutoslaki_resolved(process_call)
    assert type(result) is FinlandProcessPhaseResult
    assert parent_rereads == []
    assert received
    programme = received[0]
    assert programme.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert programme.work_id == parent_id
    assert programme.full_work_claim is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    assert programme.full_work_checked_origin is None
    assert any(
        "Luonnonhaittakorvausta" in section.content_text
        for section in programme.sections
    )
    assert "not-the-admitted-original" not in "".join(
        section.content_text for section in programme.sections
    )

    empty = replace(
        context,
        base_xml_bytes=b"",
        base_body_xml_bytes=b"",
    )
    assert empty.operative_body_xml_bytes == b""
    empty_programmes: list[FinlandActualEnactedFixedDateProgrammeReceipt | None] = []

    def observe_empty(
        closed_input: FinlandActualEnactedFixedDateClosedInput,
        *,
        whole_work_programme: FinlandActualEnactedFixedDateProgrammeReceipt | None = None,
    ) -> FinlandActualEnactedFixedDatePlanResult:
        empty_programmes.append(whole_work_programme)
        return real_produce(closed_input, whole_work_programme=whole_work_programme)

    monkeypatch.setattr(
        process_pipeline,
        "produce_finland_actual_enacted_fixed_date_plan",
        observe_empty,
    )
    empty_call = resolve_process_amendment_call(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=empty,
            replay_mode="legal_pit",
            parent_id=parent_id,
            corpus=corpus,
            strict_profile=default_finland_strict_profile(),
            source_formula_occurrence_request=request,
            compiler_source_handoff=handoff,
            explicit_outside_selected_family_compatibility=handoff is None,
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=[],
            member_effect_populations_out=[],
        ),
    )
    empty_result = process_pipeline.process_muutoslaki_resolved(empty_call)
    assert type(empty_result) is FinlandProcessPhaseResult
    assert empty_programmes
    assert all(programme is None for programme in empty_programmes)


def test_process_pinned_universe_names_original_enactment_and_keeps_other_work_consumed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The shipped compose call passes the pinned original-enactment universe.

    Archive bytes for work 2023/127 name original enactment and the pinned
    revision. The same pin on work 2010/373 stays consumed, unresolved, and
    without selected uses. Section consumption is not withheld.
    """

    import lawvm.finland.base_source_set as base_source_set
    import lawvm.finland.enactment_genesis.whole_work_original_consumption as consumption
    from lawvm.finland.base_source_set import BaseSourceHorizon, FinlandBaseSourceSetRequest
    from lawvm.finland.corpus import get_corpus
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        OriginalEnactmentUniverse,
        WholeWorkOriginalConsumption,
        WholeWorkOriginalConsumptionStatus,
    )
    from lawvm.finland.process_result_builder import FinlandProcessPhaseResult
    from lawvm.finland.original_enactment_source_completeness import (
        fi_original_enactment_source_w3a_primary_v0,
        original_enactment_universe,
    )
    from lawvm.finland.original_enactment_source_completeness.pins import (
        ORIGINAL_ENACTMENT_REVISION_ID,
    )
    from lawvm.finland.source_model import content_digest_witness
    from tests.test_fi_parser_denominator_eligibility import (
        _farchive_available,
        _run_process,
    )

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping pinned universe join")

    pinned = original_enactment_universe(fi_original_enactment_source_w3a_primary_v0())
    compose_calls: list[dict[str, object]] = []
    base_computations: list[base_source_set.FinlandBaseSourceSetComputation] = []
    real_compose = consumption.compose_owned_whole_work_original
    real_base = base_source_set.compute_finland_base_source_set

    def observe_compose(
        *,
        work_id: str,
        payload: bytes,
        source_universe: OriginalEnactmentUniverse | None = None,
    ) -> WholeWorkOriginalConsumption:
        compose_calls.append({"work_id": work_id, "payload": payload, "source_universe": source_universe})
        return real_compose(work_id=work_id, payload=payload, source_universe=source_universe)

    def observe_base(request: FinlandBaseSourceSetRequest) -> base_source_set.FinlandBaseSourceSetComputation:
        computation = real_base(request)
        base_computations.append(computation)
        return computation

    monkeypatch.setattr(consumption, "compose_owned_whole_work_original", observe_compose)
    monkeypatch.setattr(base_source_set, "compute_finland_base_source_set", observe_base)

    def owned_join(
        amendment_id: str,
        parent_id: str,
        *,
        request_present: bool,
    ) -> tuple[WholeWorkOriginalConsumption, base_source_set.FinlandBaseSourceSetComputation]:
        compose_calls.clear()
        base_computations.clear()
        run = _run_process(
            amendment_id,
            parent_id,
            request_present=request_present,
        )
        assert type(run.result) is FinlandProcessPhaseResult
        assert len(run.result.checked_transition_history_evidence) == 1
        evidence = run.result.checked_transition_history_evidence[0]
        planned = evidence.programme_consumption
        assert planned is not None
        owned = [
            computation
            for computation in base_computations
            if computation.request.work_id == parent_id
            and computation.request.tip_pin == "fi.whole_work_original.owned_bytes.v1"
        ]
        assert len(compose_calls) == 1
        assert len(owned) == 1
        return planned.programme, owned[0]

    corpus = get_corpus()
    programme_2023, computation_2023 = owned_join(
        "2026/87",
        "2023/127",
        request_present=True,
    )
    payload_2023 = corpus.read_source("2023/127")
    assert type(payload_2023) is bytes and payload_2023
    assert compose_calls[0]["work_id"] == "2023/127"
    assert compose_calls[0]["payload"] == payload_2023
    assert compose_calls[0]["source_universe"] == pinned
    assert programme_2023.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert programme_2023.work_id == "2023/127"
    assert len(programme_2023.sections) == 9
    assert {
        section.revision_id for section in programme_2023.sections
    } == {ORIGINAL_ENACTMENT_REVISION_ID}
    assert computation_2023.account.source_horizon is BaseSourceHorizon.ORIGINAL_ENACTMENT
    assert {
        use.revision_id for use in computation_2023.request.selected_uses
    } == {ORIGINAL_ENACTMENT_REVISION_ID}
    assert content_digest_witness(payload_2023).digest == (
        computation_2023.request.selected_uses[0].content_digest
    )

    programme_2010, computation_2010 = owned_join(
        "2012/9",
        "2010/373",
        request_present=False,
    )
    payload_2010 = corpus.read_source("2010/373")
    assert type(payload_2010) is bytes and payload_2010
    assert compose_calls[0]["work_id"] == "2010/373"
    assert compose_calls[0]["payload"] == payload_2010
    assert compose_calls[0]["source_universe"] == pinned
    assert programme_2010.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert programme_2010.work_id == "2010/373"
    assert [section.section_eid for section in programme_2010.sections] == [
        f"sec_{index}" for index in range(1, 6)
    ]
    assert computation_2010.account.source_horizon is BaseSourceHorizon.UNRESOLVED
    assert computation_2010.request.selected_uses == ()
    assert ORIGINAL_ENACTMENT_REVISION_ID not in {
        section.revision_id for section in programme_2010.sections
    }


def test_effective_time_planner_consumes_programme_and_selects_owned_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The process planner receives archive 2023/127 and its history projection.

    Sections 3 and 4 are committed Replace successors. The projection keeps
    the original programme text and is not a legal state. Point-in-time
    selection returns the committed history fact and does not read source.
    """

    import ast
    from pathlib import Path

    from lawvm.core.timeline_results import TimelineCommittedVersionInput
    from lawvm.finland.process_result_builder import FinlandProcessPhaseResult
    from lawvm.finland.actual_enacted_fixed_date_plan import (
        FinlandActualEnactedFixedDateClosedInput,
        FinlandActualEnactedFixedDatePlanResult,
        FinlandActualEnactedFixedDateProgrammeReceipt,
        FinlandPlanComputationStatus,
        Produced,
    )
    from lawvm.finland.effective_time_programme_consumption import (
        ExcludedHistoryInputProjection,
        ProgrammeHistoryProjection,
        EffectiveTimeProgrammeStatus,
        EffectiveTimeProgrammeWithholdReason,
        OwnedHistorySelectionStatus,
        select_owned_history_point_in_time,
    )
    from lawvm.finland import process_pipeline
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumptionStatus,
    )
    from tests.test_fi_parser_denominator_eligibility import (
        _farchive_available,
        _run_process,
    )

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping planner path")

    real_produce = process_pipeline.produce_finland_actual_enacted_fixed_date_plan
    joined_results: list[FinlandActualEnactedFixedDatePlanResult] = []

    def observe_produce(
        closed_input: FinlandActualEnactedFixedDateClosedInput,
        *,
        whole_work_programme: FinlandActualEnactedFixedDateProgrammeReceipt | None = None,
    ) -> FinlandActualEnactedFixedDatePlanResult:
        result = real_produce(closed_input, whole_work_programme=whole_work_programme)
        if (
            type(whole_work_programme) is FinlandActualEnactedFixedDateProgrammeReceipt
            and whole_work_programme.history_account is not None
        ):
            joined_results.append(result)
        if (
            type(whole_work_programme) is FinlandActualEnactedFixedDateProgrammeReceipt
            and whole_work_programme.history_account is None
            and result.programme_consumption is not None
            and result.programme_consumption.withhold_reason
            is EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
        ):
            raise AssertionError("planner published MISSING_HISTORY")
        return result

    monkeypatch.setattr(
        process_pipeline,
        "produce_finland_actual_enacted_fixed_date_plan",
        observe_produce,
    )
    run = _run_process("2026/87", "2023/127", request_present=True)
    assert type(run.result) is FinlandProcessPhaseResult
    assert len(run.result.checked_transition_history_evidence) == 1
    evidence = run.result.checked_transition_history_evidence[0]
    assert evidence.ingress.checked_plan.programme_consumption is None
    assert len(joined_results) == 1
    planner_result = joined_results[0]
    assert planner_result.programme_consumption is evidence.programme_consumption
    planned = evidence.programme_consumption
    assert planned is not None
    assert planned.withhold_reason is not (
        EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
    )
    assert planned.programme.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert planned.programme.work_id == "2023/127"
    assert planned.programme_status is EffectiveTimeProgrammeStatus.CONSUMED
    assert type(planned.plan_result) is Produced
    assert planned.plan_result.account.account_root == (
        evidence.ingress.checked_plan.product.account.account_root
    )
    assert planned.plan_result.account.whole_work_programme is (
        FinlandPlanComputationStatus.NOT_COMPUTED
    )
    assert planned.plan_result.account.base_origin is (
        FinlandPlanComputationStatus.NOT_COMPUTED
    )
    assert tuple(member.name for member in FinlandPlanComputationStatus) == (
        "NOT_COMPUTED",
    )
    assert (
        evidence.ingress.checked_plan.closed_input.whole_work_programme
        is FinlandPlanComputationStatus.NOT_COMPUTED
    )
    received = planned.programme
    state = planned.history_projection
    assert type(state) is ProgrammeHistoryProjection
    assert state.claims_legal_state is False
    assert state.claims_negative_occupancy is False
    assert planned.claims_legal_state is False
    assert state.work_id == "2023/127"
    assert state.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
    assert [section.section_eid for section in state.sections] == [
        f"sec_{index}" for index in range(1, 10)
    ]
    assert tuple(section.content_root for section in state.sections) == tuple(
        section.content_root for section in received.sections
    )
    assert tuple(section.content_text for section in state.sections) == tuple(
        section.content_text for section in received.sections
    )
    assert tuple(section.contribution for section in state.sections) == tuple(
        section.contribution for section in received.sections
    )
    assert any(
        "Luonnonhaittakorvausta" in section.content_text for section in state.sections
    )
    assert state.excluded_inputs == ()
    assert state.unresolved == ()
    assert ExcludedHistoryInputProjection.claims_negative_occupancy is False
    committed = tuple(
        terminal
        for terminal in evidence.account.member_terminals
        if type(terminal) is TimelineCommittedVersionInput
    )
    assert [terminal.resolved_target_path for terminal in committed] == [
        (("section", "3"),),
        (("section", "4"),),
    ]
    programme_by_eid = {
        section.section_eid: section.content_text for section in state.sections
    }
    successor_marks = {
        "3": "viljelijätukia koskevan vuosittaisen",
        "4": "enintään 25 prosenttia. Jos osuus on tätä suurempi",
    }
    original_marks = {
        "3": "viimeistään sinä päivänä",
        "4": "enintään 25 prosenttia. Edellä mainitussa osuudessa ei oteta huomioon",
    }

    def flat_text(node: object) -> str:
        parts: list[str] = []

        def walk(current: object) -> None:
            text = getattr(current, "text", "")
            if type(text) is str and text:
                parts.append(text)
            children = getattr(current, "children", ())
            for child in children:
                walk(child)

        walk(node)
        return " ".join(parts)

    for terminal in committed:
        label = terminal.resolved_target_path[-1][1]
        landed = flat_text(terminal.landed_section.to_ir_node())
        original = programme_by_eid[f"sec_{label}"]
        assert successor_marks[label] in landed
        assert original_marks[label] in original
        assert successor_marks[label] not in original
        assert original_marks[label] not in landed

    def forbid_source(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("selector must not read source or compile")

    monkeypatch.setattr(
        "lawvm.finland.process_pipeline.parse_clause",
        forbid_source,
    )
    monkeypatch.setattr(
        "lawvm.finland.process_pipeline.compile_amendment_ops",
        forbid_source,
    )
    chosen = committed[0]
    selected = select_owned_history_point_in_time(
        planned,
        as_of=chosen.transition_instant,
        occurrence_id=chosen.compiled_occurrence_root,
    )
    assert selected.selection_status is OwnedHistorySelectionStatus.TRANSITION_SUCCESSOR
    assert selected.exclusion_relation_root is None
    assert selected.checked_transition_outcome_root == chosen.checked_transition_outcome_root
    assert selected.terminal_root == chosen.terminal_root
    assert selected.reason_codes == ()
    earlier = select_owned_history_point_in_time(
        planned,
        as_of="2000-01-01",
        occurrence_id=chosen.compiled_occurrence_root,
    )
    assert earlier.selection_status is OwnedHistorySelectionStatus.NOT_YET
    assert earlier.terminal_root == chosen.terminal_root
    assert selected.projection_root == state.projection_root
    assert selected.claims_legal_state is False
    assert selected.claims_negative_occupancy is False
    assert "TRANSITION_ABSENCE" not in OwnedHistorySelectionStatus.__members__
    assert selected.executes_operations is False
    assert selected.interprets_source is False
    module = Path("src/lawvm/finland/effective_time_programme_consumption.py")
    tree = ast.parse(module.read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    forbidden = (
        "lawvm.finland.process_pipeline",
        "lawvm.finland.compile_amendment",
        "lawvm.core.tree_ops",
        "lawvm.core.timeline",
        "lxml",
    )
    assert all(name not in forbidden for name in imported)


def test_effective_time_planner_withholds_an_incomplete_programme() -> None:
    """Archive 1995/283 stays withheld and does not become an empty legal state."""

    from lawvm.finland.actual_enacted_fixed_date_plan import (
        FinlandPlanComputationStatus,
    )
    from lawvm.finland.effective_time_programme_consumption import (
        EffectiveTimeProgrammeStatus,
        EffectiveTimeProgrammeWithholdReason,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumptionStatus,
        WholeWorkOriginalWithholdReason,
    )
    from lawvm.finland.process_result_builder import FinlandProcessPhaseResult
    from tests.test_fi_parser_denominator_eligibility import (
        _farchive_available,
        _run_process,
    )

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping planner path")

    run = _run_process("2000/1021", "1995/283", request_present=False)
    assert type(run.result) is FinlandProcessPhaseResult
    assert len(run.result.checked_transition_history_evidence) == 1
    evidence = run.result.checked_transition_history_evidence[0]
    planned = evidence.programme_consumption
    assert planned is not None
    assert planned.programme_status is EffectiveTimeProgrammeStatus.WITHHELD
    assert planned.withhold_reason is (
        EffectiveTimeProgrammeWithholdReason.PROGRAMME_WITHHELD
    )
    assert planned.history_projection is None
    assert planned.programme.consumption_status is WholeWorkOriginalConsumptionStatus.WITHHELD
    assert planned.programme.withhold_reason is (
        WholeWorkOriginalWithholdReason.MISSING_REQUIRED_CONTRIBUTION
    )
    assert planned.plan_result.account.whole_work_programme is (
        FinlandPlanComputationStatus.NOT_COMPUTED
    )
    plan_receipt = evidence.ingress.checked_plan.programme_consumption
    assert plan_receipt is not None
    assert plan_receipt.withhold_reason is (
        EffectiveTimeProgrammeWithholdReason.PROGRAMME_WITHHELD
    )
    assert plan_receipt.history_projection is None


def test_archive_statute_repeats_programme_history_and_planner_consumers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Archive 2010/373 repeats the programme, history, and planner consumers.

    Amendment 2012/9 is an eligible whole-section Replace. Production does
    not register that pair. Section 3 becomes a committed successor. The
    programme projection keeps the original section text.
    """

    import ast
    import re
    from pathlib import Path
    from typing import Any

    from lawvm.core.timeline_results import TimelineCommittedVersionInput
    from lawvm.finland.actual_enacted_fixed_date_plan import (
        FinlandActualEnactedFixedDateClosedInput,
        FinlandActualEnactedFixedDatePlanResult,
        FinlandActualEnactedFixedDateProgrammeReceipt,
        FinlandPlanComputationStatus,
        Produced,
    )
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        _MAINTAINED_SELECTED_FAMILY_REQUIREMENT_SETS,
        construct_selected_compiler_source_process_handoff,
        maintained_selected_family_requirement_set,
    )
    from lawvm.finland.corpus import get_corpus
    from lawvm.finland.effective_time_programme_consumption import (
        ExcludedHistoryInputProjection,
        ProgrammeHistoryProjection,
        EffectiveTimeProgrammeStatus,
        EffectiveTimeProgrammeWithholdReason,
        OwnedHistorySelectionStatus,
        select_owned_history_point_in_time,
    )
    from lawvm.finland.enactment_genesis.account import EnactmentGenesisFullWorkClaim
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumptionStatus,
    )
    from lawvm.finland.parser_operation_partition_check import (
        ParserOperationPartitionAgreement,
    )
    from lawvm.finland.process_result_builder import FinlandProcessPhaseResult
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
    )
    from lawvm.finland import process_pipeline
    import lawvm.finland.checked_transition_history_ingress as ingress
    from tests.test_fi_parser_denominator_eligibility import (
        _farchive_available,
        _run_process,
    )

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping transfer path")

    parent_id = "2010/373"
    amendment_id = "2012/9"
    assert (
        maintained_selected_family_requirement_set(
            amendment_id=amendment_id,
            parent_id=parent_id,
        )
        is None
    )
    assert (
        construct_selected_compiler_source_process_handoff(
            get_corpus(),
            amendment_id=amendment_id,
            parent_id=parent_id,
        )
        is None
    )
    registered_pairs = {
        (
            requirement_set.claim.amending_work_id,
            requirement_set.claim.affected_work_id,
        )
        for requirement_set in _MAINTAINED_SELECTED_FAMILY_REQUIREMENT_SETS
    }
    assert (amendment_id, parent_id) not in registered_pairs
    statute_mention = re.compile(
        r"(?<![0-9])2010/373(?![0-9])|(?<![0-9])2012/9(?![0-9])"
    )
    production_paths = (
        Path("src/lawvm/finland/actual_enacted_fixed_date_plan.py"),
        Path("src/lawvm/finland/effective_time_programme_consumption.py"),
        Path("src/lawvm/finland/enactment_genesis/whole_work_original_consumption.py"),
        Path("src/lawvm/finland/enactment_genesis/body_fragment_composition.py"),
        Path("src/lawvm/finland/process_pipeline.py"),
        Path("src/lawvm/finland/actual_enacted_fixed_date_plan_verification.py"),
        Path("src/lawvm/finland/process_result_builder.py"),
        Path("src/lawvm/finland/compiler_source_selection/construct_process_handoff.py"),
        Path("src/lawvm/finland/compiler_source_selection/universe.py"),
        Path("src/lawvm/finland/compiler_source_selection/requirement.py"),
    )
    for production_path in production_paths:
        assert statute_mention.search(production_path.read_text(encoding="utf-8")) is None

    real_compile = process_pipeline.compile_amendment_ops
    real_checked = ingress.adapt_finland_checked_transitions_to_history_input
    real_source = (
        ingress.adapt_finland_source_compilation_eligible_pre_occurrence_block_to_history_input
    )
    compiled_inputs: list[tuple[Any, ...]] = []
    adapter_calls = {"checked": 0, "source": 0}

    def observe_compile(state: Any, ops: list[Any], *args: Any, **kwargs: Any) -> Any:
        compiled_inputs.append(tuple(ops))
        return real_compile(state, ops, *args, **kwargs)

    def observe_checked(*args: Any, **kwargs: Any) -> Any:
        adapter_calls["checked"] += 1
        return real_checked(*args, **kwargs)

    def observe_source(*args: Any, **kwargs: Any) -> Any:
        adapter_calls["source"] += 1
        return real_source(*args, **kwargs)

    real_produce = process_pipeline.produce_finland_actual_enacted_fixed_date_plan
    joined_results: list[FinlandActualEnactedFixedDatePlanResult] = []

    def observe_produce(
        closed_input: FinlandActualEnactedFixedDateClosedInput,
        *,
        whole_work_programme: FinlandActualEnactedFixedDateProgrammeReceipt | None = None,
    ) -> FinlandActualEnactedFixedDatePlanResult:
        result = real_produce(closed_input, whole_work_programme=whole_work_programme)
        if (
            type(whole_work_programme) is FinlandActualEnactedFixedDateProgrammeReceipt
            and whole_work_programme.history_account is not None
        ):
            joined_results.append(result)
        if (
            type(whole_work_programme) is FinlandActualEnactedFixedDateProgrammeReceipt
            and whole_work_programme.history_account is None
            and result.programme_consumption is not None
            and result.programme_consumption.withhold_reason
            is EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
        ):
            raise AssertionError("planner published MISSING_HISTORY")
        return result

    monkeypatch.setattr(process_pipeline, "compile_amendment_ops", observe_compile)
    monkeypatch.setattr(
        process_pipeline,
        "produce_finland_actual_enacted_fixed_date_plan",
        observe_produce,
    )
    monkeypatch.setattr(
        ingress,
        "adapt_finland_checked_transitions_to_history_input",
        observe_checked,
    )
    monkeypatch.setattr(
        ingress,
        "adapt_finland_source_compilation_eligible_pre_occurrence_block_to_history_input",
        observe_source,
    )
    run = _run_process(amendment_id, parent_id, request_present=False)
    assert type(run.result) is FinlandProcessPhaseResult
    assert run.result.source_compilation_history_accounts == ()
    assert adapter_calls == {"checked": 1, "source": 0}
    assert len(run.result.source_formula_construction_accounts) == 1
    assert (
        run.result.source_formula_construction_accounts[0].disposition
        is FinlandPhysicalOccurrenceDisposition.VERIFIED
    )
    assert len(run.result.checked_transition_history_evidence) == 1
    evidence = run.result.checked_transition_history_evidence[0]
    assert evidence.executes_operations is False
    bodies = evidence.ingress.transition_bodies
    assert bodies is not None
    (disposition,) = bodies.consumer_result.dispositions
    history_terminals = tuple(
        terminal
        for terminal in evidence.account.member_terminals
        if type(terminal) is TimelineCommittedVersionInput
    )
    assert len(history_terminals) == 1
    (history_terminal,) = history_terminals
    assert history_terminal.resolved_target_path == (("section", "3"),)
    assert history_terminal.affected_work_id == parent_id
    assert history_terminal.checked_transition_outcome_root == disposition.outcome_root
    assert len(run.result.parser_operation_partition_results) == 1
    partition = run.result.parser_operation_partition_results[0]
    assert type(partition) is ParserOperationPartitionAgreement
    assert partition.selected_operations
    assert compiled_inputs
    assert all(
        all(selected is not compiled for compiled in compiled_ops)
        for compiled_ops in compiled_inputs
        for selected in partition.selected_operations
    )

    assert evidence.ingress.checked_plan.programme_consumption is None
    assert len(joined_results) == 1
    planner_result = joined_results[0]
    assert planner_result.programme_consumption is evidence.programme_consumption
    planned = evidence.programme_consumption
    assert planned is not None
    assert planned.withhold_reason is not (
        EffectiveTimeProgrammeWithholdReason.MISSING_HISTORY
    )
    received = planned.programme
    assert received.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert received.work_id == parent_id
    assert received.full_work_claim is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    assert received.full_work_checked_origin is None
    assert [row.section_eid for row in received.sections] == [
        "sec_1",
        "sec_2",
        "sec_3",
        "sec_4",
        "sec_5",
    ]
    assert any(
        "Tuomioistuimen on ilmoitettava" in row.content_text for row in received.sections
    )
    assert planned.programme_status is EffectiveTimeProgrammeStatus.CONSUMED
    assert type(planned.plan_result) is Produced
    assert planned.plan_result.account.whole_work_programme is (
        FinlandPlanComputationStatus.NOT_COMPUTED
    )
    assert planned.plan_result.account.base_origin is (
        FinlandPlanComputationStatus.NOT_COMPUTED
    )
    assert tuple(member.name for member in FinlandPlanComputationStatus) == (
        "NOT_COMPUTED",
    )
    state = planned.history_projection
    assert type(state) is ProgrammeHistoryProjection
    assert state.claims_legal_state is False
    assert state.claims_negative_occupancy is False
    assert planned.claims_legal_state is False
    assert state.work_id == parent_id
    assert state.excluded_inputs == ()
    assert state.unresolved == ()
    assert ExcludedHistoryInputProjection.claims_negative_occupancy is False
    assert tuple(section.content_text for section in state.sections) == tuple(
        section.content_text for section in received.sections
    )
    assert tuple(section.contribution for section in state.sections) == tuple(
        section.contribution for section in received.sections
    )
    assert tuple(section.content_root for section in state.sections) == tuple(
        section.content_root for section in received.sections
    )
    original_section = next(
        section.content_text
        for section in state.sections
        if section.section_eid == "sec_3"
    )
    landed_parts: list[str] = []

    def walk_landed(node: object) -> None:
        text = getattr(node, "text", "")
        if type(text) is str and text:
            landed_parts.append(text)
        for child in getattr(node, "children", ()):
            walk_landed(child)

    walk_landed(history_terminal.landed_section.to_ir_node())
    landed_section = " ".join(landed_parts)
    original_mark = "Oikeusrekisterikeskukselle väestötietojärjestelmään välitettäviksi"
    assert landed_section != original_section
    assert original_mark in original_section
    assert original_mark not in landed_section
    assert "väestötietojärjestelmään" in landed_section

    def forbid_source(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("selector must not read source or compile")

    monkeypatch.setattr("lawvm.finland.process_pipeline.parse_clause", forbid_source)
    monkeypatch.setattr(
        "lawvm.finland.process_pipeline.compile_amendment_ops",
        forbid_source,
    )
    selected = select_owned_history_point_in_time(
        planned,
        as_of=history_terminal.transition_instant,
        occurrence_id=history_terminal.compiled_occurrence_root,
    )
    assert selected.selection_status is OwnedHistorySelectionStatus.TRANSITION_SUCCESSOR
    assert selected.exclusion_relation_root is None
    assert (
        selected.checked_transition_outcome_root
        == history_terminal.checked_transition_outcome_root
    )
    assert selected.terminal_root == history_terminal.terminal_root
    assert selected.reason_codes == ()
    earlier = select_owned_history_point_in_time(
        planned,
        as_of="2000-01-01",
        occurrence_id=history_terminal.compiled_occurrence_root,
    )
    assert earlier.selection_status is OwnedHistorySelectionStatus.NOT_YET
    assert selected.projection_root == state.projection_root
    assert selected.claims_legal_state is False
    assert selected.claims_negative_occupancy is False
    assert "TRANSITION_ABSENCE" not in OwnedHistorySelectionStatus.__members__
    assert selected.executes_operations is False
    assert selected.interprets_source is False
    module = Path("src/lawvm/finland/effective_time_programme_consumption.py")
    tree = ast.parse(module.read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    forbidden = (
        "lawvm.finland.process_pipeline",
        "lawvm.finland.compile_amendment",
        "lawvm.core.tree_ops",
        "lawvm.core.timeline",
        "lxml",
    )
    assert all(name not in forbidden for name in imported)


_BODY_SOURCE_ROLES = (
    BaseSourceRole.METADATA_EXPRESSION,
    BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
    BaseSourceRole.BODY_TEXT_EXPRESSION,
)


def _numbered_section_act(eid: str, number: str, text: str) -> bytes:
    return _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        f'<section eId="{eid}"><num>{number} §</num><heading>H</heading>'
        f'<subsection eId="{eid}__subsec_1"><content><p>{text}</p></content>'
        "</subsection></section></hcontainer>"
    )


def _genesis_from_role_offers(
    offers: tuple[tuple[BaseSourceRole, str, bytes], ...],
    *,
    work_id: str = "1999/1",
):
    """One genesis over explicit role revisions and their owned bytes."""
    owned: dict[str, bytes] = {}
    uses = []
    bindings = []
    for role, revision_id, payload in offers:
        previous = owned.get(revision_id)
        if previous is not None and previous != payload:
            raise AssertionError(f"{revision_id} has two payloads")
        owned[revision_id] = payload
        digest = content_digest_witness(payload).digest
        uses.append(
            make_selected_base_source_use(
                role=role,
                work_id=work_id,
                revision_id=revision_id,
                content_digest=digest,
            )
        )
        bindings.append(
            FinlandBaseSourceReadBinding(
                role=role,
                expected_digest=digest,
                observed_digest=digest,
                abridged_gap_marker_present=False,
                pairing_group="consolidated_akn",
            )
        )
    bss = compute_finland_base_source_set(
        make_base_source_set_request(
            work_id=work_id,
            tip_pin=_TIP,
            selected_uses=tuple(uses),
            read_bindings=tuple(bindings),
        )
    )
    topology = compute_finland_exact_source_topology(
        make_exact_source_topology_request(
            tip_pin=_TIP,
            bss_computation=bss,
            owned_bytes_by_revision=owned,
        )
    )
    request = make_enactment_genesis_request(
        tip_pin=_TIP,
        base_source_set=bss,
        exact_source_topology=topology,
    )
    return request, compute_finland_enactment_genesis(request)


def test_evidence_only_revision_stays_out_of_original_and_planner_projection() -> None:
    """Evidence-only section text is accounted, not admitted as original.

    A matching evidence digest does not make that revision original content.
    Body-only input, a legal attachment, and a separate body-text revision
    still contribute. Duplicate eIds withhold the original.
    """
    from lawvm.finland.actual_enacted_fixed_date_plan import (
        FinlandPlanComputationStatus,
    )
    from lawvm.finland.base_source_set.compartments import BaseCompartmentKind
    from lawvm.finland.effective_time_programme_consumption import (
        EffectiveTimeProgrammeStatus,
        ProgrammeHistoryProjection,
        assemble_effective_time_programme_consumption,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumptionStatus,
        WholeWorkOriginalWithholdReason,
        consume_whole_work_original,
    )
    from tests.test_fi_actual_enacted_fixed_date_plan import _excluded_programme_plan

    body = _numbered_section_act("sec_1", "1", "alku")
    evidence = _numbered_section_act("sec_99", "99", "vain todiste")
    request, computation = _genesis_from_role_offers(
        tuple((role, "rev:body", body) for role in _BODY_SOURCE_ROLES)
        + ((BaseSourceRole.EVIDENCE_ONLY_SOURCE, "rev:evidence", evidence),)
    )
    evidence_digest = content_digest_witness(evidence).digest
    evidence_binding = next(
        row
        for row in request.base_source_set.request.read_bindings
        if row.role is BaseSourceRole.EVIDENCE_ONLY_SOURCE
    )
    assert evidence_binding.expected_digest == evidence_binding.observed_digest
    assert evidence_binding.expected_digest == evidence_digest
    assert computation.outcome is EnactmentGenesisOutcome.PRODUCED
    assert (
        computation.account.full_work_claim
        is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    )
    assert check_finland_enactment_genesis(request, computation) == ()
    evidence_row = next(
        row
        for row in computation.elaboration.account.source_occurrence_rows
        if row.role is BaseSourceRole.EVIDENCE_ONLY_SOURCE
    )
    assert evidence_row.revision_id == "rev:evidence"
    assert evidence_row.compartment is BaseCompartmentKind.SUPPLEMENT
    assert (
        evidence_row.terminal
        is SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
    )
    assert evidence_row.content_digest == evidence_digest
    assert computation.elaboration.account.evidence_only_count >= 1
    crosswalk = next(
        row
        for row in computation.account.crosswalk
        if row.source_occurrence_id == evidence_row.occurrence_id
    )
    assert (
        crosswalk.terminal
        is SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
    )
    assert crosswalk.genesis_member_id is None

    received = consume_whole_work_original(computation)
    assert received.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert received.full_work_claim is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    assert received.full_work_checked_origin is None
    assert [row.section_eid for row in received.sections] == ["sec_1"]
    from lawvm.finland.enactment_genesis import compute_finland_body_fragment_composition

    evidence_composition = compute_finland_body_fragment_composition(
        request, observation_genesis=computation
    )
    assert evidence_composition.source_owned_closure.closed is False
    assert evidence_composition.source_owned_closure.represented_conditions == ()
    assert evidence_composition.source_owned_closure.fixed_dates == ()
    assert evidence_composition.source_owned_closure.claims_effective_state is False
    assert evidence_composition.whole_work_original.checked_programme is None
    assert "vain todiste" not in evidence_composition.whole_work_original.sections[0].content_text
    assert "vain todiste" not in received.sections[0].content_text
    assert all(row.revision_id == "rev:body" for row in received.sections)

    _programme, produced, history, _assemble = _excluded_programme_plan()
    planned = assemble_effective_time_programme_consumption(
        programme=received,
        plan_result=produced,
        history_account=history,
    )
    assert planned is not None
    assert planned.programme_status is EffectiveTimeProgrammeStatus.CONSUMED
    assert planned.claims_legal_state is False
    projection = planned.history_projection
    assert type(projection) is ProgrammeHistoryProjection
    assert projection.claims_legal_state is False
    assert projection.claims_negative_occupancy is False
    assert (
        projection.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
    )
    assert projection.base_origin is FinlandPlanComputationStatus.NOT_COMPUTED
    assert [row.section_eid for row in projection.sections] == ["sec_1"]
    assert "vain todiste" not in projection.sections[0].content_text
    assert "sec_99" not in {row.section_eid for row in projection.sections}

    _body_request, body_only = _genesis_from_role_offers(
        tuple((role, "rev:body", body) for role in _BODY_SOURCE_ROLES)
    )
    assert body_only.outcome is EnactmentGenesisOutcome.PRODUCED
    body_received = consume_whole_work_original(body_only)
    assert body_received.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert [row.section_eid for row in body_received.sections] == ["sec_1"]

    annex = _numbered_section_act("sec_2", "2", "liite")
    _attachment_request, attachment = _genesis_from_role_offers(
        tuple((role, "rev:body", body) for role in _BODY_SOURCE_ROLES)
        + ((BaseSourceRole.ATTACHMENT_SOURCE, "rev:annex", annex),)
    )
    assert attachment.outcome is EnactmentGenesisOutcome.PRODUCED
    attachment_received = consume_whole_work_original(attachment)
    assert attachment_received.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    attachment_by_eid = {row.section_eid: row for row in attachment_received.sections}
    assert set(attachment_by_eid) == {"sec_1", "sec_2"}
    assert attachment_by_eid["sec_1"].revision_id == "rev:body"
    assert attachment_by_eid["sec_2"].revision_id == "rev:annex"
    assert "liite" in attachment_by_eid["sec_2"].content_text

    other_body = _numbered_section_act("sec_3", "3", "toinen runko")
    _composite_request, composite = _genesis_from_role_offers(
        (
            (BaseSourceRole.METADATA_EXPRESSION, "rev:structure", body),
            (BaseSourceRole.BODY_STRUCTURE_EXPRESSION, "rev:structure", body),
            (BaseSourceRole.BODY_TEXT_EXPRESSION, "rev:text", other_body),
        )
    )
    assert composite.outcome is EnactmentGenesisOutcome.PRODUCED
    composite_received = consume_whole_work_original(composite)
    assert composite_received.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert [row.section_eid for row in composite_received.sections] == [
        "sec_1",
        "sec_3",
    ]
    assert "toinen runko" in composite_received.sections[1].content_text

    duplicate = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        '<section eId="sec_1"><num>1 §</num><heading>H</heading>'
        '<subsection eId="sec_1__subsec_1"><content><p>yksi</p></content>'
        "</subsection></section>"
        '<section eId="sec_1"><num>1 §</num><heading>H</heading>'
        '<subsection eId="sec_1__subsec_2"><content><p>kaksi</p></content>'
        "</subsection></section>"
        '<section eId="sec_2"><num>2 §</num><heading>H</heading>'
        '<subsection eId="sec_2__subsec_1"><content><p>jaa</p></content>'
        "</subsection></section>"
        "</hcontainer>"
    )
    _duplicate_request, duplicated = _genesis_from_role_offers(
        tuple((role, "rev:body", duplicate) for role in _BODY_SOURCE_ROLES)
    )
    assert duplicated.outcome is EnactmentGenesisOutcome.PRODUCED
    withheld = consume_whole_work_original(duplicated)
    assert withheld.consumption_status is WholeWorkOriginalConsumptionStatus.WITHHELD
    assert (
        withheld.withhold_reason is WholeWorkOriginalWithholdReason.DUPLICATE_SECTION
    )
    assert withheld.sections == ()


def test_source_owned_closure_retains_owner_dispositions_for_pinned_original() -> None:
    """Pinned 2023/127 keeps the source-construction date and conditions.

    Cut-4 receives the same source account. The contribution flag stays unresolved. The closure
    does not claim an effective state or a checked origin. The whole-work
    consumer keeps the cited programme, which mints no origin.
    """
    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        FragmentTemporalClaimKind,
        check_finland_body_fragment_composition,
        compute_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import (
        FragmentProgrammeCitationOutcome,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        GROUPING_DEPENDENCY_EVIDENCED_EMPTY_NA,
        _grouping_dependency_evidence_available,
        _source_owned_temporal_claim_available,
    )
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
        TEMPORAL_APPLICABILITY_POPULATION,
        FragmentProgrammeClaimOutcome,
    )
    from lawvm.finland.enactment_genesis.operative_source_construction import (
        SEC2_TEMPORAL_RETAINED,
        SEC3_TEMPORAL_RETAINED,
        SEC4_TEMPORAL_RETAINED,
        SEC8_TEMPORAL_RETAINED,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumptionStatus,
    )
    from lawvm.finland.original_enactment_source_completeness.content_families import (
        ExclusionListContribution,
        InlinePreservedParagraphContribution,
        OperativeTableContribution,
    )
    from lawvm.finland.regulated_action_validity.types import (
        RETAINED_REGULATED_ACTION_CONDITION,
    )
    from tests.test_fi_enactment_genesis_witnesses import (
        _bss_and_bytes_for_work,
        _genesis_for_produced_bss,
    )
    from tests.test_fi_parser_denominator_eligibility import _farchive_available

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping original consumption")

    bss, payload, revision_id = _bss_and_bytes_for_work("2023/127")
    assert revision_id == "rev:farchive:2023/127:7e63b4f72a67c558"
    request, genesis = _genesis_for_produced_bss(bss, payload, revision_id)
    composition = compute_finland_body_fragment_composition(
        request, observation_genesis=genesis
    )
    received = composition.whole_work_original
    assert received.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED
    assert received.full_work_claim is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    assert composition.account.checked_finland_base_origin is None
    assert [row.section_eid for row in received.sections] == [
        f"sec_{index}" for index in range(1, 10)
    ]
    assert [row.source_order for row in received.sections] == list(range(9))
    by_eid = {row.section_eid: row for row in received.sections}
    assert type(by_eid["sec_1"].contribution) is InlinePreservedParagraphContribution
    assert type(by_eid["sec_5"].contribution) is ExclusionListContribution
    assert type(by_eid["sec_6"].contribution) is OperativeTableContribution
    assert type(by_eid["sec_7"].contribution) is OperativeTableContribution
    assert len(composition.cut2.account.assignments) == 9
    assert composition.cut4.commitment is not None
    assert len(composition.cut4.commitment.members) == 9
    assert all(
        row.claim_kind is FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED
        for row in composition.cut4.commitment.temporal_claims
    )
    assert (
        _source_owned_temporal_claim_available(request, genesis, composition.cut2)
        is False
    )
    assert (
        _grouping_dependency_evidence_available(request, genesis, composition.cut2)
        is False
    )
    assert composition.fpcp is not None
    assert composition.fpcp.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5
    assert composition.fpcp.account.outcome is FragmentProgrammeClaimOutcome.PRODUCED
    assert all(
        row.unresolved_temporal_applicability is True
        for row in genesis.bounded_plain_section_content_bank.contributions
    )
    closure = composition.source_owned_closure
    assert closure.closed is True
    assert closure.claims_effective_state is False
    assert closure.checked_finland_base_origin is None
    assert closure.value_query_withheld is True
    assert [
        (row.section_eid, row.calendar_date, row.claim_kind) for row in closure.fixed_dates
    ] == [("sec_9", "2023-01-31", FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED)]
    assert closure.fixed_dates[0].retained_classification is None
    assert closure.fixed_dates[0].evidence_root
    assert [
        (row.section_eid, row.retained_classification, row.claim_kind)
        for row in closure.represented_conditions
    ] == [
        (
            "sec_1",
            RETAINED_REGULATED_ACTION_CONDITION,
            FragmentTemporalClaimKind.REPRESENTED_UNRESOLVED,
        ),
        ("sec_2", SEC2_TEMPORAL_RETAINED, FragmentTemporalClaimKind.REPRESENTED_UNRESOLVED),
        ("sec_3", SEC3_TEMPORAL_RETAINED, FragmentTemporalClaimKind.REPRESENTED_UNRESOLVED),
        ("sec_4", SEC4_TEMPORAL_RETAINED, FragmentTemporalClaimKind.REPRESENTED_UNRESOLVED),
        ("sec_8", SEC8_TEMPORAL_RETAINED, FragmentTemporalClaimKind.REPRESENTED_UNRESOLVED),
    ]
    assert all(
        row.calendar_date is None and row.evidence_root
        for row in closure.represented_conditions
    )
    assert closure.applicability_relation_id == TEMPORAL_APPLICABILITY_POPULATION
    assert closure.grouping_disposition == GROUPING_DEPENDENCY_EVIDENCED_EMPTY_NA
    assert closure.grouping_evidence_root
    assert (
        closure.owner_profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5
    )
    assert closure.owner_account_root
    programme = received.checked_programme
    assert programme is not None
    assert programme.outcome is FragmentProgrammeCitationOutcome.CITED
    assert programme.full_work_checked_origin is None
    assert programme.authorizes_mutation is False
    assert programme.calendar_dates == ("2023-01-31",)
    assert {row.claim_kind for row in programme.temporal_projections} == {
        "source_fixed_date_retained"
    }
    assert programme.grouping_dependency_disposition == "evidenced_empty_na"
    assert received.full_work_checked_origin is None
    assert check_finland_body_fragment_composition(request, composition) == ()
    assert composition.fpcp is not None
    forged = replace(composition, fpcp=replace(composition.fpcp, account=replace(composition.fpcp.account, temporal_occurrences=())))
    assert (
        FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH
        in check_finland_body_fragment_composition(request, forged)
    )


def test_abridged_1990_1295_does_not_close_source_owned_programme() -> None:
    """Archive 1990/1295 is abridged. That source supplies no closure."""
    from lawvm.finland.enactment_genesis import compute_finland_body_fragment_composition
    from tests.test_fi_enactment_genesis_witnesses import (
        _ABRIDGED_GAP_MARKER,
        _bss_and_bytes_for_work,
        _genesis_for_produced_bss,
    )
    from tests.test_fi_parser_denominator_eligibility import _farchive_available

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping original consumption")

    bss, payload, revision_id = _bss_and_bytes_for_work("1990/1295")
    assert _ABRIDGED_GAP_MARKER in payload
    request, genesis = _genesis_for_produced_bss(bss, payload, revision_id)
    composition = compute_finland_body_fragment_composition(
        request, observation_genesis=genesis
    )
    closure = composition.source_owned_closure
    assert closure.closed is False
    assert closure.fixed_dates == ()
    assert closure.represented_conditions == ()
    assert closure.grouping_facts == ()
    assert closure.named_residuals == ()
    assert closure.furniture_facts == ()
    assert closure.claims_effective_state is False
    assert closure.checked_finland_base_origin is None
    assert closure.value_query_withheld is True
    assert composition.whole_work_original.checked_programme is None
