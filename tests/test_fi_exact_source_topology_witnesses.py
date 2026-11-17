"""Real-corpus observation witnesses for Finland exact source topology.

``2023/127`` / ``2024/716`` close as ``SourceTopologyProduced`` over retained
AKN structure. ``1990/1295`` withholds with retained structure and no
``1997/29`` retrojection. No CheckedFinlandBaseOrigin / serving cutover.
"""

from lawvm.finland.base_source_set import (
    BaseSourceRole,
    BaseSourceSetFullWorkClaim,
    BaseSourceSetOutcome,
    FinlandBaseSourceReadBinding,
    check_finland_base_source_set,
    compute_finland_base_source_set,
    make_base_source_set_request,
    make_selected_base_source_use,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.exact_source_topology import (
    SourcePopulationChannel,
    SourceRegionKind,
    SourceTopologyOutcome,
    check_finland_exact_source_topology,
    compute_finland_exact_source_topology,
    make_exact_source_topology_request,
)
from lawvm.finland.source_model import content_digest_witness


_TIP_PIN = "fi_exact_source_topology_observation_witness_v0"
_ABRIDGED_GAP_MARKER = b"Puuttuu luvut"


def _poison_body_to_attachments(namespace_uri: str, local_name: str):
    """Module-level poison (0 free vars) for checker __code__ substitution."""
    del namespace_uri
    if local_name == "body":
        return SourceRegionKind.ATTACHMENTS
    if local_name in ("attachments", "schedules"):
        return SourceRegionKind.BODY
    return None


def _bss_for_work(work_id: str, *, later_amendment_id: str | None = None):
    corpus = get_corpus()
    payload = corpus.read_source(work_id)
    assert payload is not None, f"missing archive bytes for {work_id}"
    digest = content_digest_witness(payload).digest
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
        later_digests = (content_digest_witness(later_payload).digest,)
    bss_request = make_base_source_set_request(
        work_id=work_id,
        tip_pin=_TIP_PIN,
        selected_uses=uses,
        read_bindings=bindings,
        later_amendment_digests=later_digests,
    )
    bss = compute_finland_base_source_set(bss_request)
    assert check_finland_base_source_set(bss_request, bss) == ()
    return bss, payload, revision_id


def test_2023_127_exact_source_topology_produces_without_origin_mint() -> None:
    bss, payload, revision_id = _bss_for_work("2023/127")
    assert bss.outcome is BaseSourceSetOutcome.PRODUCED
    request = make_exact_source_topology_request(
        tip_pin=_TIP_PIN,
        bss_computation=bss,
        owned_bytes_by_revision={revision_id: payload},
    )
    computation = compute_finland_exact_source_topology(request)
    assert computation.outcome is SourceTopologyOutcome.PRODUCED
    assert computation.topology_root is not None
    assert computation.account.in_population_count > 3
    assert computation.account.out_of_population_count >= 1  # meta/preface/…
    assert any(
        row.channel is SourcePopulationChannel.IN_POPULATION
        and row.local_name == "body"
        for attempt in computation.account.attempts
        for row in attempt.occurrences
    )
    assert check_finland_exact_source_topology(request, computation).violations == ()


def test_2024_716_replicates_produced_topology_shape() -> None:
    left_bss, left_payload, left_rev = _bss_for_work("2023/127")
    right_bss, right_payload, right_rev = _bss_for_work("2024/716")
    left = compute_finland_exact_source_topology(
        make_exact_source_topology_request(
            tip_pin=_TIP_PIN,
            bss_computation=left_bss,
            owned_bytes_by_revision={left_rev: left_payload},
        )
    )
    right_request = make_exact_source_topology_request(
        tip_pin=_TIP_PIN,
        bss_computation=right_bss,
        owned_bytes_by_revision={right_rev: right_payload},
    )
    right = compute_finland_exact_source_topology(right_request)
    assert right.outcome is SourceTopologyOutcome.PRODUCED
    assert right.topology_root is not None
    assert right.account.attempt_count == left.account.attempt_count
    assert right.account.in_population_count > 3
    assert right.computation_root != left.computation_root
    assert check_finland_exact_source_topology(right_request, right).violations == ()


def test_1990_1295_withholds_with_retained_structure_no_1997_29() -> None:
    bss, payload, revision_id = _bss_for_work(
        "1990/1295", later_amendment_id="1997/29"
    )
    assert bss.outcome is BaseSourceSetOutcome.WITHHELD
    assert (
        bss.account.full_work_claim
        is BaseSourceSetFullWorkClaim.WITHHELD_FRONTIER
    )
    request = make_exact_source_topology_request(
        tip_pin=_TIP_PIN,
        bss_computation=bss,
        owned_bytes_by_revision={revision_id: payload},
    )
    assert request.inherited_bss_gap is True
    computation = compute_finland_exact_source_topology(request)
    assert computation.outcome is SourceTopologyOutcome.WITHHELD
    assert computation.topology_root is None
    # Retained structural evidence over abridged XML may still be present.
    assert computation.account.in_population_count > 0
    assert any(
        attempt.syntax_root is not None for attempt in computation.account.attempts
    )
    assert check_finland_exact_source_topology(request, computation).violations == ()

    # No 1997/29 retrojection into original structural members.
    later_digest = bss.request.later_amendment_digests[0]
    poison_uses = tuple(
        make_selected_base_source_use(
            role=use.role,
            work_id=use.work_id,
            revision_id="rev:1997/29",
            content_digest=later_digest,
        )
        if use.role is BaseSourceRole.BODY_STRUCTURE_EXPRESSION
        else use
        for use in bss.request.selected_uses
    )
    poison_bindings = tuple(
        FinlandBaseSourceReadBinding(
            role=binding.role,
            expected_digest=later_digest
            if binding.role is BaseSourceRole.BODY_STRUCTURE_EXPRESSION
            else binding.expected_digest,
            observed_digest=later_digest
            if binding.role is BaseSourceRole.BODY_STRUCTURE_EXPRESSION
            else binding.observed_digest,
            abridged_gap_marker_present=binding.abridged_gap_marker_present,
            pairing_group=binding.pairing_group,
        )
        for binding in bss.request.read_bindings
    )
    poison_bss = compute_finland_base_source_set(
        make_base_source_set_request(
            work_id=bss.request.work_id,
            tip_pin=_TIP_PIN,
            selected_uses=poison_uses,
            read_bindings=poison_bindings,
            later_amendment_digests=bss.request.later_amendment_digests,
        )
    )
    assert poison_bss.outcome is BaseSourceSetOutcome.CONTRADICTED
    later_payload = get_corpus().read_source("1997/29")
    assert later_payload is not None
    poison_topo = make_exact_source_topology_request(
        tip_pin=_TIP_PIN,
        bss_computation=poison_bss,
        owned_bytes_by_revision={
            "rev:1997/29": later_payload,
            revision_id: payload,
        },
    )
    poison_comp = compute_finland_exact_source_topology(poison_topo)
    # BSS contradicted + mixed bytes must not yield Produced topology.
    assert poison_comp.outcome is not SourceTopologyOutcome.PRODUCED


def test_hostile_missing_revision_denominator_and_shared_dispatch_independence() -> None:
    """Witness-level hostiles for selected-revision totality and region independence."""
    import lawvm.finland.exact_source_topology.check as checker
    import lawvm.finland.exact_source_topology.compute as producer
    import lawvm.finland.exact_source_topology.population as population
    from lawvm.finland.exact_source_topology import (
        ExactSourceTopologyCheckViolation,
        SourceRegionKind,
        admit_finland_frozen_source_syntax,
        check_finland_exact_source_topology,
    )
    from lawvm.finland.exact_source_topology.syntax import FrozenSyntaxAdmissionKind

    # Shared executable region dispatch must not exist.
    assert not hasattr(population, "carrier_region_kind")
    assert (
        producer._producer_carrier_region_kind
        is not checker._checker_carrier_region_kind
    )

    # Real Produced witness still closes under the repaired checker.
    bss, payload, revision_id = _bss_for_work("2023/127")
    request = make_exact_source_topology_request(
        tip_pin=_TIP_PIN,
        bss_computation=bss,
        owned_bytes_by_revision={revision_id: payload},
    )
    computation = compute_finland_exact_source_topology(request)
    assert computation.outcome is SourceTopologyOutcome.PRODUCED
    assert check_finland_exact_source_topology(request, computation).violations == ()

    # Capacity vs malformed classification stays distinct on the freezer.
    deep = b"<act><body>" + b"<x>" * 300 + b"</x>" * 300 + b"</body></act>"
    assert (
        admit_finland_frozen_source_syntax(deep).kind
        is FrozenSyntaxAdmissionKind.UNAVAILABLE_RESOURCE
    )
    assert (
        admit_finland_frozen_source_syntax(b"<act><body>").kind
        is FrozenSyntaxAdmissionKind.WITHHELD_MALFORMED
    )

    # Poisoning checker region dispatch must reject the honest Produced account.
    section = next(
        row
        for attempt in computation.account.attempts
        for row in attempt.occurrences
        if row.local_name == "section"
    )
    assert section.region in {
        SourceRegionKind.BODY,
        SourceRegionKind.ATTACHMENTS,
    }
    old_code = checker._checker_carrier_region_kind.__code__
    try:
        checker._checker_carrier_region_kind.__code__ = (
            _poison_body_to_attachments.__code__
        )
        violations = check_finland_exact_source_topology(request, computation).violations
        assert violations
        assert (
            ExactSourceTopologyCheckViolation.REGION_MISMATCH in violations
            or ExactSourceTopologyCheckViolation.OCCURRENCE_MISMATCH in violations
            or ExactSourceTopologyCheckViolation.ATTEMPT_SHAPE_MISMATCH in violations
        )
    finally:
        checker._checker_carrier_region_kind.__code__ = old_code
