"""Synthetic observation tests for Finland enactment-genesis compute + check."""

import ast
from dataclasses import fields, replace
from pathlib import Path

from lawvm.finland.base_source_set import (
    BaseSourceRole,
    BaseSourceSetOutcome,
    FinlandBaseSourceReadBinding,
    compute_finland_base_source_set,
    make_base_source_set_request,
    make_selected_base_source_use,
)
from lawvm.finland.enactment_genesis import (
    EnactmentGenesisCheckViolation,
    EnactmentGenesisFrontierTerminal,
    EnactmentGenesisFullWorkClaim,
    EnactmentGenesisOutcome,
    PredecessorDeltaClass,
    PredecessorObservationKind,
    PredecessorObservationRow,
    SourceOccurrenceTerminal,
    check_finland_enactment_genesis,
    compute_finland_enactment_genesis,
    make_enactment_genesis_request,
    member_observation_fingerprint,
)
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
)


def _closed_bss(
    *,
    work_id: str = "2023/127",
    digest: str = "aa" * 32,
    revision_id: str = "rev:closed",
    tip_pin: str = "synthetic_enactment_genesis_lab_v0",
    abridged_gap: bool = False,
    later_amendment_digests: tuple[str, ...] = (),
):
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
    return compute_finland_base_source_set(request)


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
    if resolved_outcome is EnactmentGenesisOutcome.PRODUCED:
        programme_root = programme_root_for(
            request_root=resolved_request.request_root,
            account_root=account.account_root,
            outcome=resolved_outcome,
            member_roots=tuple(row.member_root for row in account.members),
            bss_source_set_root=resolved_request.bound_bss_source_set_root,
            bss_claim_root=resolved_request.bound_bss_claim_root,
        )
    else:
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
            full_work_claim=account.full_work_claim,
        ),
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
    bss = _closed_bss()
    draft = compute_finland_enactment_genesis(
        make_enactment_genesis_request(
            tip_pin="synthetic_enactment_genesis_lab_v0",
            base_source_set=bss,
        )
    )
    request = make_enactment_genesis_request(
        tip_pin="synthetic_enactment_genesis_lab_v0",
        base_source_set=bss,
        predecessor_observations=_matching_predecessors(draft.account.members),
    )
    computation = compute_finland_enactment_genesis(request)
    assert computation.outcome is EnactmentGenesisOutcome.PRODUCED
    assert computation.account.members
    assert computation.elaboration.account.legal_content_rows
    assert check_finland_enactment_genesis(request, computation) == ()
    return request, computation


def test_closed_bss_produces_observation_programme_without_checked_origin_mint() -> None:
    bss = _closed_bss()
    assert bss.outcome is BaseSourceSetOutcome.PRODUCED
    draft_request = make_enactment_genesis_request(
        tip_pin="synthetic_enactment_genesis_lab_v0",
        base_source_set=bss,
    )
    draft = compute_finland_enactment_genesis(draft_request)
    # Supply matching predecessor fingerprints so compare closes.
    request = make_enactment_genesis_request(
        tip_pin="synthetic_enactment_genesis_lab_v0",
        base_source_set=bss,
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
    left_bss = _closed_bss(digest="11" * 32, revision_id="rev:left")
    right_bss = _closed_bss(digest="22" * 32, revision_id="rev:right")
    left_draft = compute_finland_enactment_genesis(
        make_enactment_genesis_request(
            tip_pin="synthetic_enactment_genesis_lab_v0",
            base_source_set=left_bss,
        )
    )
    right_draft = compute_finland_enactment_genesis(
        make_enactment_genesis_request(
            tip_pin="synthetic_enactment_genesis_lab_v0",
            base_source_set=right_bss,
        )
    )
    left_req = make_enactment_genesis_request(
        tip_pin="synthetic_enactment_genesis_lab_v0",
        base_source_set=left_bss,
        predecessor_observations=_matching_predecessors(left_draft.account.members),
    )
    right_req = make_enactment_genesis_request(
        tip_pin="synthetic_enactment_genesis_lab_v0",
        base_source_set=right_bss,
        predecessor_observations=_matching_predecessors(right_draft.account.members),
    )
    left = compute_finland_enactment_genesis(left_req)
    right = compute_finland_enactment_genesis(right_req)
    assert left.programme_root != right.programme_root
    assert left.claim_root != right.claim_root
    assert check_finland_enactment_genesis(left_req, left) == ()
    assert check_finland_enactment_genesis(right_req, right) == ()


def test_non_produced_bss_withholds_genesis_without_redeciding_roles() -> None:
    bss = _closed_bss(work_id="1990/1295", abridged_gap=True)
    assert bss.outcome is BaseSourceSetOutcome.WITHHELD
    request = make_enactment_genesis_request(
        tip_pin="synthetic_enactment_genesis_lab_v0",
        base_source_set=bss,
    )
    computation = compute_finland_enactment_genesis(request)
    assert computation.outcome is EnactmentGenesisOutcome.WITHHELD
    assert computation.programme_root is None
    assert (
        computation.account.frontier_terminal
        is EnactmentGenesisFrontierTerminal.SOURCE_GAP_OCCURRENCE
    )
    assert (
        computation.account.full_work_claim
        is EnactmentGenesisFullWorkClaim.WITHHELD_FRONTIER
    )
    assert check_finland_enactment_genesis(request, computation) == ()


def test_forge_produced_while_bss_withheld_fails_checker() -> None:
    bss = _closed_bss(work_id="1990/1295", abridged_gap=True)
    request = make_enactment_genesis_request(
        tip_pin="synthetic_enactment_genesis_lab_v0",
        base_source_set=bss,
    )
    honest = compute_finland_enactment_genesis(request)
    assert honest.outcome is EnactmentGenesisOutcome.WITHHELD
    forged = _rehash_genesis(
        honest,
        outcome=EnactmentGenesisOutcome.PRODUCED,
        frontier_terminal=EnactmentGenesisFrontierTerminal.NONE,
        full_work_claim=EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY,
        unexplained_delta_count=0,
    )
    violations = check_finland_enactment_genesis(request, forged)
    assert EnactmentGenesisCheckViolation.BSS_NOT_PRODUCED_FORGED in violations


def test_duplicate_looking_members_retain_multiplicity() -> None:
    """Equal render payloads across roles must not collapse (§6.1)."""
    bss = _closed_bss(digest="cc" * 32)
    draft = compute_finland_enactment_genesis(
        make_enactment_genesis_request(
            tip_pin="synthetic_enactment_genesis_lab_v0",
            base_source_set=bss,
        )
    )
    request = make_enactment_genesis_request(
        tip_pin="synthetic_enactment_genesis_lab_v0",
        base_source_set=bss,
        predecessor_observations=_matching_predecessors(draft.account.members),
    )
    computation = compute_finland_enactment_genesis(request)
    render_keys = [row.render_equality_key for row in computation.account.members]
    # Same digest across metadata/structure/text → shared render key, distinct ids.
    assert len(set(render_keys)) == 1
    assert len({row.member_id for row in computation.account.members}) == len(
        computation.account.members
    )
    assert computation.account.compiled_member_count >= 3
    assert check_finland_enactment_genesis(request, computation) == ()

    # Hostile: drop duplicate-looking members to one — checker must fail.
    collapsed = _rehash_genesis(
        computation,
        members=(computation.account.members[0],),
        declared_member_count=1,
        compiled_member_count=1,
        nonpositive_member_count=0,
    )
    violations = check_finland_enactment_genesis(request, collapsed)
    assert (
        EnactmentGenesisCheckViolation.DUPLICATE_COLLAPSE_WITHOUT_PROOF in violations
        or EnactmentGenesisCheckViolation.CROSSWALK_MISMATCH in violations
        or EnactmentGenesisCheckViolation.COUNT_FIELD_MISMATCH in violations
    )


def test_checker_rejects_hide_unexplained_predecessor_delta() -> None:
    bss = _closed_bss()
    draft = compute_finland_enactment_genesis(
        make_enactment_genesis_request(
            tip_pin="synthetic_enactment_genesis_lab_v0",
            base_source_set=bss,
        )
    )
    poison_obs = PredecessorObservationRow(
        observation_id="pred:orphan",
        kind=PredecessorObservationKind.TIMELINE_BASE_SEED_ROW,
        fingerprint="sha256:" + ("f" * 64),
        topology_marker=None,
        normalization_marker=None,
        frontier_marker=False,
    )
    request = make_enactment_genesis_request(
        tip_pin="synthetic_enactment_genesis_lab_v0",
        base_source_set=bss,
        predecessor_observations=_matching_predecessors(draft.account.members)
        + (poison_obs,),
    )
    honest = compute_finland_enactment_genesis(request)
    assert honest.outcome is EnactmentGenesisOutcome.WITHHELD
    assert honest.account.unexplained_delta_count >= 1
    assert any(
        row.delta_class is PredecessorDeltaClass.UNEXPLAINED
        for row in honest.account.predecessor_deltas
    )
    assert check_finland_enactment_genesis(request, honest) == ()

    hidden = _rehash_genesis(
        honest,
        outcome=EnactmentGenesisOutcome.PRODUCED,
        frontier_terminal=EnactmentGenesisFrontierTerminal.NONE,
        full_work_claim=EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY,
        unexplained_delta_count=0,
        predecessor_deltas=tuple(
            replace(row, delta_class=PredecessorDeltaClass.MATCH)
            if row.delta_class is PredecessorDeltaClass.UNEXPLAINED
            else row
            for row in honest.account.predecessor_deltas
        ),
    )
    violations = check_finland_enactment_genesis(request, hidden)
    assert EnactmentGenesisCheckViolation.UNEXPLAINED_DELTA_HIDDEN in violations


def test_gap_is_not_proved_legal_absence() -> None:
    bss = _closed_bss(work_id="1990/1295", abridged_gap=True)
    request = make_enactment_genesis_request(
        tip_pin="synthetic_enactment_genesis_lab_v0",
        base_source_set=bss,
    )
    computation = compute_finland_enactment_genesis(request)
    assert all(
        row.terminal is not SourceOccurrenceTerminal.PROVED_LEGAL_ABSENCE
        for row in computation.elaboration.account.source_occurrence_rows
    )
    assert any(
        row.terminal is SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE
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
    }
    for path in package.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                assert node.id not in forbidden_names, path.name
            elif isinstance(node, ast.Attribute):
                assert node.attr not in forbidden_names, path.name
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert "chapter_seed" not in node.module, path.name
                assert "replay_pipeline" not in node.module, path.name
                assert "base_source_set.compute" not in node.module, path.name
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
    # Keep one contribution row but drop all contributors → programme unbound.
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
    later = "77" * 32
    bss = _closed_bss(
        work_id="1990/1295",
        abridged_gap=True,
        later_amendment_digests=(later,),
    )
    # Poison BSS body with later amendment digest → BSS CONTRADICTED.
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
    request = make_enactment_genesis_request(
        tip_pin="synthetic_enactment_genesis_lab_v0",
        base_source_set=poison_bss,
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
    """Astra CE: prepend duplicate-source dangling; later honest edge kept.

    Prior last-wins indexing hid the hostile edge; total crosswalk must refuse
    before collapse. Ordered resealed roots differ from the last-order twin.
    """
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
    """Astra CE: edge from nonexistent:source to nonexistent:member must fail.

    Occurrence-only iteration never visited orphan edges; total validation must.
    """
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
