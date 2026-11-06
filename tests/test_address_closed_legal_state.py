"""Address-closed profile check: finite synthetic candidates, not source text."""

import ast
import dataclasses
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

import lawvm.core.address_closed_legal_state as owner
from lawvm.core.address_closed_legal_state import (
    ADDRESS_CLOSED_LEGAL_STATE_PROFILE_V1,
    AddressClosedCandidate,
    AddressClosedLegalState,
    AddressClosedLocus,
    AddressClosedProfile,
    AddressClosedProfileCheckProduced,
    AddressClosedProfileCheckRefused,
    AddressClosedRefusal,
    AddressClosedRefusalFacet,
    AddressClosedRefusalReason,
    AdmittedContentComponent,
    AdmittedContentKind,
    CompartmentParent,
    CompartmentPopulationRefusalSubject,
    ContentComponentRefusalSubject,
    ExpressionRefusalSubject,
    IdentityOutsideProfile,
    LocusParent,
    LocusRefusalSubject,
    OccurrenceRefusalSubject,
    WorkRefusalSubject,
    address_closed_profile_refusals,
    check_address_closed_profile,
    project_address_closed_refusal_reason,
    same_address_closed_state,
)

_BANNED_IMPORTS = frozenset(
    {
        "datetime",
        "lawvm.core.timeline",
        "lawvm.core.timeline_materialization",
        "lawvm.estonia",
        "lawvm.estonia.repeal_state_pilot",
        "lawvm.finland.enactment_genesis.whole_work_original_consumption",
        "lawvm.finland.replay_products",
    }
)


def _content(kind: AdmittedContentKind, commitment: str) -> AdmittedContentComponent:
    return AdmittedContentComponent(kind=kind, commitment=commitment)


def _section_and_item() -> tuple[AddressClosedLocus, AddressClosedLocus]:
    section = AddressClosedLocus(
        locus_id="section-1",
        compartment_id="body",
        parent=CompartmentParent(compartment_id="body"),
        sibling_order=0,
        occurrence_reference="occ-section-1",
        content=(
            _content(AdmittedContentKind.TEXT, "admitted-text-1"),
            _content(AdmittedContentKind.TABLE, "admitted-table-1"),
        ),
    )
    item = AddressClosedLocus(
        locus_id="item-1",
        compartment_id="body",
        parent=LocusParent(locus_id="section-1"),
        sibling_order=0,
        occurrence_reference="occ-item-1",
        content=(
            _content(AdmittedContentKind.LIST, "admitted-list-1"),
            _content(AdmittedContentKind.INLINE, "admitted-inline-1"),
        ),
    )
    return section, item


def _profile(
    loci: tuple[AddressClosedLocus, ...] | None = None,
    *,
    work_reference: str = "work:alpha",
    expression_reference: str = "expression:alpha",
) -> AddressClosedProfile:
    section, item = _section_and_item()
    return AddressClosedProfile(
        work_reference=work_reference,
        expression_reference=expression_reference,
        compartments=("body", "annex"),
        loci=(item, section) if loci is None else loci,
    )


def _candidate_for(profile: AddressClosedProfile, **changes: object) -> AddressClosedCandidate:
    candidate = AddressClosedCandidate(
        work_reference=profile.work_reference,
        expression_reference=profile.expression_reference,
        compartments=profile.compartments,
        loci=profile.loci,
    )
    if not changes:
        return candidate
    return replace(candidate, **changes)


def _observed(
    result: AddressClosedProfileCheckRefused,
) -> set[tuple[object, ...]]:
    return {
        (
            project_address_closed_refusal_reason(refusal.facet),
            refusal.facet,
            refusal.subject,
        )
        for refusal in result.refusals
    }


def test_matching_candidate_keeps_admitted_content_and_excludes_identity() -> None:
    profile = _profile()
    result = check_address_closed_profile(profile, _candidate_for(profile))
    assert type(result) is AddressClosedProfileCheckProduced
    state = result.state
    assert state.profile_id == ADDRESS_CLOSED_LEGAL_STATE_PROFILE_V1
    assert type(state.identity) is IdentityOutsideProfile
    assert dataclasses.fields(IdentityOutsideProfile) == ()
    assert [locus.locus_id for locus in state.loci] == ["section-1", "item-1"]
    assert [component.kind for component in state.loci[0].content] == [
        AdmittedContentKind.TEXT,
        AdmittedContentKind.TABLE,
    ]
    assert [component.kind for component in state.loci[1].content] == [
        AdmittedContentKind.LIST,
        AdmittedContentKind.INLINE,
    ]
    assert state.loci[0].content[1].commitment == "admitted-table-1"
    assert state.compartments == ("body", "annex")
    assert state.loci[0].content is not profile.loci[0].content
    again = check_address_closed_profile(profile, _candidate_for(profile))
    assert type(again) is AddressClosedProfileCheckProduced
    assert same_address_closed_state(state, again.state)
    other = check_address_closed_profile(
        _profile(work_reference="work:beta"),
        _candidate_for(_profile(work_reference="work:beta")),
    )
    assert type(other) is AddressClosedProfileCheckProduced
    assert not same_address_closed_state(state, other.state)
    for carrier in (
        AddressClosedProfile,
        AddressClosedCandidate,
        AddressClosedLocus,
        AddressClosedLegalState,
        AdmittedContentComponent,
    ):
        names = {field.name for field in dataclasses.fields(carrier)}
        assert "effective_date" not in names
        assert "legal_instant" not in names
        assert "as_of" not in names
    assert "identity" not in {field.name for field in dataclasses.fields(AddressClosedProfile)}
    assert "identity" not in {field.name for field in dataclasses.fields(AddressClosedCandidate)}


def test_contribution_profile_validation_does_not_construct_state(monkeypatch) -> None:
    profile = _profile()
    candidate = _candidate_for(profile)
    missing = replace(candidate, loci=())
    old_refused = check_address_closed_profile(profile, missing)
    assert type(old_refused) is AddressClosedProfileCheckRefused

    def forbidden(*args, **kwargs):
        raise AssertionError("contribution validation constructed or rooted a state")

    monkeypatch.setattr(owner, "_owned_state", forbidden)
    monkeypatch.setattr(owner, "_value_root", forbidden)
    assert address_closed_profile_refusals(profile, candidate) == ()
    assert address_closed_profile_refusals(profile, missing) == old_refused.refusals
    assert check_address_closed_profile(profile, missing) == old_refused


def test_missing_surplus_duplicate_and_reordered_content_fail() -> None:
    profile = _profile()
    section = profile.loci[0]
    item = profile.loci[1]
    text, table = section.content
    listed, inline = item.content

    missing_locus = check_address_closed_profile(profile, _candidate_for(profile, loci=(section,)))
    assert type(missing_locus) is AddressClosedProfileCheckRefused
    assert _observed(missing_locus) == {
        (
            AddressClosedRefusalReason.MISSING_CONTENT,
            AddressClosedRefusalFacet.ABSENT_LOCUS,
            LocusRefusalSubject(locus_id="item-1"),
        )
    }

    extra = AddressClosedLocus(
        locus_id="item-2",
        compartment_id="body",
        parent=LocusParent(locus_id="section-1"),
        sibling_order=1,
        occurrence_reference="occ-item-2",
        content=(_content(AdmittedContentKind.TEXT, "admitted-extra"),),
    )
    surplus_locus = check_address_closed_profile(
        profile, _candidate_for(profile, loci=(section, item, extra))
    )
    assert type(surplus_locus) is AddressClosedProfileCheckRefused
    assert _observed(surplus_locus) == {
        (
            AddressClosedRefusalReason.SURPLUS_CONTENT,
            AddressClosedRefusalFacet.OUTSIDE_LOCUS,
            LocusRefusalSubject(locus_id="item-2"),
        )
    }

    repeated = check_address_closed_profile(
        profile, _candidate_for(profile, loci=(section, item, item))
    )
    assert type(repeated) is AddressClosedProfileCheckRefused
    assert _observed(repeated) == {
        (
            AddressClosedRefusalReason.DUPLICATE_CONTENT,
            AddressClosedRefusalFacet.REPEATED_LOCUS,
            LocusRefusalSubject(locus_id="item-1"),
        )
    }

    missing_component = check_address_closed_profile(
        profile,
        _candidate_for(profile, loci=(replace(section, content=(text,)), item)),
    )
    assert type(missing_component) is AddressClosedProfileCheckRefused
    assert _observed(missing_component) == {
        (
            AddressClosedRefusalReason.MISSING_CONTENT,
            AddressClosedRefusalFacet.COMPONENT_ABSENT,
            ContentComponentRefusalSubject(locus_id="section-1", kind=AdmittedContentKind.TABLE, commitment="admitted-table-1"),
        )
    }

    surplus_component = check_address_closed_profile(
        profile,
        _candidate_for(profile, loci=(replace(section, content=(text, table, inline)), item)),
    )
    assert type(surplus_component) is AddressClosedProfileCheckRefused
    assert _observed(surplus_component) == {
        (
            AddressClosedRefusalReason.SURPLUS_CONTENT,
            AddressClosedRefusalFacet.COMPONENT_OUTSIDE,
            ContentComponentRefusalSubject(locus_id="section-1", kind=AdmittedContentKind.INLINE, commitment="admitted-inline-1"),
        )
    }

    duplicate_component = check_address_closed_profile(
        profile,
        _candidate_for(profile, loci=(replace(section, content=(text, table, text)), item)),
    )
    assert type(duplicate_component) is AddressClosedProfileCheckRefused
    assert _observed(duplicate_component) == {
        (
            AddressClosedRefusalReason.DUPLICATE_CONTENT,
            AddressClosedRefusalFacet.REPEATED_COMPONENT,
            ContentComponentRefusalSubject(locus_id="section-1", kind=AdmittedContentKind.TEXT, commitment="admitted-text-1"),
        )
    }

    reordered = check_address_closed_profile(
        profile,
        _candidate_for(profile, loci=(replace(section, content=(table, text)), item)),
    )
    assert type(reordered) is AddressClosedProfileCheckRefused
    assert _observed(reordered) == {
        (
            AddressClosedRefusalReason.MISPLACED_CONTENT,
            AddressClosedRefusalFacet.CONTENT_ORDER,
            LocusRefusalSubject(locus_id="section-1"),
        )
    }
    assert listed.commitment == "admitted-list-1"


def test_same_locus_table_commitment_swap_is_refused() -> None:
    table_a = _content(AdmittedContentKind.TABLE, "admitted-table-1")
    table_b = _content(AdmittedContentKind.TABLE, "admitted-table-2")
    section = AddressClosedLocus(
        locus_id="section-1",
        compartment_id="body",
        parent=CompartmentParent(compartment_id="body"),
        sibling_order=0,
        occurrence_reference="occ-section-1",
        content=(table_a, table_b),
    )
    profile = AddressClosedProfile(
        work_reference="work:alpha",
        expression_reference="expression:alpha",
        compartments=("body",),
        loci=(section,),
    )
    exchanged = replace(section, content=(table_b, table_a))
    reordered = check_address_closed_profile(
        profile, _candidate_for(profile, loci=(exchanged,))
    )
    assert type(reordered) is AddressClosedProfileCheckRefused
    assert _observed(reordered) == {
        (
            AddressClosedRefusalReason.MISPLACED_CONTENT,
            AddressClosedRefusalFacet.CONTENT_ORDER,
            LocusRefusalSubject(locus_id="section-1"),
        )
    }
    foreign = _content(AdmittedContentKind.TABLE, "admitted-table-3")
    substituted = replace(section, content=(table_b, foreign))
    replaced = check_address_closed_profile(
        profile, _candidate_for(profile, loci=(substituted,))
    )
    assert type(replaced) is AddressClosedProfileCheckRefused
    assert _observed(replaced) == {
        (
            AddressClosedRefusalReason.MISSING_CONTENT,
            AddressClosedRefusalFacet.COMPONENT_ABSENT,
            ContentComponentRefusalSubject(
                locus_id="section-1", kind=AdmittedContentKind.TABLE, commitment="admitted-table-1"
            ),
        ),
        (
            AddressClosedRefusalReason.SURPLUS_CONTENT,
            AddressClosedRefusalFacet.COMPONENT_OUTSIDE,
            ContentComponentRefusalSubject(
                locus_id="section-1", kind=AdmittedContentKind.TABLE, commitment="admitted-table-3"
            ),
        ),
    }
    assert profile.loci[0].content == (table_a, table_b)
    assert exchanged.content == (table_b, table_a)
    assert substituted.content == (table_b, foreign)
    assert not hasattr(reordered, "state")
    assert not hasattr(replaced, "state")


def test_misplaced_child_is_refused_and_not_reparented() -> None:
    profile = _profile()
    section = profile.loci[0]
    item = profile.loci[1]
    misplaced_item = replace(item, parent=CompartmentParent(compartment_id="body"))
    result = check_address_closed_profile(
        profile, _candidate_for(profile, loci=(section, misplaced_item))
    )
    assert type(result) is AddressClosedProfileCheckRefused
    assert _observed(result) == {
        (
            AddressClosedRefusalReason.MISPLACED_CONTENT,
            AddressClosedRefusalFacet.PARENT,
            LocusRefusalSubject(locus_id="item-1"),
        )
    }
    assert not hasattr(result, "state")
    assert section.parent == CompartmentParent(compartment_id="body")
    assert item.parent == LocusParent(locus_id="section-1")
    assert misplaced_item.parent == CompartmentParent(compartment_id="body")
    assert profile.loci[1].parent == LocusParent(locus_id="section-1")


def test_swapped_sibling_order_is_misplaced_and_not_resorted() -> None:
    first = AddressClosedLocus(
        locus_id="section-1",
        compartment_id="body",
        parent=CompartmentParent(compartment_id="body"),
        sibling_order=0,
        occurrence_reference="occ-section-1",
        content=(_content(AdmittedContentKind.TEXT, "admitted-text-1"),),
    )
    second = AddressClosedLocus(
        locus_id="section-2",
        compartment_id="body",
        parent=CompartmentParent(compartment_id="body"),
        sibling_order=1,
        occurrence_reference="occ-section-2",
        content=(_content(AdmittedContentKind.TEXT, "admitted-text-2"),),
    )
    profile = AddressClosedProfile(
        work_reference="work:alpha",
        expression_reference="expression:alpha",
        compartments=("body",),
        loci=(second, first),
    )
    swapped = check_address_closed_profile(
        profile,
        _candidate_for(
            profile,
            loci=(
                replace(first, sibling_order=1),
                replace(second, sibling_order=0),
            ),
        ),
    )
    assert type(swapped) is AddressClosedProfileCheckRefused
    assert _observed(swapped) == {
        (
            AddressClosedRefusalReason.MISPLACED_CONTENT,
            AddressClosedRefusalFacet.SIBLING_ORDER,
            LocusRefusalSubject(locus_id="section-1"),
        ),
        (
            AddressClosedRefusalReason.MISPLACED_CONTENT,
            AddressClosedRefusalFacet.SIBLING_ORDER,
            LocusRefusalSubject(locus_id="section-2"),
        ),
    }
    assert [locus.locus_id for locus in profile.loci] == ["section-1", "section-2"]
    assert [locus.sibling_order for locus in profile.loci] == [0, 1]


def test_wrong_work_expression_compartment_and_occurrence_fail_closed() -> None:
    profile = _profile()
    section = profile.loci[0]
    item = profile.loci[1]
    wrong_work = check_address_closed_profile(
        profile, _candidate_for(profile, work_reference="work:other")
    )
    assert type(wrong_work) is AddressClosedProfileCheckRefused
    assert _observed(wrong_work) == {
        (
            AddressClosedRefusalReason.WORK,
            AddressClosedRefusalFacet.WORK,
            WorkRefusalSubject(work_reference="work:other"),
        )
    }
    wrong_expression = check_address_closed_profile(
        profile, _candidate_for(profile, expression_reference="expression:other")
    )
    assert type(wrong_expression) is AddressClosedProfileCheckRefused
    assert _observed(wrong_expression) == {
        (
            AddressClosedRefusalReason.EXPRESSION,
            AddressClosedRefusalFacet.EXPRESSION,
            ExpressionRefusalSubject(expression_reference="expression:other"),
        )
    }
    wrong_compartments = check_address_closed_profile(
        profile, _candidate_for(profile, compartments=("annex", "body"))
    )
    assert type(wrong_compartments) is AddressClosedProfileCheckRefused
    assert _observed(wrong_compartments) == {
        (
            AddressClosedRefusalReason.COMPARTMENT,
            AddressClosedRefusalFacet.COMPARTMENT_POPULATION,
            CompartmentPopulationRefusalSubject(expected=("body", "annex"), actual=("annex", "body")),
        )
    }
    moved_occurrence = replace(item, occurrence_reference="occ-section-1")
    wrong_occurrence = check_address_closed_profile(
        profile, _candidate_for(profile, loci=(section, moved_occurrence))
    )
    assert type(wrong_occurrence) is AddressClosedProfileCheckRefused
    assert _observed(wrong_occurrence) == {
        (
            AddressClosedRefusalReason.MISPLACED_CONTENT,
            AddressClosedRefusalFacet.OCCURRENCE,
            LocusRefusalSubject(locus_id="item-1"),
        ),
        (
            AddressClosedRefusalReason.DUPLICATE_CONTENT,
            AddressClosedRefusalFacet.REPEATED_OCCURRENCE,
            OccurrenceRefusalSubject(occurrence_reference="occ-section-1"),
        ),
    }


def test_declared_profile_rejects_duplicate_locus_and_empty_population() -> None:
    section, item = _section_and_item()
    with pytest.raises(ValueError, match="duplicate locus"):
        AddressClosedProfile(
            work_reference="work:alpha",
            expression_reference="expression:alpha",
            compartments=("body",),
            loci=(section, section),
        )
    with pytest.raises(ValueError, match="locus population is empty"):
        AddressClosedProfile(
            work_reference="work:alpha",
            expression_reference="expression:alpha",
            compartments=("body",),
            loci=(),
        )
    with pytest.raises(ValueError, match="duplicate admitted content"):
        AddressClosedProfile(
            work_reference="work:alpha",
            expression_reference="expression:alpha",
            compartments=("body",),
            loci=(
                replace(
                    section,
                    content=(section.content[0], section.content[0]),
                ),
            ),
        )
    assert item.locus_id == "item-1"


def test_checker_rejects_a_non_candidate_and_does_not_import_forbidden_owners() -> None:
    profile = _profile()
    with pytest.raises(TypeError, match="declared profile and the candidate"):
        check_address_closed_profile(profile, cast(AddressClosedCandidate, profile))
    source = Path(owner.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if type(node) is ast.Import:
            imported.update(alias.name for alias in node.names)
        elif type(node) is ast.ImportFrom and node.module is not None:
            imported.add(node.module)
    assert imported.isdisjoint(_BANNED_IMPORTS)


_REASON_BY_FACET = {
    AddressClosedRefusalFacet.WORK: AddressClosedRefusalReason.WORK,
    AddressClosedRefusalFacet.EXPRESSION: AddressClosedRefusalReason.EXPRESSION,
    AddressClosedRefusalFacet.COMPARTMENT_POPULATION: AddressClosedRefusalReason.COMPARTMENT,
    AddressClosedRefusalFacet.PARENT: AddressClosedRefusalReason.MISPLACED_CONTENT,
    AddressClosedRefusalFacet.SIBLING_ORDER: AddressClosedRefusalReason.MISPLACED_CONTENT,
    AddressClosedRefusalFacet.COMPARTMENT: AddressClosedRefusalReason.MISPLACED_CONTENT,
    AddressClosedRefusalFacet.OCCURRENCE: AddressClosedRefusalReason.MISPLACED_CONTENT,
    AddressClosedRefusalFacet.CONTENT_ORDER: AddressClosedRefusalReason.MISPLACED_CONTENT,
    AddressClosedRefusalFacet.ABSENT_LOCUS: AddressClosedRefusalReason.MISSING_CONTENT,
    AddressClosedRefusalFacet.COMPONENT_ABSENT: AddressClosedRefusalReason.MISSING_CONTENT,
    AddressClosedRefusalFacet.OUTSIDE_LOCUS: AddressClosedRefusalReason.SURPLUS_CONTENT,
    AddressClosedRefusalFacet.COMPONENT_OUTSIDE: AddressClosedRefusalReason.SURPLUS_CONTENT,
    AddressClosedRefusalFacet.REPEATED_LOCUS: AddressClosedRefusalReason.DUPLICATE_CONTENT,
    AddressClosedRefusalFacet.REPEATED_OCCURRENCE: AddressClosedRefusalReason.DUPLICATE_CONTENT,
    AddressClosedRefusalFacet.REPEATED_COMPONENT: AddressClosedRefusalReason.DUPLICATE_CONTENT,
}

_REASON_TEXT = {
    AddressClosedRefusalReason.WORK: "work",
    AddressClosedRefusalReason.EXPRESSION: "expression",
    AddressClosedRefusalReason.COMPARTMENT: "compartment",
    AddressClosedRefusalReason.MISSING_CONTENT: "missing_content",
    AddressClosedRefusalReason.SURPLUS_CONTENT: "surplus_content",
    AddressClosedRefusalReason.DUPLICATE_CONTENT: "duplicate_content",
    AddressClosedRefusalReason.MISPLACED_CONTENT: "misplaced_content",
}


def test_refusal_reason_is_projected_and_cannot_be_stored() -> None:
    assert set(_REASON_BY_FACET) == set(AddressClosedRefusalFacet)
    assert set(_REASON_TEXT) == set(AddressClosedRefusalReason)
    for facet, reason in _REASON_BY_FACET.items():
        assert project_address_closed_refusal_reason(facet) is reason
    for reason, text in _REASON_TEXT.items():
        assert reason.value == text
    assert [field.name for field in dataclasses.fields(AddressClosedRefusal)] == [
        "facet",
        "subject",
    ]
    mismatched: dict[str, object] = {
        "reason": AddressClosedRefusalReason.SURPLUS_CONTENT,
        "facet": AddressClosedRefusalFacet.ABSENT_LOCUS,
        "subject": LocusRefusalSubject(locus_id="item-1"),
    }
    with pytest.raises(TypeError):
        AddressClosedRefusal(**mismatched)  # type: ignore[arg-type]
    refusal = AddressClosedRefusal(
        facet=AddressClosedRefusalFacet.ABSENT_LOCUS,
        subject=LocusRefusalSubject(locus_id="item-1"),
    )
    assert project_address_closed_refusal_reason(refusal.facet) is (
        AddressClosedRefusalReason.MISSING_CONTENT
    )
    with pytest.raises(AttributeError):
        object.__setattr__(refusal, "reason", AddressClosedRefusalReason.SURPLUS_CONTENT)
    assert not hasattr(refusal, "reason")
    assert project_address_closed_refusal_reason(refusal.facet) is (
        AddressClosedRefusalReason.MISSING_CONTENT
    )
    profile = _profile()
    refused = check_address_closed_profile(
        profile, _candidate_for(profile, loci=(profile.loci[0],))
    )
    assert type(refused) is AddressClosedProfileCheckRefused
    produced = refused.refusals[0]
    assert [field.name for field in dataclasses.fields(produced)] == ["facet", "subject"]
    assert produced.facet is AddressClosedRefusalFacet.ABSENT_LOCUS
    assert project_address_closed_refusal_reason(produced.facet) is (
        AddressClosedRefusalReason.MISSING_CONTENT
    )
