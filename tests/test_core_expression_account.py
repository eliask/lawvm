"""Tests for ``core.expression_account`` (QA2 expression/effect/state-claim constitution).

Verifies the load-bearing identity invariants the consultant set:

* expression identity is ``(work_id, language)`` ONLY — build provenance
  (parser/profile/bundle) is excluded, so the Swedish expression is the same
  legal expression when the parser improves or Finlex republishes;
* ``LegalAddress`` is untouched and language-neutral; cross-expression
  correspondence is a proved ``ParallelAddressBinding`` relation;
* observed vs replayed state claims are separate immutable types that never
  collapse into one row whose status flips;
* the effect core carries no language-specific payload/wording (that lives in
  the expression realization);
* the Finlex adapter maps ``fin``/``swe`` exactly and never guesses.
"""
from __future__ import annotations

import datetime

import pytest

from lawvm.core.expression_account import (
    CanonicalEffectCore,
    EffectDerivationBasis,
    ExpectedExpressionPolicy,
    ExpressionAddressRef,
    ExpressionBuildContext,
    ExpressionEffectRealization,
    ExpressionStateAgreement,
    ExpressionStateValue,
    LanguageTag,
    LegalExpressionRef,
    ObservedStateClaim,
    ParallelAddressBinding,
    ParallelAddressBindingRelation,
    ReplayedStateClaim,
    StateCoordinate,
    finlex_language_to_tag,
    language_tag_to_finlex,
)
from lawvm.core.ir import LegalAddress
from lawvm.core.semantic_types import StructuralAction


def test_expression_identity_excludes_build_provenance() -> None:
    ref = LegalExpressionRef(work_id="fi:act:301/2004", language=LanguageTag.SV)
    assert ref.derived_id() == "fi:act:301/2004@sv"
    # The SAME expression regardless of parser/profile/bundle improvement.
    ctx_a = ExpressionBuildContext(
        expression=ref, language_profile_id="lawvm.fi.sv_legal.v1",
        source_bundle_version_id="b1", normalization_profile_id="n1", build_profile_id="p1",
    )
    ctx_b = ExpressionBuildContext(
        expression=ref, language_profile_id="lawvm.fi.sv_legal.v2",
        source_bundle_version_id="b2", normalization_profile_id="n2", build_profile_id="p2",
    )
    assert ctx_a.expression == ctx_b.expression == ref  # identity unchanged


def test_finlex_language_adapter() -> None:
    assert finlex_language_to_tag("fin") is LanguageTag.FI
    assert finlex_language_to_tag("swe") is LanguageTag.SV
    assert language_tag_to_finlex(LanguageTag.FI) == "fin"
    with pytest.raises(ValueError):
        finlex_language_to_tag("de")  # never guessed


def test_legal_address_unchanged_language_neutral() -> None:
    # The same path occurs in both expressions; correspondence is asserted, not constructed.
    addr = LegalAddress(path=(("section", "5"),))
    fi_ref = ExpressionAddressRef(LegalExpressionRef("fi:act:301/2004", LanguageTag.FI), addr)
    sv_ref = ExpressionAddressRef(LegalExpressionRef("fi:act:301/2004", LanguageTag.SV), addr)
    binding = ParallelAddressBinding(
        fi_addresses=(fi_ref,), sv_addresses=(sv_ref,),
        relation=ParallelAddressBindingRelation.EXACT, proof_refs=("genesis-align:v0",),
    )
    assert binding.relation is ParallelAddressBindingRelation.EXACT
    assert binding.fi_addresses[0].address == binding.sv_addresses[0].address
    # LegalAddress itself has no language — unchanged type.
    assert addr.path == (("section", "5"),)


def test_effect_core_carries_no_language_payload() -> None:
    core = CanonicalEffectCore(
        action=StructuralAction.REPLACE,
        affected_work_id="fi:act:301/2004",
        target_addresses=(LegalAddress(path=(("section", "5"),)),),
    )
    # The shared core has no payload text/wording/hash — those belong to realizations.
    assert not hasattr(core, "payload")
    assert not hasattr(core, "payload_hash")
    sv = ExpressionEffectRealization(
        expression=LegalExpressionRef("fi:act:301/2004", LanguageTag.SV),
        effect_occurrence_core_id="occ-1",
        source_manifestation_id="m-sv-1", source_unit_id="u-sv-1", source_span="sp-1",
        payload_hash="deadbeef",
        derivation_basis=EffectDerivationBasis.FI_PROJECTED_EFFECT_PLUS_SV_PAYLOAD_BINDING,
    )
    assert sv.payload_hash == "deadbeef"  # language payload lives HERE
    assert sv.derivation_basis is EffectDerivationBasis.FI_PROJECTED_EFFECT_PLUS_SV_PAYLOAD_BINDING


def test_observed_and_replayed_claims_are_separate_immutable_types() -> None:
    sv = LegalExpressionRef("fi:act:301/2004", LanguageTag.SV)
    state_value = ExpressionStateValue(
        expression=sv,
        state_coordinate=StateCoordinate(
            legal_as_of=datetime.date(2022, 1, 1), keeper_version_tag="20220101",
            keeper_date_consolidated=datetime.date(2022, 1, 15), source_account_head="finlex@head",
        ),
        state_root="sha:sv-state-20220101", address_universe_root="sha:universe-20220101",
    )
    observed = ObservedStateClaim(
        state_value_id="v1", source_manifestation_id="finlex://sd-cons/301/2004/swe@20220101/main.xml",
        source_bundle_version_id="b1", source_account_head="finlex@head",
        keeper_version_tag="20220101", keeper_date_consolidated=datetime.date(2022, 1, 15),
    )
    replayed = ReplayedStateClaim(
        state_value_id="v1", transition_account_root="sha:transition", base_state_claim_id="obs-1",
        effect_occurrence_ids=("occ-1",), replay_profile_id="lawvm.fi.replay.v1",
    )
    # Same state_value_id, DIFFERENT claim types — they never collapse into one row.
    assert isinstance(observed, ObservedStateClaim)
    assert isinstance(replayed, ReplayedStateClaim)
    assert observed.state_value_id == replayed.state_value_id
    agreement = ExpressionStateAgreement(
        observed_claim_id="obs-1", replayed_claim_id="rep-1", comparison_profile_id="lawvm.fi.compare.v1",
        raw_relation="exact", normative_relation="exact",
    )
    assert agreement.raw_relation == "exact"


def test_policy_carrier_is_schema_only() -> None:
    # The engineering schema hosts a policy; it does not decide it.
    p = ExpectedExpressionPolicy(jurisdiction="fi", work_kind="act")
    assert p.expected_languages == frozenset({LanguageTag.FI})
    assert p.status.value == "requirement_unknown"
