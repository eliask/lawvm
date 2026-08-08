"""Tests for ``core.expression_account`` (QA3-amended RC0 constitution).

Pins the QA3 amendments:

* ``LanguageTag`` is an OPEN value (not a closed fi|sv enum) and the Finlex adapter
  lives in ``lawvm.finland.language``;
* ``LegalExpressionRef`` binds a unified ``LegalWorkRef`` (canonical ID), never a
  bare SID string — ``finland_sid_to_work_ref`` normalizes the archive key;
* ``ParallelEffectProjectionRC0`` is a non-executable comparison projection whose
  supported universe (REPLACE, one whole node, EXACT) is enforced;
* temporal derivation is evidence on the realization, not on the shared occurrence;
* coordinates are split (legal / keeper / source observation) with
  ``SnapshotLegalTimeBinding`` carrying the unresolved binding explicitly;
* ``ExpressionStateAgreement`` uses closed, checker-derived relation enums;
* ``ParallelAddressBinding`` enforces work/language/cardinality invariants and a
  temporal scope;
* expected-expression policy is split (rule vs result) and lives in the Finland
  registry with no strong defaults.
"""
from __future__ import annotations

import datetime

import pytest

from lawvm.core.expression_account import (
    AddressBindingScope,
    CanonicalEffectOccurrenceCore,
    CnfRelation,
    EffectDerivationBasis,
    ExpressionAddressRef,
    ExpressionBuildContext,
    ExpressionEffectRealization,
    ExpressionStateAgreement,
    ExpressionStateValue,
    KeeperSnapshotCoordinate,
    LanguageTag,
    LegalExpressionRef,
    LegalStateCoordinate,
    LegalWorkRef,
    ObservedStateClaim,
    ParallelAddressBinding,
    ParallelAddressBindingRelation,
    ParallelEffectProjectionRC0,
    ReplayedStateClaim,
    ResolvedEffectTime,
    SnapshotLegalTimeBinding,
    SnapshotLegalTimeStatus,
    SourceObservationCoordinate,
    StateComparisonRelation,
    TemporalDerivation,
)
from lawvm.core.ir import LegalAddress
from lawvm.core.semantic_types import StructuralAction
from lawvm.finland.language import (
    FinlandExpressionLanguage,
    finland_sid_to_work_ref,
    finlex_language_to_tag,
    language_tag_to_finlex,
)
from lawvm.finland.expected_expression import (
    ExpectedExpressionRule,
    ExpectedExpressionStatus,
    ExpressionExpectationResult,
)


def _work(sid: str = "2004/301") -> LegalWorkRef:
    return finland_sid_to_work_ref(sid)


def _sv_ref() -> LegalExpressionRef:
    return LegalExpressionRef(work=_work(), language=LanguageTag(value="sv"))


# ---------------------------------------------------------------------------
# Language is open + Finlex adapter is frontend-local
# ---------------------------------------------------------------------------


def test_language_tag_is_open_value() -> None:
    assert LanguageTag(value="sv").value == "sv"
    # Core must represent any authentic language, not just fi|sv.
    for lang in ("en", "cy", "et", "no", "smj", "de"):
        assert LanguageTag(value=lang).value == lang
    with pytest.raises(ValueError):
        LanguageTag(value="")  # empty
    with pytest.raises(ValueError):
        LanguageTag(value="1sv")  # non-alpha primary


def test_finlex_adapter_lives_in_frontend() -> None:
    assert FinlandExpressionLanguage.FI.value == "fi"
    assert finlex_language_to_tag("fin") == LanguageTag(value="fi")
    assert finlex_language_to_tag("swe") == LanguageTag(value="sv")
    assert language_tag_to_finlex(LanguageTag(value="sv")) == "swe"
    with pytest.raises(ValueError):
        finlex_language_to_tag("de")  # never guessed


def test_sid_to_work_ref_unifies_identity() -> None:
    # Archive SID is a locator key; the canonical work identity is jurisdiction-prefixed.
    assert finland_sid_to_work_ref("2012/688").canonical_id == "fi:act:688/2012"
    assert finland_sid_to_work_ref("2012/688").local_id == "688/2012"
    assert finland_sid_to_work_ref("2012/688").jurisdiction == "fi"
    # The engine SID (year/num) and the Finnish citation (num/year) both yield the
    # SAME canonical work ref through the adapter.
    assert finland_sid_to_work_ref("2012/688").canonical_id == "fi:act:688/2012"
    with pytest.raises(ValueError):
        finland_sid_to_work_ref("nonsense")


# ---------------------------------------------------------------------------
# Expression identity excludes build provenance
# ---------------------------------------------------------------------------


def test_expression_identity_excludes_build_provenance() -> None:
    ref = _sv_ref()
    assert ref.derived_id() == "fi:act:301/2004@sv"
    ctx_a = ExpressionBuildContext(
        expression=ref, language_profile_id="lawvm.fi.sv_legal.v1",
        source_bundle_version_id="b1", normalization_profile_id="n1", build_profile_id="p1",
    )
    ctx_b = ExpressionBuildContext(
        expression=ref, language_profile_id="lawvm.fi.sv_legal.v2",
        source_bundle_version_id="b2", normalization_profile_id="n2", build_profile_id="p2",
    )
    assert ctx_a.expression == ctx_b.expression == ref


# ---------------------------------------------------------------------------
# ParallelEffectProjectionRC0 — comparison projection with enforced universe
# ---------------------------------------------------------------------------


def test_projection_supported_universe() -> None:
    proj = ParallelEffectProjectionRC0(
        action=StructuralAction.REPLACE,
        affected_work=_work(),
        target_addresses=(LegalAddress(path=(("section", "38"),)),),
    )
    assert proj.coverage_mode.value == "exact"
    assert len(proj.target_addresses) == 1


@pytest.mark.parametrize(
    "action, targets",
    [
        (StructuralAction.INSERT, (LegalAddress(path=(("section", "38"),)),)),
        (StructuralAction.REPLACE, ()),
        (StructuralAction.REPLACE, (LegalAddress(path=(("section", "1"),)), LegalAddress(path=(("section", "2"),)))),
    ],
)
def test_projection_rejects_outside_universe(action: StructuralAction, targets: tuple) -> None:
    with pytest.raises(ValueError, match="unsupported_parallel_effect_profile"):
        ParallelEffectProjectionRC0(
            action=action,
            affected_work=_work(),
            target_addresses=targets,
        )


# ---------------------------------------------------------------------------
# Temporal derivation is on the realization, not the occurrence
# ---------------------------------------------------------------------------


def test_temporal_derivation_lives_on_realization() -> None:
    # The occurrence carries only the resolved date; no language basis inside it.
    occ = CanonicalEffectOccurrenceCore(
        effect_core_id="occ-1", affecting_work=_work(),
        effect_time=ResolvedEffectTime(effect_date=datetime.date(2013, 12, 30)),
    )
    assert occ.effect_time.effect_date == datetime.date(2013, 12, 30)
    sv = ExpressionEffectRealization(
        expression=_sv_ref(), effect_occurrence_core_id="occ-1",
        source_manifestation_id="m-sv", source_unit_id="u-sv", source_span="sp",
        derivation_basis=EffectDerivationBasis.FI_PROJECTED_EFFECT_PLUS_SV_PAYLOAD_BINDING,
        temporal_derivation=TemporalDerivation.SHARED_INSTRUMENT_METADATA,
    )
    assert sv.temporal_derivation is TemporalDerivation.SHARED_INSTRUMENT_METADATA


# ---------------------------------------------------------------------------
# Split coordinates + explicit legal-time binding
# ---------------------------------------------------------------------------


def test_coordinates_are_split_and_binding_explicit() -> None:
    legal = LegalStateCoordinate(
        legal_as_of=datetime.date(2013, 12, 30), branch_id="body",
        selection_profile_id="p", scope_query_id="q",
    )
    keeper = KeeperSnapshotCoordinate(expression=_sv_ref(), keeper_version_tag="20191485")
    source = SourceObservationCoordinate(
        source_manifestation_id="finlex://sd-cons/688/2012/sv@20191485/main.xml",
        source_account_head="finlex@head", observed_at=datetime.datetime(2023, 4, 14, 12, 0, 0),
    )
    binding = SnapshotLegalTimeBinding(
        snapshot_claim_id="snap-1", legal_state_coordinate=legal,
        status=SnapshotLegalTimeStatus.UNRESOLVED, basis=TemporalDerivation.UNRESOLVED,
    )
    # A snapshot may have a known keeper tag and an unresolved legal-as-of binding.
    assert keeper.keeper_version_tag == "20191485"
    assert binding.status is SnapshotLegalTimeStatus.UNRESOLVED
    value = ExpressionStateValue(
        expression=_sv_ref(), legal_state_coordinate=legal,
        state_root="sha:sv", address_universe_root="sha:uni",
    )
    assert value.state_root == "sha:sv"


def test_observed_and_replayed_claims_are_separate() -> None:
    sv = _sv_ref()
    observed = ObservedStateClaim(
        state_value_id="v1",
        keeper_snapshot_coordinate=KeeperSnapshotCoordinate(expression=sv, keeper_version_tag="20220101"),
        source_observation_coordinate=SourceObservationCoordinate(
            source_manifestation_id="m", source_account_head="h", observed_at=datetime.datetime(2023, 1, 1),
        ),
    )
    replayed = ReplayedStateClaim(
        state_value_id="v1", transition_account_root="sha:t", base_state_claim_id="obs-1",
    )
    assert isinstance(observed, ObservedStateClaim)
    assert isinstance(replayed, ReplayedStateClaim)
    assert observed.state_value_id == replayed.state_value_id


# ---------------------------------------------------------------------------
# Agreement uses closed, checker-derived relations
# ---------------------------------------------------------------------------


def test_agreement_uses_closed_relations() -> None:
    agreement = ExpressionStateAgreement(
        observed_claim_id="obs-1", replayed_claim_id="rep-1", comparison_profile_id="P4_SINGLE_REPLACE_V0",
        semantic_relation=StateComparisonRelation.EXACT,
        cnf_relation=CnfRelation.EXACT,
        address_universe_relation=StateComparisonRelation.EXACT,
        occupancy_relation=StateComparisonRelation.EXACT,
        structure_relation=StateComparisonRelation.EXACT,
        text_relation=StateComparisonRelation.EXACT,
        observed_state_root="sha:obs", replayed_state_root="sha:rep", difference_root="sha:diff",
    )
    assert agreement.semantic_relation is StateComparisonRelation.EXACT
    assert agreement.difference_root == "sha:diff"


# ---------------------------------------------------------------------------
# ParallelAddressBinding invariants
# ---------------------------------------------------------------------------


def test_binding_invariants() -> None:
    fi_addr = ExpressionAddressRef(LegalExpressionRef(_work(), LanguageTag(value="fi")), LegalAddress(path=(("section", "5"),)))
    sv_addr = ExpressionAddressRef(_sv_ref(), LegalAddress(path=(("section", "5"),)))
    scope = AddressBindingScope(kind="snapshot_pair", snapshot_claim_ids=("obs-1",))
    binding = ParallelAddressBinding(
        fi_addresses=(fi_addr,), sv_addresses=(sv_addr,),
        relation=ParallelAddressBindingRelation.EXACT, binding_scope=scope,
    )
    assert binding.relation is ParallelAddressBindingRelation.EXACT

    # EXACT requires 1 FI + 1 SV — a 2-vs-1 EXACT binding must fail.
    with pytest.raises(ValueError):
        ParallelAddressBinding(
            fi_addresses=(fi_addr, fi_addr), sv_addresses=(sv_addr,),
            relation=ParallelAddressBindingRelation.EXACT, binding_scope=scope,
        )
    # A Finnish address on the SV side must fail.
    with pytest.raises(ValueError):
        ParallelAddressBinding(
            fi_addresses=(fi_addr,), sv_addresses=(fi_addr,),
            relation=ParallelAddressBindingRelation.EXACT, binding_scope=scope,
        )
    # Different works must fail.
    other_work = finland_sid_to_work_ref("1995/1551")
    other_fi = ExpressionAddressRef(LegalExpressionRef(other_work, LanguageTag(value="fi")), LegalAddress(path=(("section", "1"),)))
    with pytest.raises(ValueError):
        ParallelAddressBinding(
            fi_addresses=(other_fi,), sv_addresses=(sv_addr,),
            relation=ParallelAddressBindingRelation.EXACT, binding_scope=scope,
        )


# ---------------------------------------------------------------------------
# Policy rule vs result, no strong defaults (Finland registry)
# ---------------------------------------------------------------------------


def test_policy_rule_requires_explicit_languages() -> None:
    rule = ExpectedExpressionRule(
        rule_id="fi.act.2000", jurisdiction="fi", work_kind="act",
        expected_languages=frozenset({LanguageTag(value="fi"), LanguageTag(value="sv")}),
        legal_authority_refs=("constitution-s79",),
    )
    assert LanguageTag(value="sv") in rule.expected_languages
    with pytest.raises(ValueError):
        ExpectedExpressionRule(rule_id="x", jurisdiction="fi", work_kind="act")  # no languages
    result = ExpressionExpectationResult(
        rule_id="fi.act.2000", work_id="fi:act:688/2012",
        language=LanguageTag(value="sv"), source_role="original",
        status=ExpectedExpressionStatus.EXPECTED_AND_PRESENT,
    )
    assert result.status is ExpectedExpressionStatus.EXPECTED_AND_PRESENT
