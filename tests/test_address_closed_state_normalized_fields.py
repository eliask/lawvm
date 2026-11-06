"""Hand-built address-closed state must already carry normalized fields."""

import unicodedata

import pytest

from lawvm.core.address_closed_legal_state import (
    ADDRESS_CLOSED_LEGAL_STATE_PROFILE_V1,
    AddressClosedCandidate,
    AddressClosedLegalState,
    AddressClosedLocus,
    AddressClosedProfile,
    AddressClosedProfileCheckProduced,
    AdmittedContentComponent,
    AdmittedContentKind,
    CompartmentParent,
    IdentityOutsideProfile,
    LocusParent,
    check_address_closed_profile,
)


def _text(commitment: str) -> AdmittedContentComponent:
    return AdmittedContentComponent(kind=AdmittedContentKind.TEXT, commitment=commitment)


def _closed_profile() -> AddressClosedProfile:
    """Input locus order is not the closed order. Tokens are already canonical."""

    section = AddressClosedLocus(
        locus_id="section-1",
        compartment_id="body",
        parent=CompartmentParent(compartment_id="body"),
        sibling_order=0,
        occurrence_reference="occ-section-1",
        content=(_text("admitted-text-1"),),
    )
    item = AddressClosedLocus(
        locus_id="item-1",
        compartment_id="body",
        parent=LocusParent(locus_id="section-1"),
        sibling_order=0,
        occurrence_reference="occ-item-1",
        content=(_text("admitted-text-2"),),
    )
    return AddressClosedProfile(
        work_reference="work:alpha",
        expression_reference="expression:alpha",
        compartments=("body",),
        loci=(item, section),
    )


def _canonical_root(profile: AddressClosedProfile) -> str:
    candidate = AddressClosedCandidate(
        work_reference=profile.work_reference,
        expression_reference=profile.expression_reference,
        compartments=profile.compartments,
        loci=profile.loci,
    )
    produced = check_address_closed_profile(profile, candidate)
    assert type(produced) is AddressClosedProfileCheckProduced
    return produced.state.value_root


def _state(
    profile: AddressClosedProfile,
    *,
    work_reference: str | None = None,
    expression_reference: str | None = None,
    compartments: tuple[str, ...] | None = None,
    loci: tuple[AddressClosedLocus, ...] | None = None,
    value_root: str | None = None,
) -> AddressClosedLegalState:
    return AddressClosedLegalState(
        profile_id=ADDRESS_CLOSED_LEGAL_STATE_PROFILE_V1,
        work_reference=profile.work_reference if work_reference is None else work_reference,
        expression_reference=(
            profile.expression_reference if expression_reference is None else expression_reference
        ),
        compartments=profile.compartments if compartments is None else compartments,
        loci=profile.loci if loci is None else loci,
        identity=IdentityOutsideProfile(),
        value_root=_canonical_root(profile) if value_root is None else value_root,
    )


def test_canonical_profile_fields_construct_the_closed_state() -> None:
    profile = _closed_profile()
    assert [locus.locus_id for locus in profile.loci] == ["section-1", "item-1"]
    state = _state(profile)
    assert state.work_reference == profile.work_reference
    assert state.expression_reference == profile.expression_reference
    assert state.compartments == profile.compartments
    assert state.loci == profile.loci
    assert state.value_root == _canonical_root(profile)
    assert state.identity == IdentityOutsideProfile()


def test_swapped_locus_order_and_unnormalized_token_are_rejected() -> None:
    profile = _closed_profile()
    swapped = (profile.loci[1], profile.loci[0])
    assert [locus.locus_id for locus in swapped] == ["item-1", "section-1"]
    with pytest.raises(ValueError, match="^loci is not the normalized address-closed field$"):
        _state(profile, loci=swapped)

    raw_work = " work:a\u0301 "
    normalized_work = unicodedata.normalize("NFC", raw_work)
    assert raw_work != normalized_work
    assert raw_work.strip() != raw_work
    normalized_profile = AddressClosedProfile(
        work_reference=raw_work,
        expression_reference=profile.expression_reference,
        compartments=profile.compartments,
        loci=profile.loci,
    )
    assert normalized_profile.work_reference == normalized_work
    with pytest.raises(
        ValueError, match="^work_reference is not the normalized address-closed field$"
    ):
        _state(normalized_profile, work_reference=raw_work)
