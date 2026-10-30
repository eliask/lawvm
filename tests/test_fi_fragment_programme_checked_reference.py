"""Checked reference for the plain-section fragment programme.

Original ``2023/127`` readiness opt-in is cited. The composition account stays
without a checked origin. ``2024/716`` and abridged ``1990/1295`` stay withheld.
The reference authorizes no mutation and is not a full-work origin.
"""

from dataclasses import replace

import pytest

from lawvm.finland.enactment_genesis import (
    FragmentCompositionOutcome,
    FragmentProgrammeCitationBlocker,
    FragmentProgrammeCitationOutcome,
    check_fragment_programme_checked_reference,
    cite_fragment_programme_checked_reference,
    compute_finland_body_fragment_composition,
)
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    ProgrammeClosureOutcome,
)
from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import (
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


def _section_eids(request, occurrence_ids: tuple[str, ...]) -> tuple[str, ...]:
    binding = next(
        item
        for item in request.revision_syntax_bindings
        if item.revision_id == _ORIGINAL_REVISION and item.syntax is not None
    )
    units = index_syntax_units(binding.syntax)
    eids: list[str] = []
    for occurrence_id in occurrence_ids:
        unit = units[occurrence_id[occurrence_id.index("u://") :]]
        eid = dict(unit.attributes)[SECTION_EID_ATTR]
        eids.append(eid)
    return tuple(eids)


def test_plain_builder_frontier_is_the_richer_source_shapes() -> None:
    """The four excluded sections are richer than a leaf paragraph.

    sec_1 has an inline ``i``. sec_5 is an intro plus numbered paragraphs.
    sec_6 and sec_7 each have a lead paragraph and a table. sec_2, which the
    plain builder emits, has a leaf paragraph. This reference does not
    consume the existing inline, multi-paragraph, or table families.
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
    assert reference.unsupported_plain_section_occurrence_ids == _PLAIN_BUILDER_UNSUPPORTED
    assert _section_eids(request, reference.unsupported_plain_section_occurrence_ids) == (
        "sec_1",
        "sec_5",
        "sec_6",
        "sec_7",
    )
    assert tuple(
        row.source_section_eid for row in genesis.bounded_plain_section_content_bank.contributions
    ) == _PLAIN_BANK_EIDS
    assert reference.observation_full_work_claim == "FullWorkGenesisObservationOnly"
    assert check_fragment_programme_checked_reference(request, reference) == ()
    assert all(
        row.unresolved_temporal_applicability for row in genesis.bounded_plain_section_content_bank.contributions
    )

    opted = compute_finland_body_fragment_composition(
        request,
        observation_genesis=genesis,
        checked_account_profile_id=(FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY),
    )
    plain = compute_finland_body_fragment_composition(request, observation_genesis=genesis)
    assert opted.outcome is FragmentCompositionOutcome.PRODUCED
    assert opted.cut4.outcome is ProgrammeClosureOutcome.PRODUCED
    assert opted.account.checked_finland_base_origin is None
    assert opted.account.checked_fragment_reference is None
    assert opted.account.legal_state_value is None
    assert opted.account.base_history_origin is None
    assert opted.fpcp is not None
    assert reference.fpcp_account_root == opted.fpcp.account.account_root
    assert plain.outcome is FragmentCompositionOutcome.WITHHELD
    assert plain.account.checked_finland_base_origin is None

    forged = replace(reference, reference_root="sha256:" + "0" * 64)
    assert check_fragment_programme_checked_reference(request, forged) != ()


def test_checker_does_not_call_the_citer(monkeypatch: pytest.MonkeyPatch) -> None:
    request, _genesis = _request_for("2023/127")
    reference = cite_fragment_programme_checked_reference(request)

    def _boom(*_args, **_kwargs):
        raise AssertionError("citer called")

    monkeypatch.setattr(
        "lawvm.finland.enactment_genesis.fragment_programme_checked_reference"
        ".cite_fragment_programme_checked_reference",
        _boom,
    )
    assert cite_entry is not _boom
    assert check_fragment_programme_checked_reference(request, reference) == ()


def test_unready_and_abridged_works_stay_withheld() -> None:
    for work_id in ("2024/716", "1990/1295"):
        request, _genesis = _request_for(work_id)
        reference = cite_fragment_programme_checked_reference(request)
        assert reference.outcome is FragmentProgrammeCitationOutcome.WITHHELD
        assert reference.full_work_checked_origin is None
        assert reference.authorizes_mutation is False
        assert reference.calendar_dates == ()
        assert reference.temporal_projections == ()
        assert FragmentProgrammeCitationBlocker.COMPOSITION_NOT_PRODUCED in (reference.blockers)
        assert check_fragment_programme_checked_reference(request, reference) == ()


def test_one_citation_checks_the_ready_account_once() -> None:
    """The citation checks one account once. A later receive checks again.

    The checked-account predicate still recomputes. This does not cache that
    result, mint a full-work origin, or consume the completeness families.
    """
    import traceback

    import lawvm.finland.enactment_genesis.fragment_programme_claims as claims

    real = claims.check_fragment_programme_claims
    citation_roots: list[str] = []
    captured: dict[str, object] = {}
    receiving = False
    receive_roots: list[str] = []

    def wrapped(*args, **kwargs):
        names = [frame.name for frame in traceback.extract_stack()[:-1]]
        account = args[2]
        direct = names[-1] == "shared_exact_checked_account_ready"
        if direct and "_fpcp_ready" in names:
            citation_roots.append(account.account_root)
            captured["request"] = args[0]
            captured["genesis"] = args[1]
            captured["account"] = account
            captured["cut2_account_root"] = kwargs["cut2_account_root"]
            captured["ordered_contribution_keys"] = kwargs["ordered_contribution_keys"]
        elif receiving and direct:
            receive_roots.append(account.account_root)
        return real(*args, **kwargs)

    request, _genesis = _request_for("2023/127")
    claims.check_fragment_programme_claims = wrapped
    try:
        reference = cite_fragment_programme_checked_reference(request)
        assert reference.outcome is FragmentProgrammeCitationOutcome.CITED
        assert reference.full_work_checked_origin is None
        assert reference.authorizes_mutation is False
        assert citation_roots == [reference.fpcp_account_root]
        receiving = True
        ready = claims.shared_exact_checked_account_ready(
            captured["account"],
            (),
            captured["request"],
            captured["genesis"],
            cut2_account_root=captured["cut2_account_root"],
            ordered_contribution_keys=captured["ordered_contribution_keys"],
        )
    finally:
        claims.check_fragment_programme_claims = real
    assert ready is True
    assert receive_roots == [reference.fpcp_account_root]


def test_mutation_and_full_work_mint_are_rejected() -> None:
    request, _genesis = _request_for("2023/127")
    reference = cite_fragment_programme_checked_reference(request)
    with pytest.raises(ValueError, match="mutation_not_authorized"):
        replace(reference, authorizes_mutation=True)
    with pytest.raises(ValueError, match="full_work_checked_origin_minted"):
        replace(reference, full_work_checked_origin="minted")
