"""Selected digest/revision join on the whole-section replace unit checker.

Uses the local produced 2026/87→2023/127 closed-evidence subject from the
source-plan unit tests. Archive absence skips; this file does not fetch.
"""

from dataclasses import replace

import pytest

from lawvm.finland.amendment_source_unit import (
    FinlandAmendmentUnitClosedEvidence,
    FinlandAmendmentUnitCompilationCheckOutcome,
)
from lawvm.finland.parser_denominator_eligibility import (
    EligibleExactWholeSectionReplace,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandSourceCrosswalkObservation,
    FinlandSourceRevisionPhysicalOccurrence,
)
from tests.test_fi_amendment_source_plan_unit_s0 import (
    _primary_complete_subject,
    _unit_check_with,
)

_WORK_JOIN_VIOLATIONS = (
    "population_affecting_work_vs_ready",
    "population_affected_work_vs_ready",
    "eligibility_affecting_work_vs_ready",
    "eligibility_affected_work_vs_ready",
)


def _other_source_hash(source_xml_hash: str) -> str:
    other = "0" * 64
    if other == source_xml_hash:
        other = "1" * 64
    return other


def _with_source_xml_hash(
    closed: FinlandAmendmentUnitClosedEvidence,
    source_xml_hash: str,
) -> FinlandAmendmentUnitClosedEvidence:
    """Copy receiving evidence onto another source hash; keep work ids and labels.

    Eligibility receiving roots follow the rebuilt relation root so the existing
    work/label/root joins still hold. Only the source hash changes identity.
    """
    assert closed.receiving_agreement is not None
    assert closed.eligibility_agreement is not None
    relation = replace(
        closed.receiving_agreement.relation,
        source_xml_hash=source_xml_hash,
    )
    receiving = replace(closed.receiving_agreement, relation=relation)
    account = closed.eligibility_agreement.account
    terminals: list = []
    for terminal in account.terminals:
        if type(terminal) is EligibleExactWholeSectionReplace:
            subject = replace(
                terminal.subject,
                receiving_relation_root=relation.relation_root,
            )
            terminal = replace(terminal, subject=subject)
        terminals.append(terminal)
    account = replace(
        account,
        receiving_relation_root=relation.relation_root,
        terminals=tuple(terminals),
    )
    eligibility = replace(closed.eligibility_agreement, account=account)
    return replace(
        closed,
        receiving_agreement=receiving,
        eligibility_agreement=eligibility,
    )


def _with_formula_revision(
    closed: FinlandAmendmentUnitClosedEvidence,
    source_revision_id: str,
) -> FinlandAmendmentUnitClosedEvidence:
    """Copy formula occurrence onto another revision; work ids stay on the request."""
    assert closed.formula_account is not None
    occurrence = closed.formula_account.occurrence
    assert type(occurrence) is FinlandSourceRevisionPhysicalOccurrence
    crosswalk = occurrence.crosswalk_observation
    if type(crosswalk) is FinlandSourceCrosswalkObservation:
        crosswalk = replace(
            crosswalk,
            source_revision_id=source_revision_id,
            observation_root="",
        )
    occurrence = replace(
        occurrence,
        source_revision_id=source_revision_id,
        crosswalk_observation=crosswalk,
        physical_occurrence_id="",
    )
    formula = replace(closed.formula_account, occurrence=occurrence)
    return replace(closed, formula_account=formula)


def test_selected_revision_digest_join_on_produced_unit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # This worktree's selection checker calls select_compiler_sources without
    # importing it. Bind the real selector so the existing local fixture can run.
    import lawvm.finland.compiler_source_selection.check_selection as selection_check
    from lawvm.finland.compiler_source_selection.selection import (
        select_compiler_sources,
    )

    monkeypatch.setattr(
        selection_check,
        "select_compiler_sources",
        select_compiler_sources,
        raising=False,
    )
    subject = _primary_complete_subject(monkeypatch)
    closed = subject["closed"]
    assert type(closed) is FinlandAmendmentUnitClosedEvidence
    honest = _unit_check_with(subject=subject, closed=closed)
    assert honest.outcome is FinlandAmendmentUnitCompilationCheckOutcome.AGREED
    assert honest.violations == ()

    relation = closed.receiving_agreement.relation
    hash_closed = _with_source_xml_hash(
        closed,
        _other_source_hash(relation.source_xml_hash),
    )
    assert hash_closed.receiving_agreement is not None
    assert hash_closed.receiving_agreement.relation.affecting_work_id == (
        relation.affecting_work_id
    )
    assert hash_closed.receiving_agreement.relation.affected_work_id == (
        relation.affected_work_id
    )
    hashed = _unit_check_with(subject=subject, closed=hash_closed)
    assert hashed.outcome is FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
    assert hashed.violations == ("selected_revision_digest_mismatch",)
    assert not any(code in hashed.violations for code in _WORK_JOIN_VIOLATIONS)

    formula = closed.formula_account
    assert formula is not None and formula.occurrence is not None
    other_revision = "sha256:" + _other_source_hash(relation.source_xml_hash)
    assert other_revision != formula.occurrence.source_revision_id
    revision_closed = _with_formula_revision(closed, other_revision)
    revised = _unit_check_with(subject=subject, closed=revision_closed)
    assert revised.outcome is FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
    assert "selected_revision_digest_mismatch" in revised.violations
    assert not any(code in revised.violations for code in _WORK_JOIN_VIOLATIONS)
