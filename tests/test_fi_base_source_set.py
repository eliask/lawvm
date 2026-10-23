"""Synthetic observation tests for Finland base-source-set compute + check."""

import ast
from dataclasses import replace
from pathlib import Path

from lawvm.finland.base_source_set import (
    BaseSourceRole,
    BaseSourceRoleTerminal,
    BaseSourceSetCheckViolation,
    BaseSourceSetClaimedScope,
    BaseSourceSetFrontierTerminal,
    BaseSourceSetOutcome,
    FinlandBaseSourceReadBinding,
    check_finland_base_source_set,
    compute_finland_base_source_set,
    make_base_source_set_request,
    make_selected_base_source_use,
)
from lawvm.finland.base_source_set.account import BaseSourceRoleRow
from lawvm.finland.base_source_set.compartments import (
    BaseCompartmentDisposition,
    BaseCompartmentKind,
)


def _closed_consolidated_request(
    *,
    work_id: str = "2023/127",
    digest: str = "aa" * 32,
    revision_id: str = "rev:closed",
    tip_pin: str = "synthetic_base_source_set_lab_v0",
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
    return make_base_source_set_request(
        work_id=work_id,
        tip_pin=tip_pin,
        selected_uses=uses,
        read_bindings=bindings,
        later_amendment_digests=later_amendment_digests,
    )


def test_closed_source_set_conserves_role_and_compartment_terminals() -> None:
    request = _closed_consolidated_request()
    computation = compute_finland_base_source_set(request)
    assert computation.outcome is BaseSourceSetOutcome.PRODUCED
    assert computation.source_set_root is not None
    account = computation.account
    assert (
        account.bound_count
        + account.not_applicable_count
        + account.unavailable_count
        + account.ambiguous_count
        + account.contradicted_count
        == account.declared_role_count
    )
    assert (
        account.included_legal_count
        + account.evidence_only_count
        + account.publication_only_count
        + account.outside_scoped_count
        + account.compartment_unavailable_count
        + account.unclassified_count
        + account.compartment_contradicted_count
        == account.declared_compartment_count
    )
    assert account.frontier_terminal is BaseSourceSetFrontierTerminal.NONE
    assert check_finland_base_source_set(request, computation) == ()


def test_attachment_not_applicable_distinct_from_included_legal() -> None:
    request = _closed_consolidated_request()
    computation = compute_finland_base_source_set(request)
    attachment_role = next(
        row
        for row in computation.account.role_rows
        if row.role is BaseSourceRole.ATTACHMENT_SOURCE
    )
    assert attachment_role.terminal is BaseSourceRoleTerminal.NOT_APPLICABLE
    attachment_compartment = next(
        row
        for row in computation.account.compartment_rows
        if row.compartment is BaseCompartmentKind.ATTACHMENT
    )
    assert (
        attachment_compartment.disposition
        is BaseCompartmentDisposition.OUTSIDE_EXPLICIT_SCOPED_PRODUCT
    )
    body_compartment = next(
        row
        for row in computation.account.compartment_rows
        if row.compartment is BaseCompartmentKind.BODY
    )
    assert (
        body_compartment.disposition
        is BaseCompartmentDisposition.INCLUDED_LEGAL_CONTENT
    )


def test_metadata_body_role_swap_changes_source_set_and_claim_roots() -> None:
    digest_a = "11" * 32
    digest_b = "22" * 32
    base = _closed_consolidated_request(digest=digest_a)
    swapped_uses = []
    for use in base.selected_uses:
        if use.role is BaseSourceRole.METADATA_EXPRESSION:
            swapped_uses.append(
                make_selected_base_source_use(
                    role=BaseSourceRole.METADATA_EXPRESSION,
                    work_id=use.work_id,
                    revision_id=use.revision_id,
                    content_digest=digest_b,
                )
            )
        elif use.role is BaseSourceRole.BODY_TEXT_EXPRESSION:
            swapped_uses.append(
                make_selected_base_source_use(
                    role=BaseSourceRole.BODY_TEXT_EXPRESSION,
                    work_id=use.work_id,
                    revision_id=use.revision_id,
                    content_digest=digest_a,
                )
            )
        else:
            swapped_uses.append(use)
    swapped_bindings = []
    for binding in base.read_bindings:
        if binding.role is BaseSourceRole.METADATA_EXPRESSION:
            swapped_bindings.append(
                replace(
                    binding,
                    expected_digest=digest_b,
                    observed_digest=digest_b,
                )
            )
        elif binding.role is BaseSourceRole.BODY_TEXT_EXPRESSION:
            swapped_bindings.append(
                replace(
                    binding,
                    expected_digest=digest_a,
                    observed_digest=digest_a,
                )
            )
        else:
            swapped_bindings.append(binding)
    swapped = make_base_source_set_request(
        work_id=base.work_id,
        tip_pin=base.tip_pin,
        selected_uses=tuple(swapped_uses),
        read_bindings=tuple(swapped_bindings),
    )
    left = compute_finland_base_source_set(base)
    right = compute_finland_base_source_set(swapped)
    assert left.source_set_root != right.source_set_root
    assert left.claim_root != right.claim_root
    assert check_finland_base_source_set(base, left) == ()
    assert check_finland_base_source_set(swapped, right) == ()


def test_revision_digest_substitution_changes_claim_and_source_set_roots() -> None:
    left_req = _closed_consolidated_request(
        digest="33" * 32, revision_id="rev:left"
    )
    right_req = _closed_consolidated_request(
        digest="44" * 32, revision_id="rev:right"
    )
    left = compute_finland_base_source_set(left_req)
    right = compute_finland_base_source_set(right_req)
    assert left.source_set_root != right.source_set_root
    assert left.claim_root != right.claim_root


def test_worker_reorder_of_optional_roles_preserves_roots() -> None:
    request = _closed_consolidated_request()
    # Reorder selected uses / bindings by role name — producer walks declared
    # role order, so account roots must be stable.
    shuffled_uses = tuple(sorted(request.selected_uses, key=lambda u: str(u.role)))
    shuffled_bindings = tuple(
        sorted(request.read_bindings, key=lambda b: str(b.role))
    )
    reordered = make_base_source_set_request(
        work_id=request.work_id,
        tip_pin=request.tip_pin,
        selected_uses=shuffled_uses,
        read_bindings=shuffled_bindings,
        declared_roles=request.declared_roles,
        declared_compartments=request.declared_compartments,
    )
    left = compute_finland_base_source_set(request)
    right = compute_finland_base_source_set(reordered)
    assert left.account.account_root == right.account.account_root
    assert left.source_set_root == right.source_set_root
    assert left.claim_root == right.claim_root


def test_missing_required_body_role_is_unavailable_not_produced() -> None:
    request = _closed_consolidated_request()
    uses = tuple(
        use
        for use in request.selected_uses
        if use.role is not BaseSourceRole.BODY_TEXT_EXPRESSION
    )
    bindings = tuple(
        binding
        for binding in request.read_bindings
        if binding.role is not BaseSourceRole.BODY_TEXT_EXPRESSION
    )
    incomplete = make_base_source_set_request(
        work_id=request.work_id,
        tip_pin=request.tip_pin,
        selected_uses=uses,
        read_bindings=bindings,
    )
    computation = compute_finland_base_source_set(incomplete)
    assert computation.outcome is BaseSourceSetOutcome.UNAVAILABLE
    assert computation.source_set_root is None
    body = next(
        row
        for row in computation.account.role_rows
        if row.role is BaseSourceRole.BODY_TEXT_EXPRESSION
    )
    assert body.terminal is BaseSourceRoleTerminal.UNAVAILABLE
    assert check_finland_base_source_set(incomplete, computation) == ()


def test_read_digest_mismatch_is_contradicted_and_fails_independent_check_on_tamper() -> None:
    request = _closed_consolidated_request(digest="55" * 32)
    bad_bindings = tuple(
        replace(binding, observed_digest="66" * 32)
        if binding.role is BaseSourceRole.METADATA_EXPRESSION
        else binding
        for binding in request.read_bindings
    )
    bad = make_base_source_set_request(
        work_id=request.work_id,
        tip_pin=request.tip_pin,
        selected_uses=request.selected_uses,
        read_bindings=bad_bindings,
    )
    computation = compute_finland_base_source_set(bad)
    assert computation.outcome is BaseSourceSetOutcome.CONTRADICTED
    assert check_finland_base_source_set(bad, computation) == ()

    # Hostile: claim Bound while digests disagree — checker must fail.
    tampered_rows = []
    for row in computation.account.role_rows:
        if row.role is BaseSourceRole.METADATA_EXPRESSION:
            tampered_rows.append(
                BaseSourceRoleRow(
                    role=row.role,
                    terminal=BaseSourceRoleTerminal.BOUND,
                    selected_use_root=request.selected_uses[0].selected_use_root,
                    content_digest="55" * 32,
                    revision_id="rev:closed",
                )
            )
        else:
            tampered_rows.append(row)
    tampered_account = replace(
        computation.account,
        role_rows=tuple(tampered_rows),
        bound_count=computation.account.bound_count + 1,
        contradicted_count=max(0, computation.account.contradicted_count - 1),
    )
    tampered = replace(
        computation,
        account=tampered_account,
        outcome=BaseSourceSetOutcome.PRODUCED,
        source_set_root="sha256:" + ("0" * 64),
    )
    violations = check_finland_base_source_set(bad, tampered)
    assert violations
    assert (
        BaseSourceSetCheckViolation.BOUND_READ_MISMATCH in violations
        or BaseSourceSetCheckViolation.ACCOUNT_ROOT_MISMATCH in violations
        or BaseSourceSetCheckViolation.CLAIM_ROOT_MISMATCH in violations
    )


def test_abridged_gap_withholds_full_work_and_forbids_later_amendment_retrojection() -> None:
    later = "77" * 32
    request = _closed_consolidated_request(
        work_id="1990/1295",
        abridged_gap=True,
        later_amendment_digests=(later,),
    )
    computation = compute_finland_base_source_set(request)
    assert computation.outcome is BaseSourceSetOutcome.WITHHELD
    assert (
        computation.account.frontier_terminal
        is BaseSourceSetFrontierTerminal.SOURCE_GAP_OCCURRENCE
    )
    assert computation.source_set_root is None
    assert check_finland_base_source_set(request, computation) == ()

    # Later amendment digest used as body use must contradict, not close.
    poison_uses = tuple(
        make_selected_base_source_use(
            role=use.role,
            work_id=use.work_id,
            revision_id="rev:later",
            content_digest=later,
        )
        if use.role is BaseSourceRole.BODY_STRUCTURE_EXPRESSION
        else use
        for use in request.selected_uses
    )
    poison_bindings = tuple(
        replace(binding, expected_digest=later, observed_digest=later)
        if binding.role is BaseSourceRole.BODY_STRUCTURE_EXPRESSION
        else binding
        for binding in request.read_bindings
    )
    poison = make_base_source_set_request(
        work_id=request.work_id,
        tip_pin=request.tip_pin,
        selected_uses=poison_uses,
        read_bindings=poison_bindings,
        later_amendment_digests=(later,),
        claimed_scope=BaseSourceSetClaimedScope.FULL_WORK,
    )
    poison_comp = compute_finland_base_source_set(poison)
    assert poison_comp.outcome is BaseSourceSetOutcome.CONTRADICTED
    assert check_finland_base_source_set(poison, poison_comp) == ()


def test_checker_module_does_not_import_producer_or_seed_or_replay() -> None:
    check_path = (
        Path(__file__).resolve().parents[1]
        / "src/lawvm/finland/base_source_set/check.py"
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


def test_land_modules_do_not_call_seed_or_replay_surfaces() -> None:
    package = (
        Path(__file__).resolve().parents[1] / "src/lawvm/finland/base_source_set"
    )
    forbidden_names = {
        "seed_missing_chapters",
        "prepare_replay_plan",
        "CheckedFinlandBaseOrigin",
        "BaseHistoryOrigin",
        "ReplayPlan",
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
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    assert "chapter_seed" not in alias.name, path.name
                    assert "replay_pipeline" not in alias.name, path.name
