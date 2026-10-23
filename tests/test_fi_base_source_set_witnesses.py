"""Real-corpus observation witnesses for Finland base-source-set.

Closes declared roles/compartments for ``2023/127`` and ``2024/716`` as
observation-only accounts. ``1990/1295`` must withhold full-work claim.
Does not call chapter seed, replay, timeline, PIT, or mint CheckedFinlandBaseOrigin.
"""

import hashlib

from lawvm.finland.base_source_set import (
    BaseSourceRole,
    BaseSourceSetFullWorkClaim,
    BaseSourceSetFrontierTerminal,
    BaseSourceSetOutcome,
    FinlandBaseSourceReadBinding,
    check_finland_base_source_set,
    compute_finland_base_source_set,
    make_base_source_set_request,
    make_selected_base_source_use,
)
from lawvm.finland.corpus import get_corpus


_TIP_PIN = "fi_base_source_set_observation_witness_v0"
_ABRIDGED_GAP_MARKER = b"Puuttuu luvut"


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _request_for_work(work_id: str, *, later_amendment_id: str | None = None):
    corpus = get_corpus()
    payload = corpus.read_source(work_id)
    assert payload is not None, f"missing archive bytes for {work_id}"
    digest = _digest(payload)
    abridged = _ABRIDGED_GAP_MARKER in payload
    revision_id = f"rev:farchive:{work_id}:{digest[:16]}"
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
            abridged_gap_marker_present=abridged,
            pairing_group="consolidated_akn",
        )
        for role in roles
    )
    later_digests: tuple[str, ...] = ()
    if later_amendment_id is not None:
        later_payload = corpus.read_source(later_amendment_id)
        assert later_payload is not None
        later_digests = (_digest(later_payload),)
    return make_base_source_set_request(
        work_id=work_id,
        tip_pin=_TIP_PIN,
        selected_uses=uses,
        read_bindings=bindings,
        later_amendment_digests=later_digests,
    )


def test_2023_127_observation_source_set_closes_without_genesis_claim() -> None:
    request = _request_for_work("2023/127")
    computation = compute_finland_base_source_set(request)
    assert computation.outcome is BaseSourceSetOutcome.PRODUCED
    assert computation.source_set_root is not None
    assert (
        computation.account.full_work_claim
        is BaseSourceSetFullWorkClaim.NOT_CLAIMED
    )
    assert (
        computation.account.frontier_terminal
        is BaseSourceSetFrontierTerminal.NONE
    )
    assert computation.account.bound_count >= 3
    assert check_finland_base_source_set(request, computation) == ()


def test_2024_716_replicates_closed_observation_shape() -> None:
    primary = compute_finland_base_source_set(_request_for_work("2023/127"))
    replica = compute_finland_base_source_set(_request_for_work("2024/716"))
    assert replica.outcome is BaseSourceSetOutcome.PRODUCED
    assert replica.source_set_root is not None
    assert (
        replica.account.full_work_claim is BaseSourceSetFullWorkClaim.NOT_CLAIMED
    )
    # Family replication: same terminal algebra / counts shape, not id hard-code.
    assert replica.account.declared_role_count == primary.account.declared_role_count
    assert (
        replica.account.declared_compartment_count
        == primary.account.declared_compartment_count
    )
    assert replica.account.bound_count == primary.account.bound_count
    assert (
        replica.account.not_applicable_count
        == primary.account.not_applicable_count
    )
    assert (
        replica.account.frontier_terminal
        is BaseSourceSetFrontierTerminal.NONE
    )
    assert check_finland_base_source_set(
        _request_for_work("2024/716"), replica
    ) == ()
    # Distinct works must not collapse to identical claim roots.
    assert replica.claim_root != primary.claim_root


def test_1990_1295_withholds_full_work_and_rejects_1997_29_retrojection() -> None:
    request = _request_for_work("1990/1295", later_amendment_id="1997/29")
    assert any(
        binding.abridged_gap_marker_present for binding in request.read_bindings
    )
    assert request.later_amendment_digests
    computation = compute_finland_base_source_set(request)
    assert computation.outcome is BaseSourceSetOutcome.WITHHELD
    assert computation.source_set_root is None
    assert (
        computation.account.frontier_terminal
        is BaseSourceSetFrontierTerminal.SOURCE_GAP_OCCURRENCE
    )
    assert (
        computation.account.full_work_claim
        is BaseSourceSetFullWorkClaim.WITHHELD_FRONTIER
    )
    assert check_finland_base_source_set(request, computation) == ()

    later = request.later_amendment_digests[0]
    poison_uses = tuple(
        make_selected_base_source_use(
            role=use.role,
            work_id=use.work_id,
            revision_id="rev:1997/29",
            content_digest=later,
        )
        if use.role is BaseSourceRole.BODY_STRUCTURE_EXPRESSION
        else use
        for use in request.selected_uses
    )
    poison_bindings = tuple(
        FinlandBaseSourceReadBinding(
            role=binding.role,
            expected_digest=later
            if binding.role is BaseSourceRole.BODY_STRUCTURE_EXPRESSION
            else binding.expected_digest,
            observed_digest=later
            if binding.role is BaseSourceRole.BODY_STRUCTURE_EXPRESSION
            else binding.observed_digest,
            abridged_gap_marker_present=binding.abridged_gap_marker_present,
            pairing_group=binding.pairing_group,
        )
        for binding in request.read_bindings
    )
    poison = make_base_source_set_request(
        work_id=request.work_id,
        tip_pin=request.tip_pin,
        selected_uses=poison_uses,
        read_bindings=poison_bindings,
        later_amendment_digests=request.later_amendment_digests,
    )
    poison_comp = compute_finland_base_source_set(poison)
    assert poison_comp.outcome is BaseSourceSetOutcome.CONTRADICTED
    assert poison_comp.source_set_root is None
    assert check_finland_base_source_set(poison, poison_comp) == ()
