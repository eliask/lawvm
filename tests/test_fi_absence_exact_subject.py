"""Checked attachment/supplement absence is the read universe, not a flag.

The five adverse shapes used to pass ``absence_compartment_is_checked`` and
therefore seal an ``ABSENCE_CHECKED`` row. An empty residual list or
``enumeration_closed`` does not replace the account work, the required
patterns, a read of the selected Finnish main, or an empty unread set.
"""

from dataclasses import replace

import pytest

from lawvm.finland.original_enactment_source_completeness.absence import (
    AbsenceAssessment,
    AbsenceCompartmentStatus,
    AbsenceLocatorSource,
    AbsenceQueryRecord,
    absence_compartment_is_checked,
    assess_absence_from_units,
)
from lawvm.finland.original_enactment_source_completeness.account import (
    CompletenessOutcome,
    CompletenessRowTerminal,
    DenominatorRow,
    OriginalEnactmentSourceCompletenessAccount,
    absence_rows_match,
)
from lawvm.finland.original_enactment_source_completeness.pins import (
    ORIGINAL_ENACTMENT_WORK_ID,
)

_FIN = "finlex://sd/2023/127/fin/%"
_SWE = "finlex://sd/2023/127/swe/%"
_FIN_MAIN = "finlex://sd/2023/127/fin/main.xml"
_SWE_MAIN = "finlex://sd/2023/127/swe/main.xml"
_UNREAD = "finlex://sd/2023/127/fin/media/missing.pdf"


class _MappedSource:
    def __init__(self, rows: dict[str, tuple[tuple[str, bytes | None], ...]]) -> None:
        self._rows = rows

    def locators(self, pattern: str) -> list[str]:
        return [locator for locator, _raw in self._rows.get(pattern, ())]

    def read_locator(self, locator: str) -> bytes | None:
        for found in self._rows.values():
            for candidate, raw in found:
                if candidate == locator:
                    return raw
        return None


def _honest_source() -> AbsenceLocatorSource:
    return _MappedSource(
        {
            _FIN: ((_FIN_MAIN, b"<fin/>"),),
            _SWE: ((_SWE_MAIN, b"<swe/>"),),
        }
    )


def _honest_assessment() -> AbsenceAssessment:
    assessment = assess_absence_from_units(
        work_id=ORIGINAL_ENACTMENT_WORK_ID,
        units={},
        source=_honest_source(),
    )
    assert assessment.attachment_status is AbsenceCompartmentStatus.CHECKED
    assert assessment.supplement_status is AbsenceCompartmentStatus.CHECKED
    assert assessment.unresolved_obligations == ()
    return assessment


def _query(assessment: AbsenceAssessment, query_id: str) -> AbsenceQueryRecord:
    for query in assessment.queries:
        if query.query_id == query_id:
            return query
    raise AssertionError(query_id)


def _rows(terminal: CompletenessRowTerminal) -> tuple[DenominatorRow, DenominatorRow]:
    return (
        DenominatorRow("compartment:attachment", terminal, None, None, None),
        DenominatorRow("compartment:supplement", terminal, None, None, None),
    )


def _account(
    assessment: AbsenceAssessment,
    terminal: CompletenessRowTerminal,
) -> OriginalEnactmentSourceCompletenessAccount:
    return OriginalEnactmentSourceCompletenessAccount(
        requirement_set_id="req-set",
        requirement_ids=(),
        requirement_set_root="root",
        selected_read_root=None,
        selected_read_outcome="open",
        semantic_digest=None,
        selected_use_roots=(),
        selected_revision_id=None,
        base_source_set_root=None,
        base_source_set_outcome=None,
        base_source_pairing_group=None,
        full_work_claim=None,
        later_amendment_digests=(),
        role_terminals=(),
        exact_topology_root=None,
        scoped_topology_check_root=None,
        assembly_content_digest=None,
        assembly_revision_id=None,
        track_b_owner_selected_legal_state_present=None,
        revision_join_refused=False,
        denominator_rows=_rows(terminal),
        fragment_contribution_keys=(),
        fragment_contribution_eids=(),
        fragment_claimed_scope=None,
        fragment_composition_outcome=None,
        amendment_citation_requirement_id="not-the-amendment",
        amendment_citation_digest="not-the-digest",
        amendment_citation_labels=("x", "y"),
        remainder_rows=(),
        populations=(),
        completeness_outcome=CompletenessOutcome.OPEN,
        selected_legal_state_present=False,
        j1_open=True,
        open_stops=(),
        body_recording=None,
        publication_witness_locator=None,
        publication_witness_digest=None,
        publication_witness_is_selected_read=False,
        attachment_element_count=0,
        family_refusals=(),
        eid_admission_refused=(),
        heading_disposal_refused=False,
        fragment_count_refused_as_act=False,
        closure_claim_refused=False,
        benign_emission_refused=False,
        absence_claim_refused=False,
        inline_contributions=(),
        exclusion_contributions=(),
        operative_table_contributions=(),
        unclassified_content=(),
        absence_assessment=assessment,
        account_root="account",
    )


def _checked_row_is_refused(assessment: AbsenceAssessment) -> None:
    assert absence_compartment_is_checked(assessment, "attachment") is False
    assert absence_compartment_is_checked(assessment, "supplement") is False
    with pytest.raises(ValueError, match="absence row disagrees"):
        _account(assessment, CompletenessRowTerminal.ABSENCE_CHECKED)
    retained = _account(assessment, CompletenessRowTerminal.ABSENCE_NOT_PROVED)
    assert absence_rows_match(retained) is True


def test_honest_closed_universe_checks_both_compartments() -> None:
    assessment = _honest_assessment()
    assert {query.query_id: query.pattern for query in assessment.queries} == {
        "sd_fin_tree": _FIN,
        "sd_swe_tree": _SWE,
    }
    assert _FIN_MAIN in _query(assessment, "sd_fin_tree").locators
    assert all(query.enumeration_closed for query in assessment.queries)
    assert all(query.unreadable_locators == () for query in assessment.queries)
    assert absence_compartment_is_checked(assessment, "attachment") is True
    assert absence_compartment_is_checked(assessment, "supplement") is True
    account = _account(assessment, CompletenessRowTerminal.ABSENCE_CHECKED)
    assert absence_rows_match(account) is True
    with pytest.raises(ValueError, match="absence row disagrees"):
        _account(assessment, CompletenessRowTerminal.ABSENCE_NOT_PROVED)


def test_foreign_work_with_original_query_paths_is_not_checked() -> None:
    forged = replace(_honest_assessment(), work_id="2024/716")
    _checked_row_is_refused(forged)
    returned = _MappedSource(
        {
            "finlex://sd/2024/716/fin/%": ((_FIN_MAIN, b"<fin/>"),),
            "finlex://sd/2024/716/swe/%": ((_SWE_MAIN, b"<swe/>"),),
        }
    )
    produced = assess_absence_from_units(
        work_id="2024/716",
        units={},
        source=returned,
    )
    assert produced.attachment_status is AbsenceCompartmentStatus.NOT_PROVED
    assert produced.supplement_status is AbsenceCompartmentStatus.NOT_PROVED
    assert absence_compartment_is_checked(produced, "supplement") is False


def test_omitted_swedish_query_is_not_checked() -> None:
    honest = _honest_assessment()
    forged = replace(honest, queries=(_query(honest, "sd_fin_tree"),))
    _checked_row_is_refused(forged)


def test_wrong_query_pattern_is_not_checked() -> None:
    honest = _honest_assessment()
    fin = _query(honest, "sd_fin_tree")
    swe = _query(honest, "sd_swe_tree")
    forged = replace(
        honest,
        queries=(replace(fin, pattern="finlex://sd/2023/127/%"), swe),
    )
    assert forged.queries[0].enumeration_closed is True
    _checked_row_is_refused(forged)


def test_missing_selected_main_is_not_checked() -> None:
    honest = _honest_assessment()
    fin = _query(honest, "sd_fin_tree")
    swe = _query(honest, "sd_swe_tree")
    forged = replace(honest, queries=(replace(fin, locators=()), swe))
    _checked_row_is_refused(forged)
    produced = assess_absence_from_units(
        work_id=ORIGINAL_ENACTMENT_WORK_ID,
        units={},
        source=_MappedSource({_SWE: ((_SWE_MAIN, b"<swe/>"),)}),
    )
    assert produced.attachment_status is AbsenceCompartmentStatus.NOT_PROVED
    assert produced.supplement_status is AbsenceCompartmentStatus.NOT_PROVED
    assert "selected_expression_absent_from_fin_tree" in produced.unresolved_obligations
    assert _FIN_MAIN not in {
        locator for query in produced.queries for locator in query.locators
    }


def test_unreadable_locator_is_not_hidden_by_an_empty_residual() -> None:
    honest = _honest_assessment()
    fin = _query(honest, "sd_fin_tree")
    swe = _query(honest, "sd_swe_tree")
    forged = replace(
        honest,
        queries=(replace(fin, unreadable_locators=(_UNREAD,)), swe),
        unresolved_obligations=(),
    )
    assert forged.unresolved_obligations == ()
    assert forged.attachment_status is AbsenceCompartmentStatus.CHECKED
    _checked_row_is_refused(forged)
    produced = assess_absence_from_units(
        work_id=ORIGINAL_ENACTMENT_WORK_ID,
        units={},
        source=_MappedSource(
            {
                _FIN: ((_FIN_MAIN, b"<fin/>"), (_UNREAD, b"")),
                _SWE: ((_SWE_MAIN, b"<swe/>"),),
            }
        ),
    )
    assert f"unreadable:{_UNREAD}" in produced.unresolved_obligations
    assert produced.attachment_status is AbsenceCompartmentStatus.NOT_PROVED
    assert produced.supplement_status is AbsenceCompartmentStatus.NOT_PROVED
    assert absence_compartment_is_checked(produced, "attachment") is False
