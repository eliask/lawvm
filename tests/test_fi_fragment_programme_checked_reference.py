"""Checked reference for the plain-section fragment programme.

Original ``2023/127`` readiness opt-in is cited. The composition account stays
without a checked origin. ``2024/716`` and abridged ``1990/1295`` stay withheld.
The reference authorizes no mutation and is not a full-work origin.
"""

from dataclasses import dataclass, replace

import pytest

from lawvm.finland.enactment_genesis import (
    FragmentCompositionOutcome,
    FragmentProgrammeCitationBlocker,
    FragmentProgrammeCitationOutcome,
    FragmentProgrammeReferenceCheckViolation,
    check_fragment_programme_checked_reference as check_entry,
    compute_finland_body_fragment_composition,
)
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    ProgrammeClosureOutcome,
)
from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import (
    _reference_root,
    _stored_reference_payload,
    cite_fragment_programme_checked_reference as cite_entry,
)
from lawvm.finland.enactment_genesis.fragment_programme_claims import (
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
)
from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
    SECTION_EID_ATTR,
    index_syntax_units,
)
from tests.test_fi_enactment_genesis_witnesses import (
    _bss_and_bytes_for_work,
    _genesis_for_produced_bss,
)



def cite_fragment_programme_checked_reference(request):
    """Preserve the explicit historical J3 artifact and receiving route."""
    return cite_entry(request, checked_account_profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY)


def check_fragment_programme_checked_reference(request, reference, genesis, composition):
    return check_entry(request, reference, genesis, composition, checked_account_profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY)

_ORIGINAL_REVISION = "rev:farchive:2023/127:7e63b4f72a67c558"
_PLAIN_BANK_EIDS = ("sec_2", "sec_3", "sec_4", "sec_8", "sec_9")
_PLAIN_BUILDER_UNSUPPORTED = (
    f"{_ORIGINAL_REVISION}:u://0/3/0/0",
    f"{_ORIGINAL_REVISION}:u://0/3/0/4",
    f"{_ORIGINAL_REVISION}:u://0/3/0/5",
    f"{_ORIGINAL_REVISION}:u://0/3/0/6",
)


def _request_for(work_id: str):
    bss, payload, revision_id = _bss_and_bytes_for_work(work_id)
    request, genesis = _genesis_for_produced_bss(bss, payload, revision_id)
    return request, genesis


def _readiness_composition(request, genesis):
    """The composition the checker reads. A forged subject is not an argument."""
    return compute_finland_body_fragment_composition(
        request,
        observation_genesis=genesis,
        checked_account_profile_id=(
            FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
        ),
    )


def _with_rehashed_root(reference, **changes):
    rewritten = replace(reference, **changes)
    return replace(
        rewritten,
        reference_root=_reference_root(_stored_reference_payload(rewritten)),
    )


def _section_eids(request, occurrence_ids: tuple[str, ...]) -> tuple[str, ...]:
    by_revision = {
        item.revision_id: item
        for item in request.revision_syntax_bindings
        if item.syntax is not None
    }
    eids: list[str] = []
    for occurrence_id in occurrence_ids:
        revision_id, unit_path = occurrence_id.split(":u://", 1)
        units = index_syntax_units(by_revision[revision_id].syntax)
        eids.append(dict(units["u://" + unit_path].attributes)[SECTION_EID_ATTR])
    return tuple(eids)


def test_plain_builder_frontier_is_the_richer_source_shapes() -> None:
    """The four excluded sections are richer than a leaf paragraph.

    sec_1 has an inline ``i``. sec_5 is an intro plus numbered paragraphs.
    sec_6 and sec_7 each have a lead paragraph and a table. sec_2, which the
    plain builder emits, has a leaf paragraph. The plain account still leaves
    those four unsupported. The citation consumes them only through the
    bound membership root.
    """
    import xml.etree.ElementTree as ET

    _bss, payload, _revision_id = _bss_and_bytes_for_work("2023/127")
    root = ET.fromstring(payload)

    def _local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    def _section(eid: str) -> ET.Element:
        found = next(
            elem for elem in root.iter() if _local(elem.tag) == "section" and elem.attrib.get("eId") == eid
        )
        return found

    def _content_child_names(eid: str) -> tuple[str, ...]:
        subsection = next(child for child in list(_section(eid)) if _local(child.tag) == "subsection")
        content = next(child for child in list(subsection) if _local(child.tag) == "content")
        return tuple(_local(child.tag) for child in list(content))

    assert _content_child_names("sec_1") == ("p",)
    paragraph = next(child for child in list(_section("sec_1").iter()) if _local(child.tag) == "p")
    assert tuple(_local(child.tag) for child in list(paragraph)) == ("i",)
    subsection = next(child for child in list(_section("sec_5")) if _local(child.tag) == "subsection")
    assert tuple(_local(child.tag) for child in list(subsection))[:2] == ("intro", "paragraph")
    assert _content_child_names("sec_6") == ("p", "table")
    assert _content_child_names("sec_7") == ("p", "table")
    assert _content_child_names("sec_2") == ("p",)
    admitted = next(child for child in list(_section("sec_2").iter()) if _local(child.tag) == "p")
    assert list(admitted) == []


def test_native_2023_127_fragment_is_cited_and_full_work_origin_stays_unset() -> None:
    request, genesis = _request_for("2023/127")
    assert all(
        row.unresolved_temporal_applicability for row in genesis.bounded_plain_section_content_bank.contributions
    )
    reference = cite_fragment_programme_checked_reference(request)
    assert reference.outcome is FragmentProgrammeCitationOutcome.CITED
    assert reference.blockers == ()
    assert reference.full_work_checked_origin is None
    assert reference.authorizes_mutation is False
    assert reference.work_id == "2023/127"
    assert reference.calendar_dates == ("2023-01-31",)
    assert reference.temporal_projections
    assert {row.claim_kind for row in reference.temporal_projections} == {"source_fixed_date_retained"}
    assert reference.grouping_dependency_disposition == "evidenced_empty_na"
    assert reference.unsupported_plain_section_occurrence_ids == ()
    membership = genesis.original_content_membership
    assert membership is not None
    assert reference.consumed_original_content_population_root == membership.population_root
    assert tuple(row.section_eid for row in membership.members) == (
        "sec_1",
        "sec_5",
        "sec_6",
        "sec_7",
    )
    assert {row.section_occurrence_id for row in membership.members} == set(
        _PLAIN_BUILDER_UNSUPPORTED
    )
    assert tuple(
        row.source_section_eid for row in genesis.bounded_plain_section_content_bank.contributions
    ) == _PLAIN_BANK_EIDS
    assert reference.observation_full_work_claim == "FullWorkGenesisObservationOnly"
    assert "2023-01-26" not in reference.calendar_dates
    assert all(
        row.unresolved_temporal_applicability for row in genesis.bounded_plain_section_content_bank.contributions
    )

    opted = _readiness_composition(request, genesis)
    assert check_fragment_programme_checked_reference(
        request, reference, genesis, opted
    ) == ()
    plain = compute_finland_body_fragment_composition(request, observation_genesis=genesis)
    assert opted.outcome is FragmentCompositionOutcome.PRODUCED
    assert opted.cut4.outcome is ProgrammeClosureOutcome.PRODUCED
    assert opted.account.checked_finland_base_origin is None
    assert opted.account.checked_fragment_reference is None
    assert opted.account.legal_state_value is None
    assert opted.account.base_history_origin is None
    assert opted.fpcp is not None
    assert reference.fpcp_account_root == opted.fpcp.account.account_root
    assert opted.source_owned_closure.closed is False
    assert opted.source_owned_closure.named_residuals == ()
    assert plain.outcome is FragmentCompositionOutcome.PRODUCED
    assert plain.account.checked_finland_base_origin is None
    assert plain.source_owned_closure.checked_finland_base_origin is None
    assert plain.source_owned_closure.claims_effective_state is False

    forged = replace(reference, reference_root="sha256:" + "0" * 64)
    assert check_fragment_programme_checked_reference(
        request, forged, genesis, opted
    ) != ()

    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        attach_independently_checked_programme,
        consume_whole_work_original,
    )

    received = consume_whole_work_original(genesis)
    assert attach_independently_checked_programme(
        request, received, reference, genesis, opted,
        checked_account_profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
    ).checked_programme == reference
    rewritten_grouping = _with_rehashed_root(
        reference,
        grouping_dependency_evidence_root="sha256:" + "cd" * 32,
    )
    assert rewritten_grouping.reference_root != reference.reference_root
    assert check_fragment_programme_checked_reference(
        request, rewritten_grouping, genesis, opted
    ) == (FragmentProgrammeReferenceCheckViolation.REFERENCE_MISMATCH,)
    assert (
        attach_independently_checked_programme(
            request, received, rewritten_grouping, genesis, opted,
            checked_account_profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
        ).checked_programme
        is None
    )
    wrong_work = _with_rehashed_root(reference, work_id="2024/716")
    assert check_fragment_programme_checked_reference(
        request, wrong_work, genesis, opted
    ) == (FragmentProgrammeReferenceCheckViolation.REFERENCE_MISMATCH,)
    rewritten_fpcp = _with_rehashed_root(
        reference,
        fpcp_account_root="sha256:" + "ab" * 32,
    )
    assert check_fragment_programme_checked_reference(
        request, rewritten_fpcp, genesis, opted
    ) == (FragmentProgrammeReferenceCheckViolation.REFERENCE_MISMATCH,)
    minted = replace(reference)
    object.__setattr__(minted, "full_work_checked_origin", "minted")
    object.__setattr__(
        minted,
        "reference_root",
        _reference_root(_stored_reference_payload(minted)),
    )
    assert FragmentProgrammeReferenceCheckViolation.FULL_WORK_ORIGIN_MINTED in (
        check_fragment_programme_checked_reference(request, minted, genesis, opted)
    )


def test_checker_does_not_call_the_citer(monkeypatch: pytest.MonkeyPatch) -> None:
    request, genesis = _request_for("2023/127")
    reference = cite_fragment_programme_checked_reference(request)
    composition = _readiness_composition(request, genesis)

    def _boom(*_args, **_kwargs):
        raise AssertionError("citer called")

    monkeypatch.setattr(
        "lawvm.finland.enactment_genesis.fragment_programme_checked_reference"
        ".cite_fragment_programme_checked_reference",
        _boom,
    )
    monkeypatch.setattr(
        "lawvm.finland.enactment_genesis.fragment_programme_checked_reference"
        "._cite_from_request",
        _boom,
    )
    monkeypatch.setattr(
        "lawvm.finland.enactment_genesis.fragment_programme_checked_reference"
        ".compute_finland_body_fragment_composition",
        _boom,
    )
    monkeypatch.setattr(
        "lawvm.finland.enactment_genesis.body_fragment_composition"
        ".compute_finland_body_fragment_composition",
        _boom,
    )
    assert cite_entry is not _boom
    assert check_fragment_programme_checked_reference(
        request, reference, genesis, composition
    ) == ()


def test_unready_and_abridged_works_stay_withheld() -> None:
    for work_id in ("2024/716", "1990/1295"):
        request, genesis = _request_for(work_id)
        reference = cite_fragment_programme_checked_reference(request)
        composition = _readiness_composition(request, genesis)
        assert reference.outcome is FragmentProgrammeCitationOutcome.WITHHELD
        assert reference.full_work_checked_origin is None
        assert reference.authorizes_mutation is False
        assert reference.calendar_dates == ()
        assert reference.temporal_projections == ()
        assert FragmentProgrammeCitationBlocker.COMPOSITION_NOT_PRODUCED in (reference.blockers)
        assert check_fragment_programme_checked_reference(
            request, reference, genesis, composition
        ) == ()


def test_one_citation_checks_the_ready_account_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """The citation checks one account once. A later receive checks again.

    The checked-account predicate still recomputes. This does not cache that
    result or mint a full-work origin. Membership consumption is a separate
    population root on the same citation.
    """
    import traceback

    import lawvm.finland.enactment_genesis.fragment_programme_claims as claims
    from lawvm.finland.enactment_genesis.account import FinlandEnactmentGenesisComputation
    from lawvm.finland.enactment_genesis.request import FinlandEnactmentGenesisRequest

    @dataclass(frozen=True)
    class _ObservedCitationCall:
        """One atomic actual citation-check call retained for the receiving consumer."""

        account: claims.FragmentProgrammeClaimAccount
        request: FinlandEnactmentGenesisRequest
        genesis: FinlandEnactmentGenesisComputation
        cut2_account_root: str
        ordered_contribution_keys: tuple[str, ...]

    real = claims.check_fragment_programme_claims
    citation_roots: list[str] = []
    captured: _ObservedCitationCall | None = None
    receiving = False
    receive_roots: list[str] = []

    def wrapped(*args, **kwargs):
        nonlocal captured
        names = [frame.name for frame in traceback.extract_stack()[:-1]]
        account = args[2]
        direct = names[-1] == "_receive_exact_claim_account"
        if direct and "fragment_programme_citation_subject" in names:
            citation_roots.append(account.account_root)
            captured = _ObservedCitationCall(
                account=args[2],
                request=args[0],
                genesis=args[1],
                cut2_account_root=kwargs["cut2_account_root"],
                ordered_contribution_keys=kwargs["ordered_contribution_keys"],
            )
        elif receiving and names[-1] == "shared_exact_checked_account_ready":
            receive_roots.append(account.account_root)
        return real(*args, **kwargs)

    request, _genesis = _request_for("2023/127")
    monkeypatch.setattr(claims, "check_fragment_programme_claims", wrapped)
    reference = cite_fragment_programme_checked_reference(request)
    assert reference.outcome is FragmentProgrammeCitationOutcome.CITED
    assert reference.full_work_checked_origin is None
    assert reference.authorizes_mutation is False
    assert citation_roots == [reference.fpcp_account_root]
    receiving = True
    assert captured is not None
    ready = claims.shared_exact_checked_account_ready(
        captured.account,
        (),
        captured.request,
        captured.genesis,
        cut2_account_root=captured.cut2_account_root,
        ordered_contribution_keys=captured.ordered_contribution_keys,
    )
    assert ready is True
    assert receive_roots == [reference.fpcp_account_root]


def test_missing_content_family_stays_withheld_and_unsupported() -> None:
    """An original that lacks one family does not consume the membership root.

    The citation stays withheld. The richer sections stay
    ``unsupported_shape``. This request is not archive ``2023/127``.
    """
    from lawvm.finland.enactment_genesis import compute_finland_enactment_genesis
    from lawvm.finland.enactment_genesis.account import (
        GenesisMemberTerminal,
        genesis_claim_root_for,
        programme_root_for,
    )
    from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import (
        assemble_fragment_programme_checked_reference,
        bound_original_content_population_root,
    )
    from tests.test_fi_enactment_genesis import (
        _closed_bss,
        _genesis_request,
        _richer_original_sections_payload,
    )

    incomplete = _richer_original_sections_payload(include_exclusion=False)
    bss, raw, revision_id = _closed_bss(payload=incomplete, work_id="2099/1")
    request = _genesis_request(bss, raw, revision_id)
    incomplete_genesis = compute_finland_enactment_genesis(request)
    reference = cite_fragment_programme_checked_reference(request)
    incomplete_composition = _readiness_composition(request, incomplete_genesis)
    assert reference.outcome is FragmentProgrammeCitationOutcome.WITHHELD
    assert reference.full_work_checked_origin is None
    assert reference.authorizes_mutation is False
    assert reference.consumed_original_content_population_root is None
    assert reference.unsupported_plain_section_occurrence_ids
    assert _section_eids(request, reference.unsupported_plain_section_occurrence_ids) == (
        "sec_1",
        "sec_6",
        "sec_7",
    )
    assert check_fragment_programme_checked_reference(
        request, reference, incomplete_genesis, incomplete_composition
    ) == ()

    complete = _richer_original_sections_payload(include_exclusion=True)
    bss, raw, revision_id = _closed_bss(payload=complete, work_id="2099/1")
    request = _genesis_request(bss, raw, revision_id)
    genesis = compute_finland_enactment_genesis(request)
    assert genesis.original_content_membership is not None
    cited = cite_fragment_programme_checked_reference(request)
    assert cited.full_work_checked_origin is None
    assert cited.authorizes_mutation is False
    assert cited.consumed_original_content_population_root == (
        genesis.original_content_membership.population_root
    )
    assert cited.unsupported_plain_section_occurrence_ids == ()
    assert cited.consumed_original_content_population_root != (
        reference.consumed_original_content_population_root
    )
    assert check_fragment_programme_checked_reference(
        request, cited, genesis, _readiness_composition(request, genesis)
    ) == ()

    member_roots = tuple(
        row.member_root
        for row in genesis.account.members
        if row.terminal is GenesisMemberTerminal.COMPILED_GENESIS_OCCURRENCE
    )
    interpretation_root = (
        genesis.elaboration.account.interpretation_observation.observation_root
    )
    bank_root = genesis.bounded_plain_section_content_bank.bank_root
    unbound_programme = programme_root_for(
        request_root=request.request_root,
        account_root=genesis.account.account_root,
        outcome=genesis.outcome,
        member_roots=member_roots,
        bss_source_set_root=request.bound_bss_source_set_root,
        bss_claim_root=request.bound_bss_claim_root,
        interpretation_observation_root=interpretation_root,
        bounded_content_bank_root=bank_root,
        full_original_content_population_root=None,
    )
    unbound_claim = genesis_claim_root_for(
        request_root=request.request_root,
        outcome=genesis.outcome,
        account_root=genesis.account.account_root,
        programme_root=unbound_programme,
        interpretation_observation_root=interpretation_root,
        bounded_content_bank_root=bank_root,
        full_work_claim=genesis.account.full_work_claim,
        full_original_content_population_root=None,
    )
    unbound = replace(
        genesis,
        programme_root=unbound_programme,
        claim_root=unbound_claim,
    )
    assert bound_original_content_population_root(unbound) is None
    composition = compute_finland_body_fragment_composition(
        request,
        observation_genesis=genesis,
    )
    refused = assemble_fragment_programme_checked_reference(request, unbound, composition)
    assert refused.consumed_original_content_population_root is None
    assert refused.unsupported_plain_section_occurrence_ids
    assert set(refused.unsupported_plain_section_occurrence_ids) == {
        row.section_occurrence_id for row in genesis.original_content_membership.members
    }


def test_mutation_and_full_work_mint_are_rejected() -> None:
    request, _genesis = _request_for("2023/127")
    reference = cite_fragment_programme_checked_reference(request)
    with pytest.raises(ValueError, match="mutation_not_authorized"):
        replace(reference, authorizes_mutation=True)
    with pytest.raises(ValueError, match="full_work_checked_origin_minted"):
        replace(reference, full_work_checked_origin="minted")
