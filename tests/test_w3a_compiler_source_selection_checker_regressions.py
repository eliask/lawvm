"""Maintained regressions for Astra C0 F1–F5 selected-use / universe checks."""

from dataclasses import replace

import pytest

from lawvm.core.source_read_result import SourceReadProduced
from lawvm.finland.compiler_source_selection import (
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0,
    PinnedUniverseMember,
    PinnedUniverseViolation,
    SelectedSourceAttemptOutcome,
    SelectedSourceReadAttempt,
    SelectionCheckViolation,
    SelectionSetOutcome,
    admit_selected_compiler_source_from_staged_store,
    bind_selected_source_read,
    build_pinned_candidate_universe,
    check_compiler_source_selection,
    check_pinned_candidate_universe,
    check_selected_compiler_source_input,
    check_selected_source_read_binding,
    make_selected_source_read_request,
    primary_selected_use,
    reviewed_farchive_revision_id,
    select_compiler_sources,
)
from lawvm.finland.compiler_source_selection.check_compiler_source_input import (
    CompilerSourceInputCheckViolation,
)
from lawvm.finland.compiler_source_selection.check_selected_read import (
    SelectedReadCheckViolation,
)
from lawvm.finland.corpus import get_corpus_store
from lawvm.finland.source_history_qualification import (
    FI_2026_87_AFFECTING_RAW_WITNESS_HASH,
)
from lawvm.finland.source_model import content_digest_witness


_PRIMARY_DIGEST = FI_2026_87_AFFECTING_RAW_WITNESS_HASH.removeprefix("sha256:")
_REPLICATION_DIGEST = "5d3740a6cf311a05064ad4da902404502dcaac89193eded76de23ac3cd41de48"


def _closed_member(amendment_id: str, digest: str) -> PinnedUniverseMember:
    return PinnedUniverseMember(
        amendment_id=amendment_id,
        edge_kind="amends",
        archive_present=True,
        revision_id=reviewed_farchive_revision_id(digest),
        content_digest=digest,
        expression_language="fi",
    )


@pytest.mark.parametrize(
    ("profile", "amendment_id", "digest"),
    (
        (FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0, "2026/87", _PRIMARY_DIGEST),
        (FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0, "2026/100", _REPLICATION_DIGEST),
    ),
)
def test_closed_tip_historical_declaration_accepts_and_refuses_negatives(
    profile, amendment_id: str, digest: str
) -> None:
    tip = profile.claim.tip_pin
    good = _closed_member(amendment_id, digest)
    good_u = build_pinned_candidate_universe(profile, members=(good,), tip_pin=tip)
    assert check_pinned_candidate_universe(good_u) == ()
    good_sel = select_compiler_sources(good_u)
    assert good_sel.outcome is SelectionSetOutcome.PRODUCED
    assert good_sel.selected_set is not None

    invented = replace(good, revision_id="invented-historical-label")
    invented_u = build_pinned_candidate_universe(
        profile, members=(invented,), tip_pin=tip
    )
    invented_v = check_pinned_candidate_universe(invented_u)
    assert PinnedUniverseViolation.REVIEWED_REVISION_MISMATCH in invented_v
    invented_sel = select_compiler_sources(invented_u)
    assert invented_sel.outcome is SelectionSetOutcome.CONTRADICTED
    assert invented_sel.selected_set is None

    wrong_digest = replace(good, content_digest="0" * 64)
    wrong_u = build_pinned_candidate_universe(
        profile, members=(wrong_digest,), tip_pin=tip
    )
    assert (
        PinnedUniverseViolation.REVIEWED_DIGEST_MISMATCH
        in check_pinned_candidate_universe(wrong_u)
    )


def test_negative_account_cannot_carry_positive_selected_set_root() -> None:
    tip = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.tip_pin
    member = _closed_member("2026/87", _PRIMARY_DIGEST)
    universe = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
        members=(member,),
        tip_pin=tip,
    )
    produced = select_compiler_sources(universe)
    assert produced.selected_set is not None

    refused_req = replace(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
        claim=replace(
            FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim,
            currentness_required=True,
        ),
    )
    refused_u = build_pinned_candidate_universe(
        refused_req, members=(member,), tip_pin=tip
    )
    refused = select_compiler_sources(refused_u)
    assert refused.outcome is SelectionSetOutcome.CONTRADICTED
    assert refused.selected_set is None
    assert check_compiler_source_selection(refused_u, refused) == ()

    forged = replace(
        refused,
        account=replace(
            refused.account,
            selected_set_root=produced.selected_set.selected_set_root,
        ),
    )
    assert (
        SelectionCheckViolation.ACCOUNT_SET_ROOT_MISMATCH
        in check_compiler_source_selection(refused_u, forged)
    )


def test_request_only_role_substitution_named_violations() -> None:
    tip = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.tip_pin
    member = _closed_member("2026/87", _PRIMARY_DIGEST)
    universe = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
        members=(member,),
        tip_pin=tip,
    )
    selection = select_compiler_sources(universe)
    assert selection.selected_set is not None
    use = primary_selected_use(selection.selected_set)
    request = make_selected_source_read_request(use)
    forged_use = replace(use, role="comparison_source")
    forged_request = replace(request, selected_use=forged_use)
    account = bind_selected_source_read(
        forged_request,
        (
            SelectedSourceReadAttempt(
                replica_id="replica-a",
                selected_amendment_id=use.selected_amendment_id,
                expected_digest=use.content_digest,
                observed_digest=use.content_digest,
                outcome=SelectedSourceAttemptOutcome.PRODUCED,
            ),
        ),
    )
    read_violations = check_selected_source_read_binding(account)
    assert SelectedReadCheckViolation.REQUEST_ROOT_NOT_FROM_FIELDS in read_violations

    store = get_corpus_store()
    staged = store.read_source_staged("2026/87")
    if not isinstance(staged.value, SourceReadProduced):
        pytest.skip("2026/87 not present in local farchive")
    admission = admit_selected_compiler_source_from_staged_store(store, request)
    assert admission.input_computation.input is not None
    forged_account = replace(admission.input_computation.read_account, request=forged_request)
    forged_comp = replace(
        admission.input_computation,
        read_account=forged_account,
    )
    input_violations = check_selected_compiler_source_input(
        forged_comp,
        owned_bytes=admission.input_computation.input.owned_bytes,
        source_witness=admission.input_computation.input.source_witness,
    )
    assert (
        CompilerSourceInputCheckViolation.SELECTED_USE_FIELD_MISMATCH in input_violations
    )


def test_request_only_requirement_id_substitution_named_violations() -> None:
    tip = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.tip_pin
    member = _closed_member("2026/87", _PRIMARY_DIGEST)
    universe = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
        members=(member,),
        tip_pin=tip,
    )
    selection = select_compiler_sources(universe)
    assert selection.selected_set is not None
    use = primary_selected_use(selection.selected_set)
    request = make_selected_source_read_request(use)
    forged_use = replace(use, requirement_id="req:forged")
    forged_request = replace(request, selected_use=forged_use)
    account = bind_selected_source_read(
        forged_request,
        (
            SelectedSourceReadAttempt(
                replica_id="replica-a",
                selected_amendment_id=use.selected_amendment_id,
                expected_digest=use.content_digest,
                observed_digest=use.content_digest,
                outcome=SelectedSourceAttemptOutcome.PRODUCED,
            ),
        ),
    )
    assert (
        SelectedReadCheckViolation.REQUEST_ROOT_NOT_FROM_FIELDS
        in check_selected_source_read_binding(account)
    )
