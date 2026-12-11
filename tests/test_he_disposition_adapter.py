"""Adversarial tests for the Integration-M1 HE op-disposition adapter .

Two layers:

* the jurisdiction-neutral account + emitter (:mod:`lawvm.core.assessment_bundle`), driven with
  an INJECTED resolver so every classification path (matched / source-only / reference-only /
  kind-mismatch / duplicate / propagated resolver defect) and every wire-shape invariant is
  exercised hermetically;
* the FI adapter (:mod:`lawvm.finland.he_disposition_adapter`) driven on a SYNTHETIC modern-HE
  AKN reference + a matching PDF reading, proving the REAL two-independent-paths promotion mints
  a ``ReferenceExact`` on byte identity and escalates a whitespace-differing body to
  ``EQUIVALENCE_MASKING_RISK`` — never a false ReferenceExact.
"""
import json

import pytest

from lawvm.core.assessment_bundle import (
    ENGINE_LINEAGE_KIND,
    REFERENCE_ENGINE_LINEAGE_CLASSES,
    REQUIRED_FIELDS,
    SCHEMA_ID,
    SOURCE_ENGINE_LINEAGE_CLASSES,
    STRICT_EQUIVALENCE_SPEC_REF,
    AssessmentBundleShapeError,
    MatchedOutcome,
    Occurrence,
    assess_universe,
    build_assessment_bundle,
    canonical_json,
    structural_check,
)
from lawvm.core.source_document.disposition import (
    ReferenceExact,
    Unresolved,
    UnresolvedReason,
)
from lawvm.finland.he_disposition_adapter import (
    CONSUMER_PROFILE_ID,
    POLICY_ID,
    PRODUCER_ID,
    HEAssessmentInputs,
    _make_resolver,
    assess_he_operations,
)
from lawvm.finland.assessment_reason_projection import ASSESSMENT_V1_REASON_PROJECTION
from lawvm.finland.he_independent_lowering import (
    lower_xml_reference_independently,
)
from lawvm.finland.he_proposed_effect_reading import operation_locus_key

_SEC = "§"

# --------------------------------------------------------------------------- #
# Helpers.                                                                     #
# --------------------------------------------------------------------------- #


def _modern_xml(clause: str, bodies: dict[str, str] | None = None) -> bytes:
    sections = "".join(
        f'<section eId="bill_1__sec_{label}"><p>{text}</p></section>'
        for label, text in (bodies or {}).items()
    )
    wrapper = (
        f'<hcontainer name="statuteProvisionsWrapper">{sections}</hcontainer>' if sections else ""
    )
    return (
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"><act><mainBody>'
        '<hcontainer name="bills"><hcontainer name="bill" eId="bill_1">'
        f'<hcontainer name="enactingClause"><p>{clause}</p></hcontainer>{wrapper}'
        "</hcontainer></hcontainer></mainBody></act></akomaNtoso>"
    ).encode()


_BODY5 = "Viidennen pykalan uusi teksti riittavan pitkana vertailua varten."
_REPLACE_CLAUSE = (
    f"Eduskunnan paatoksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} seuraavasti:"
)


def _occ(side: str, local: str, key: str, action: str, payload: str | None) -> Occurrence:
    return Occurrence(side=side, local_id=local, match_key=key, action=action, payload=payload, raw_ref=key)


def _rx_resolver(source_occ: Occurrence, reference_occ: Occurrence) -> MatchedOutcome:
    """An injected resolver that mints a byte-identical ReferenceExact (empty fired receipt)."""
    return MatchedOutcome(
        disposition=ReferenceExact(reference_id=source_occ.match_key, equivalence_id="test:strict"),
        fired_difference_classes=(),
        candidate_payload=source_occ.payload,
        reference_payload=reference_occ.payload,
    )


def _emit(account):
    return build_assessment_bundle(
        account,
        reason_projection=ASSESSMENT_V1_REASON_PROJECTION,
        producer_id=PRODUCER_ID,
        consumer_profile_id=CONSUMER_PROFILE_ID,
        policy_id=POLICY_ID,
        source_package_refs=["xml:x", "pdf:p"],
        source_signature_ref="sig:src",
        
        #  — non-empty + disjoint from the reference lane's classes.
        source_signature_components=[(ENGINE_LINEAGE_KIND, cls) for cls in SOURCE_ENGINE_LINEAGE_CLASSES],
        reference_signature_ref="sig:ref",
        reference_signature_components=[(ENGINE_LINEAGE_KIND, cls) for cls in REFERENCE_ENGINE_LINEAGE_CLASSES],
        equivalence_implementation_digest="dig",
        candidate_grounding_component_hex="a" * 64,
        reference_grounding_component_hex="b" * 64,
    )


# --------------------------------------------------------------------------- #
# The generic account: totality + every classification path.                  #
# --------------------------------------------------------------------------- #


class TestUniverseAccount:
    def test_universe_is_total_and_census_sums_to_unit_count(self) -> None:
        source = [_occ("source", "s0", "5", "replace", _BODY5), _occ("source", "s1", "9", "insert", "b")]
        reference = [_occ("reference", "r0", "5", "replace", _BODY5), _occ("reference", "r1", "11", "repeal", None)]
        acc = assess_universe(
            source, reference, resolve_matched=_rx_resolver, source_lowering_id="src", reference_lowering_id="ref"
        )
        # matched(5) + source_only(9) + reference_only(11) = 3 units, each exactly one disposition.
        assert len(acc.units) == 3
        assert sum(acc.lawvm_census().values()) == len(acc.units)
        classifications = {u.unit_id: u.classification for u in acc.units}
        assert classifications["unit:5"] == "matched"
        assert classifications["unit:9"] == "source_only"
        assert classifications["unit:11"] == "reference_only"

    def test_source_only_maps_to_witness_disagreement_carrying_the_source_id(self) -> None:
        acc = assess_universe(
            [_occ("source", "s0", "9", "insert", "b")], [],
            resolve_matched=_rx_resolver, source_lowering_id="s", reference_lowering_id="r",
        )
        (unit,) = acc.units
        assert unit.classification == "source_only"
        assert unit.source_occ is not None and unit.source_occ.local_id == "s0"
        assert unit.reference_occ is None
        assert isinstance(unit.disposition, Unresolved)
        assert unit.disposition.reason is UnresolvedReason.WITNESS_DISAGREEMENT

    def test_reference_only_maps_to_census_incomplete_source_unit_missing(self) -> None:
        acc = assess_universe(
            [], [_occ("reference", "r0", "11", "repeal", None)],
            resolve_matched=_rx_resolver, source_lowering_id="s", reference_lowering_id="r",
        )
        (unit,) = acc.units
        assert unit.classification == "reference_only"
        assert isinstance(unit.disposition, Unresolved)
        assert unit.disposition.reason is UnresolvedReason.CENSUS_INCOMPLETE

    def test_same_action_duplicate_poisons_the_whole_ambiguous_locus(self) -> None:
        # CHANGED : a same-action duplicate no longer keeps a FIRST-wins
        # representative that could silently mint a ReferenceExact. The whole ambiguous source
        # locus is poisoned: NO source representative, BOTH occurrences are OWNERSHIP_CONFLICT
        # duplicate units, and the reference side (with its own lone rep) becomes reference_only.
        source = [
            _occ("source", "s0", "5", "replace", _BODY5),
            _occ("source", "s1", "5", "replace", _BODY5),  # ambiguous same-key occurrence
        ]
        reference = [_occ("reference", "r0", "5", "replace", _BODY5)]
        acc = assess_universe(
            source, reference, resolve_matched=_rx_resolver, source_lowering_id="s", reference_lowering_id="r"
        )
        # No matched RX for key 5 — the ambiguous source locus is entirely typed-unresolved.
        assert not any(isinstance(u.disposition, ReferenceExact) for u in acc.units)
        dups = [u for u in acc.units if u.classification == "duplicate"]
        assert len(dups) == 2
        assert all(
            isinstance(u.disposition, Unresolved)
            and u.disposition.reason is UnresolvedReason.OWNERSHIP_CONFLICT
            for u in dups
        )
        assert {u.unit_id for u in dups} == {"dup:source:s0", "dup:source:s1"}
        # The reference rep at key 5 surfaces as reference_only (its source counterpart is poisoned).
        ref_only = next(u for u in acc.units if u.classification == "reference_only")
        assert ref_only.unit_id == "unit:5"
        assert len(acc.units) == 3
        assert sum(acc.lawvm_census().values()) == len(acc.units)

    def test_within_side_contradiction_gives_no_representative(self) -> None:
        source = [
            _occ("source", "s0", "5", "replace", _BODY5),
            _occ("source", "s1", "5", "repeal", None),  # materially different action, same target
        ]
        acc = assess_universe(
            source, [], resolve_matched=_rx_resolver, source_lowering_id="s", reference_lowering_id="r"
        )
        # No matched/source_only unit for key 5 — BOTH occurrences are typed contradiction dups.
        assert {u.classification for u in acc.units} == {"duplicate"}
        assert all(
            isinstance(u.disposition, Unresolved)
            and u.disposition.reason is UnresolvedReason.WITHIN_SOURCE_CONTRADICTION
            for u in acc.units
        )
        assert len(acc.units) == 2

    def test_kind_mismatch_is_witness_disagreement(self) -> None:
        acc = assess_universe(
            [_occ("source", "s0", "5", "replace", _BODY5)],
            [_occ("reference", "r0", "5", "insert", _BODY5)],
            resolve_matched=_rx_resolver, source_lowering_id="s", reference_lowering_id="r",
        )
        (unit,) = acc.units
        assert unit.classification == "kind_mismatch"
        assert isinstance(unit.disposition, Unresolved)
        assert unit.disposition.reason is UnresolvedReason.WITNESS_DISAGREEMENT

    @pytest.mark.parametrize("exc_type", [TypeError, RuntimeError])
    def test_resolver_exception_propagates_out_of_the_account(self, exc_type: type[Exception]) -> None:
        # Resolvers are total; a raise is a defect, never minted into a census disposition.
        def boom(_s: Occurrence, _r: Occurrence) -> MatchedOutcome:
            raise exc_type("resolver defect")

        source = [_occ("source", "s0", "5", "replace", _BODY5)]
        reference = [_occ("reference", "r0", "5", "replace", _BODY5)]
        with pytest.raises(exc_type, match="resolver defect"):
            assess_universe(
                source, reference, resolve_matched=boom, source_lowering_id="s", reference_lowering_id="r"
            )


# --------------------------------------------------------------------------- #
# Task #39: keying on the FULLY-SPECIFIED OPERATION LOCUS de-poisons §137.       #
# --------------------------------------------------------------------------- #


def _locus_occ(
    side: str,
    local: str,
    action: str,
    target_ref: str,
    payload: str | None,
    *,
    relocation_dest: str = "",
) -> Occurrence:
    """An occurrence keyed on the REAL fully-specified operation-locus key ."""
    return Occurrence(
        side=side,
        local_id=local,
        match_key=operation_locus_key(action, target_ref, relocation_dest=relocation_dest),
        action=action,
        payload=payload,
        raw_ref=target_ref,
    )


class TestOperationLocusKeyDePoisons137:
    def test_replace_and_insert_at_one_section_no_longer_collide_both_match(self) -> None:
        # THE REAL HE 1/2023 §137 CASE: BOTH witnesses read a `replace` of 137/1 AND an `insert`
        # at 137/1. A target-only key collapsed them onto ONE poisoned locus (no representative on
        # either side → no matched cell → 4 WITHIN_SOURCE_CONTRADICTION dup units). The fully-
        # specified operation-locus key makes them two DISTINCT loci, so each matches independently.
        ref = "9/2023/137/1"
        source = [
            _locus_occ("source", "s0", "replace", ref, _BODY5),
            _locus_occ("source", "s1", "insert", ref, "uusi momentti"),
        ]
        reference = [
            _locus_occ("reference", "r0", "replace", ref, _BODY5),
            _locus_occ("reference", "r1", "insert", ref, "uusi momentti"),
        ]
        acc = assess_universe(
            source, reference, resolve_matched=_rx_resolver, source_lowering_id="s", reference_lowering_id="r"
        )
        # Two MATCHED cells (replace-pair + insert-pair), ZERO duplicate/contradiction units.
        classifications = sorted(u.classification for u in acc.units)
        assert classifications == ["matched", "matched"]
        assert not any(u.classification == "duplicate" for u in acc.units)
        assert not any(
            isinstance(u.disposition, Unresolved)
            and u.disposition.reason
            in (UnresolvedReason.WITHIN_SOURCE_CONTRADICTION, UnresolvedReason.OWNERSHIP_CONFLICT)
            for u in acc.units
        )
        # The insert unit is keyed at its insertion-DESTINATION locus, distinct from the modify unit.
        unit_ids = {u.unit_id for u in acc.units}
        assert f"unit:{operation_locus_key('replace', ref)}" in unit_ids
        assert f"unit:{operation_locus_key('insert', ref)}" in unit_ids
        assert operation_locus_key("insert", ref) != operation_locus_key("replace", ref)
        # Completeness invariant preserved: every occurrence still yields a unit (2 pairs -> 2 units).
        assert sum(acc.lawvm_census().values()) == len(acc.units) == 2

    def test_same_locus_different_action_still_within_source_contradiction(self) -> None:
        # A GENUINE contradiction — a replace AND a repeal of the EXACT same subsection (both are
        # modifications of the existing provision → ONE `mod` locus) — must STILL collide and type
        # WITHIN_SOURCE_CONTRADICTION. The locus key is NOT the raw action, so this does not slip
        # through as two distinct keys.
        ref = "123/2020/5/2"
        source = [
            _locus_occ("source", "s0", "replace", ref, _BODY5),
            _locus_occ("source", "s1", "repeal", ref, None),
        ]
        acc = assess_universe(
            source, [], resolve_matched=_rx_resolver, source_lowering_id="s", reference_lowering_id="r"
        )
        assert {u.classification for u in acc.units} == {"duplicate"}
        assert all(
            isinstance(u.disposition, Unresolved)
            and u.disposition.reason is UnresolvedReason.WITHIN_SOURCE_CONTRADICTION
            for u in acc.units
        )
        assert len(acc.units) == 2

    def test_same_locus_same_action_still_ownership_conflict(self) -> None:
        # Two INSERTS at the SAME fully-specified insertion-destination (same action, same locus)
        # stay an OWNERSHIP_CONFLICT — the finer key does not de-poison a same-action collision.
        ref = "123/2020/5"
        source = [
            _locus_occ("source", "s0", "insert", ref, "uusi 5 a §"),
            _locus_occ("source", "s1", "insert", ref, "uusi 5 a §"),
        ]
        acc = assess_universe(
            source, [], resolve_matched=_rx_resolver, source_lowering_id="s", reference_lowering_id="r"
        )
        assert {u.classification for u in acc.units} == {"duplicate"}
        assert all(
            isinstance(u.disposition, Unresolved)
            and u.disposition.reason is UnresolvedReason.OWNERSHIP_CONFLICT
            for u in acc.units
        )
        assert len(acc.units) == 2

    def test_relabel_and_replace_at_one_provision_no_longer_collide_both_match(self) -> None:
        # THE REVIEW DEFECT: a `relabel` (label/relocation, `rel` family + destination) and a
        # `replace` (content modification, `mod`) of the SAME source provision were FALSELY collided
        # by the coarse {insert}/{else->mod} binary. They are DISTINCT loci: each now matches
        # independently instead of poisoning the locus as a false WITHIN_SOURCE_CONTRADICTION.
        ref = "654/1992/11/4"
        dest = "654/1992/6"
        source = [
            _locus_occ("source", "s0", "replace", ref, _BODY5),
            _locus_occ("source", "s1", "relabel", ref, None, relocation_dest=dest),
        ]
        reference = [
            _locus_occ("reference", "r0", "replace", ref, _BODY5),
            _locus_occ("reference", "r1", "relabel", ref, None, relocation_dest=dest),
        ]
        acc = assess_universe(
            source, reference, resolve_matched=_rx_resolver, source_lowering_id="s", reference_lowering_id="r"
        )
        assert sorted(u.classification for u in acc.units) == ["matched", "matched"]
        assert not any(
            isinstance(u.disposition, Unresolved)
            and u.disposition.reason
            in (UnresolvedReason.WITHIN_SOURCE_CONTRADICTION, UnresolvedReason.OWNERSHIP_CONFLICT)
            for u in acc.units
        )
        assert sum(acc.lawvm_census().values()) == len(acc.units) == 2


# --------------------------------------------------------------------------- #
# The wire emission: 18 fields, RX cell shape, determinism, structural check.  #
# --------------------------------------------------------------------------- #


class TestBundleEmission:
    def _mixed_account(self):
        source = [
            _occ("source", "s0", "5", "replace", _BODY5),   # -> RX
            _occ("source", "s1", "9", "insert", "b"),        # -> source_only
        ]
        reference = [
            _occ("reference", "r0", "5", "replace", _BODY5),
            _occ("reference", "r1", "11", "repeal", None),   # -> reference_only
        ]
        return assess_universe(
            source, reference, resolve_matched=_rx_resolver, source_lowering_id="s", reference_lowering_id="r"
        )

    def test_bundle_has_exactly_18_fields_and_passes_structural_check(self) -> None:
        bundle = _emit(self._mixed_account())
        assert set(bundle) == set(REQUIRED_FIELDS)
        assert len(REQUIRED_FIELDS) == 18
        assert bundle["schema_id"] == SCHEMA_ID
        structural_check(bundle)  # must not raise

    def test_reference_exact_cell_carries_empty_receipt_strict_spec_and_disjoint_lineages(self) -> None:
        bundle = _emit(self._mixed_account())
        ledger = {row["unit"]: row for row in bundle["disposition_ledger"]}
        rx = ledger["unit:5"]["disposition"]
        assert rx["variant"] == "reference_exact"
        assert rx["equivalence_spec_ref"] == STRICT_EQUIVALENCE_SPEC_REF
        # strict spec => EMPTY materiality scope (only byte identity certifies).
        spec = next(s for s in bundle["equivalence_specs"] if s["spec_ref"] == STRICT_EQUIVALENCE_SPEC_REF)
        assert spec["materiality_scope"] == {"inert_classes": [], "material_classes": []}
        # the cited comparator carries an EMPTY fired-difference receipt (byte identity).
        (ev_ref,) = rx["comparison_evidence_refs"]
        ev = next(e for e in bundle["comparison_evidence"] if e["evidence_ref"] == ev_ref)
        assert ev["fired_difference_classes"] == []
        assert ev["polarity"] == "supports"
        # the candidate + reference signatures are lineage-DISJOINT on the engine axis.
        sigs = {s["signature_ref"]: {c["value"] for c in s["components"]} for s in bundle["dependency_signatures"]}
        cand = sigs[rx["candidate_dependency_signature_ref"]]
        ref = sigs[rx["reference_dependency_signature_ref"]]
        assert cand and ref and not (cand & ref)

    def test_only_reference_exact_cells_emit_claims_and_evidence(self) -> None:
        bundle = _emit(self._mixed_account())
        # exactly one RX cell -> exactly one candidate claim, one reference claim, one evidence.
        assert len(bundle["candidate_claims"]) == 1
        assert len(bundle["reference_claims"]) == 1
        assert len(bundle["comparison_evidence"]) == 1
        # unresolved cells carry NO corroborated variant and no fabricated audit facts.
        assert bundle["audit_facts"] == []
        assert bundle["alignment_evidence"] == []
        # CHANGED : view_requirements is the NON-EMPTY exact-only view — one
        
        # accepted-basis evaluator). Here the sole RX cell (unit:5) is the sole requirement.
        assert bundle["view_requirements"] == [
            {"unit": "unit:5", "dimension": "unicode_codepoints", "accepted_bases": ["reference_exact"]}
        ]

    def test_reference_exact_carries_both_equal_claim_values(self) -> None:
        #  BOTH independent claim values are present AND byte-equal, so the
        # validator can PERFORM the equality itself (a reference_exact whose values differ is
        # refused REFERENCE_VALUE_MISMATCH).
        bundle = _emit(self._mixed_account())
        (cand,) = bundle["candidate_claims"]
        (ref,) = bundle["reference_claims"]
        assert cand["value"] == ref["value"]
        assert cand["value"]["codepoints"] == [ord(c) for c in _BODY5]

    def test_reference_exact_downgrades_fail_closed_when_values_absent(self) -> None:
        #  a ReferenceExact the wire cannot carry as reliance-grade
        # (a missing candidate/reference value) is DOWNGRADED to a typed Unresolved, NEVER emitted
        # as a reference_exact the validator would refuse.
        def _rx_without_values(s: Occurrence, r: Occurrence) -> MatchedOutcome:
            return MatchedOutcome(
                disposition=ReferenceExact(reference_id=s.match_key, equivalence_id="test:strict"),
                fired_difference_classes=(),
                candidate_payload=None,
                reference_payload=None,
            )

        acc = assess_universe(
            [_occ("source", "s0", "5", "replace", _BODY5)],
            [_occ("reference", "r0", "5", "replace", _BODY5)],
            resolve_matched=_rx_without_values, source_lowering_id="s", reference_lowering_id="r",
        )
        bundle = _emit(acc)
        assert bundle["disposition_census"]["by_class"] == {"unresolved": 1}
        assert bundle["candidate_claims"] == []
        structural_check(bundle)

    def test_declared_census_matches_assessment_vocabulary(self) -> None:
        bundle = _emit(self._mixed_account())
        census = bundle["disposition_census"]
        assert census["by_class"] == {"reference_exact": 1, "unresolved": 2}
        
        assert census["by_reason"] == {"witness_disagreement": 1, "census_incomplete": 1}

    def test_emission_is_canonical_and_deterministic(self) -> None:
        a = _emit(self._mixed_account())
        b = _emit(self._mixed_account())
        assert canonical_json(a) == canonical_json(b)

    def test_universe_enumeration_receipts_are_replayable(self) -> None:
        bundle = _emit(self._mixed_account())
        receipts = {r["side"]: r for r in bundle["universe_enumeration_receipts"]}
        assert receipts["source"]["occurrence_count"] == 2
        assert receipts["reference"]["occurrence_count"] == 2
        assert [o["match_key"] for o in receipts["source"]["occurrences"]] == ["5", "9"]

    def test_structural_check_rejects_a_census_tampered_bundle(self) -> None:
        bundle = _emit(self._mixed_account())
        bundle["disposition_census"]["by_class"]["reference_exact"] = 99
        with pytest.raises(AssessmentBundleShapeError):
            structural_check(bundle)

    def test_structural_check_rejects_an_out_of_universe_ledger_cell(self) -> None:
        bundle = _emit(self._mixed_account())
        bundle["disposition_ledger"].append(
            {"unit": "unit:stray", "dimension": "unicode_codepoints", "disposition": {"variant": "unresolved", "reason": "census_incomplete"}}
        )
        with pytest.raises(AssessmentBundleShapeError):
            structural_check(bundle)


class TestReasonTranslation:
    """The producer's DECLARED reason projection is the only reason vocabulary the wire speaks."""

    def test_lawvm_only_reasons_map_to_nearest_assessment_tokens(self) -> None:
        
        projection = ASSESSMENT_V1_REASON_PROJECTION
        assert projection.token(
            UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE
        ) == "no_verifying_evidence"
        assert projection.token(UnresolvedReason.EQUIVALENCE_MASKING_RISK) == "content_difference"
        assert projection.token(
            UnresolvedReason.INDEPENDENT_APPLY_DISAGREEMENT
        ) == "witness_disagreement"
        assert projection.token(UnresolvedReason.WITHIN_SOURCE_CONTRADICTION) == "source_ambiguous"
        
        assert projection.token(UnresolvedReason.CONTENT_DIFFERENCE) == "content_difference"
        assert projection.token(UnresolvedReason.CENSUS_INCOMPLETE) == "census_incomplete"

    def test_every_lawvm_reason_has_a_mapping(self) -> None:
        for reason in UnresolvedReason:
            assert isinstance(ASSESSMENT_V1_REASON_PROJECTION.token(reason), str)

    def test_collapsed_members_are_exactly_the_documented_v1_gaps(self) -> None:
        # The declaration and the token table must agree in both directions: a member whose token
        # differs from the LawVM token owes a receipt, and nothing else does.
        projection = ASSESSMENT_V1_REASON_PROJECTION
        assert projection.collapsed == frozenset(
            {
                UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE.value,
                UnresolvedReason.INDEPENDENT_APPLY_DISAGREEMENT.value,
                UnresolvedReason.EQUIVALENCE_MASKING_RISK.value,
                UnresolvedReason.WITHIN_SOURCE_CONTRADICTION.value,
                UnresolvedReason.OWNERSHIP_CONFLICT.value,
                UnresolvedReason.POSITION_UNVERIFIED.value,
                UnresolvedReason.EMPTY_NO_CLAIM.value,
            }
        )
        for reason in UnresolvedReason:
            collapses = reason.value in projection.collapsed
            assert (projection.receipt(reason) is not None) is collapses

    def test_lossy_emission_carries_the_wire_token_and_its_receipt(self) -> None:
        # Production path: a matched cell the FI resolver could not re-derive through a SECOND
        # independent lowering comes back Unresolved(INDEPENDENT_PATH_UNAVAILABLE); the wire can only
        # say the honest nearest v1 token, and the collapse is conserved on the account's projection.
        def _independent_path_unavailable(s: Occurrence, _r: Occurrence) -> MatchedOutcome:
            return MatchedOutcome(
                disposition=Unresolved(
                    reason=UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE,
                    required_action="second_independent_lowering",
                ),
            )

        account = assess_universe(
            [_occ("source", "s0", "5", "replace", _BODY5)],
            [_occ("reference", "r0", "5", "replace", _BODY5)],
            resolve_matched=_independent_path_unavailable,
            source_lowering_id="s",
            reference_lowering_id="r",
        )
        bundle = _emit(account)
        (row,) = bundle["disposition_ledger"]
        assert row["disposition"] == {
            "variant": "unresolved",
            "reason": "no_verifying_evidence",
        }
        # The precise LawVM reason survives on the receipt and in the lawvm-native census, never
        # fabricated into an exact v1 member.
        assert account.lawvm_census() == {
            "unresolved:independent_path_unavailable": 1
        }
        (receipt,) = account.projection_loss_receipts(ASSESSMENT_V1_REASON_PROJECTION)
        assert receipt.collapsed_distinctions[0].source_value == (
            UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE.value
        )
        assert receipt.collapsed_distinctions[0].target_value == "no_verifying_evidence"
        assert receipt.target_schema == "lawvm.unresolved_reason.v1"
        assert receipt.authorizes_mutation is False

    def test_exact_wire_reasons_owe_no_projection_loss_receipt(self) -> None:
        # source_only -> witness_disagreement and reference_only -> census_incomplete are exact v1
        # members, so the account owes no receipt for them.
        account = assess_universe(
            [_occ("source", "s0", "9", "insert", "b")],
            [_occ("reference", "r0", "11", "repeal", None)],
            resolve_matched=_rx_resolver,
            source_lowering_id="s",
            reference_lowering_id="r",
        )
        bundle = _emit(account)
        reasons = sorted(row["disposition"]["reason"] for row in bundle["disposition_ledger"])
        assert reasons == ["census_incomplete", "witness_disagreement"]
        assert account.projection_loss_receipts(ASSESSMENT_V1_REASON_PROJECTION) == ()


# --------------------------------------------------------------------------- #
# The REAL FI resolver + full adapter e2e (two-independent-paths promotion).   #
# --------------------------------------------------------------------------- #


class TestRealResolver:
    def test_byte_identical_independent_match_promotes_to_reference_exact(self) -> None:
        xml = _modern_xml(_REPLACE_CLAUSE, bodies={"5": f"5 {_SEC} {_BODY5}"})
        akn = lower_xml_reference_independently(xml)
        resolve = _make_resolver(xml, akn)
        s = _occ("source", "s0", "123/2020/5", "replace", _BODY5)
        r = _occ("reference", "r0", "123/2020/5", "replace", _BODY5)
        out = resolve(s, r)
        assert isinstance(out.disposition, ReferenceExact)
        assert out.fired_difference_classes == ()

    def test_whitespace_differing_match_is_masking_risk_not_reference_exact(self) -> None:
        xml = _modern_xml(_REPLACE_CLAUSE, bodies={"5": f"5 {_SEC} {_BODY5}"})
        akn = lower_xml_reference_independently(xml)
        resolve = _make_resolver(xml, akn)
        s = _occ("source", "s0", "123/2020/5", "replace", _BODY5.replace(" ", "  ", 1))
        r = _occ("reference", "r0", "123/2020/5", "replace", _BODY5)
        out = resolve(s, r)
        assert isinstance(out.disposition, Unresolved)
        assert out.disposition.reason is UnresolvedReason.EQUIVALENCE_MASKING_RISK


class TestAdapterEndToEnd:
    def test_synthetic_he_yields_total_universe_and_a_reference_exact(self) -> None:
        xml = _modern_xml(_REPLACE_CLAUSE, bodies={"5": f"5 {_SEC} {_BODY5}"})
        reading = (
            "Laki testilain muuttamisesta\n"
            f"Eduskunnan paatoksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} seuraavasti:\n"
            f"5 {_SEC} {_BODY5}\n"
        )
        report = assess_he_operations(
            HEAssessmentInputs(
                xml_bytes=xml, reading_text=reading, he_year=2020, he_number=1,
                source_package_refs=("xml:x", "pdf:p"),
            )
        )
        assert report.unit_count >= 1
        assert report.reference_exact_count >= 1
        assert sum(report.lawvm_census.values()) == report.unit_count
        structural_check(report.bundle)
        assert set(report.bundle) == set(REQUIRED_FIELDS)
        # canonical + deterministic serialization.
        assert report.canonical_json() == canonical_json(report.bundle)
        # The stronger internal operation proof is durable in a SEPARATE sidecar.
        # It conserves every native RX, stores no HE body text, and cannot grant replay.
        assert len(report.operation_claims) == report.reference_exact_count
        overlay = json.loads(report.operation_overlay_json())
        assert overlay["claim_count"] == report.reference_exact_count
        assert overlay["claims"]
        claim = overlay["claims"][0]
        assert claim["action"] == "replace"
        assert claim["target_reference"] == "123/2020/5"
        assert claim["payload_present"] is True
        assert claim["effect_execution_authorization"] is False
        assert _BODY5 not in report.operation_overlay_json()
        assert "operation_claims" not in report.bundle
        assert "claims" not in report.bundle

    @pytest.mark.parametrize("exc_type", [TypeError, RuntimeError])
    def test_promotion_defect_propagates_through_the_production_entrypoint(
        self, exc_type: type[Exception], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The matched cell reaches the real resolver; a raise there is a defect that escapes
        # assess_he_operations rather than becoming a census_incomplete unit.
        import lawvm.finland.he_disposition_adapter as adapter

        def boom(*_args: object, **_kwargs: object) -> object:
            raise exc_type("promotion defect")

        monkeypatch.setattr(adapter, "independent_promotion", boom)
        xml = _modern_xml(_REPLACE_CLAUSE, bodies={"5": f"5 {_SEC} {_BODY5}"})
        reading = (
            f"Eduskunnan paatoksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} seuraavasti:\n"
            f"5 {_SEC} {_BODY5}\n"
        )
        with pytest.raises(exc_type, match="promotion defect"):
            assess_he_operations(
                HEAssessmentInputs(xml_bytes=xml, reading_text=reading, he_year=2020, he_number=1)
            )

    @pytest.mark.parametrize("exc_type", [TypeError, RuntimeError])
    def test_clause_lowering_defect_propagates_through_the_production_entrypoint(
        self, exc_type: type[Exception], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A clause-parser raise is a defect, not a drop:source sentinel.
        import lawvm.finland.he_disposition_adapter as adapter

        def boom(*_args: object, **_kwargs: object) -> object:
            raise exc_type("clause defect")

        monkeypatch.setattr(adapter, "_parse_one_clause", boom)
        xml = _modern_xml(_REPLACE_CLAUSE, bodies={"5": f"5 {_SEC} {_BODY5}"})
        reading = (
            f"Eduskunnan paatoksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} seuraavasti:\n"
            f"5 {_SEC} {_BODY5}\n"
        )
        with pytest.raises(exc_type, match="clause defect"):
            assess_he_operations(
                HEAssessmentInputs(xml_bytes=xml, reading_text=reading, he_year=2020, he_number=1)
            )

    def test_broken_xml_is_blocking_incomplete_reference_enumeration(self) -> None:
        # CHANGED : an unparsable XML reference is a FAILED lowering lane, not an
        # empty-success one. It must surface as a BLOCKING incomplete-enumeration condition: a typed
        # ``enumeration:reference`` sentinel unit + a coverage receipt marking the universe non-clean
        # — never an empty "total" that looks complete. The universe still stays total & conformant.
        reading = (
            f"Eduskunnan paatoksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} seuraavasti:\n"
            f"5 {_SEC} {_BODY5}\n"
        )
        report = assess_he_operations(
            HEAssessmentInputs(
                xml_bytes=b"<not-valid-xml", reading_text=reading, he_year=2020, he_number=1,
            )
        )
        assert sum(report.lawvm_census.values()) == report.unit_count
        assert report.reference_exact_count == 0
        assert report.operation_claims == ()
        # the blocking sentinel unit is present and typed CENSUS_INCOMPLETE.
        sentinel = next(u for u in report.account.units if u.unit_id == "enumeration:reference")
        assert isinstance(sentinel.disposition, Unresolved)
        assert sentinel.disposition.reason is UnresolvedReason.CENSUS_INCOMPLETE
        # the account marks the reference enumeration incomplete (a blocking, not empty-success, lane).
        assert report.account.reference_enumeration_complete is False
        # the coverage receipt reflects the blocking verdict (canonical-JSON re-parse -> typed dict).
        receipts = json.loads(canonical_json(report.bundle))["coverage_receipts"]
        assert receipts[0]["reference_enumeration_complete"] is False
        assert receipts[0]["enumeration_complete"] is False
        assert receipts[0]["blocking_incomplete_enumeration"] is True
        structural_check(report.bundle)
