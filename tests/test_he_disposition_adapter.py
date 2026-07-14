"""Adversarial tests for the Integration-M1 HE op-disposition adapter (task #20).

Two layers:

* the jurisdiction-neutral account + emitter (:mod:`lawvm.core.assessment_bundle`), driven with
  an INJECTED resolver so every classification path (matched / source-only / reference-only /
  kind-mismatch / duplicate / mid-enumeration exception) and every wire-shape invariant is
  exercised hermetically;
* the FI adapter (:mod:`lawvm.finland.he_disposition_adapter`) driven on a SYNTHETIC modern-HE
  AKN reference + a matching PDF reading, proving the REAL two-independent-paths promotion mints
  a ``ReferenceExact`` on byte identity and escalates a whitespace-differing body to
  ``EQUIVALENCE_MASKING_RISK`` — never a false ReferenceExact.
"""
from __future__ import annotations

import pytest

from lawvm.core.assessment_bundle import (
    REQUIRED_FIELDS,
    SCHEMA_ID,
    STRICT_EQUIVALENCE_SPEC_REF,
    AssessmentBundleShapeError,
    MatchedOutcome,
    Occurrence,
    assess_universe,
    build_assessment_bundle,
    canonical_json,
    reason_projection,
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
from lawvm.finland.he_independent_lowering import (
    INDEPENDENT_AKN_LINEAGE,
    SOURCE_SHARED_PARSER_LINEAGE,
    lower_xml_reference_independently,
)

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
    ).encode("utf-8")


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
        producer_id=PRODUCER_ID,
        consumer_profile_id=CONSUMER_PROFILE_ID,
        policy_id=POLICY_ID,
        source_package_refs=["xml:x", "pdf:p"],
        source_signature_ref="sig:src",
        source_signature_components=[("engine_lineage", c.token) for c in SOURCE_SHARED_PARSER_LINEAGE.components],
        reference_signature_ref="sig:ref",
        reference_signature_components=[("engine_lineage", c.token) for c in INDEPENDENT_AKN_LINEAGE.components],
        equivalence_implementation_digest="dig",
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
        assert sum(acc.lawvm_census.values()) == len(acc.units)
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

    def test_same_action_duplicate_is_typed_not_silently_merged(self) -> None:
        source = [
            _occ("source", "s0", "5", "replace", _BODY5),
            _occ("source", "s1", "5", "replace", _BODY5),  # duplicate occurrence
        ]
        reference = [_occ("reference", "r0", "5", "replace", _BODY5)]
        acc = assess_universe(
            source, reference, resolve_matched=_rx_resolver, source_lowering_id="s", reference_lowering_id="r"
        )
        # The representative matched (RX); the duplicate is its OWN typed unit, never merged away.
        assert len(acc.units) == 2
        dup = next(u for u in acc.units if u.classification == "duplicate")
        assert dup.unit_id == "dup:source:s1"
        assert isinstance(dup.disposition, Unresolved)
        assert dup.disposition.reason is UnresolvedReason.OWNERSHIP_CONFLICT
        assert sum(acc.lawvm_census.values()) == len(acc.units)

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

    def test_resolver_exception_becomes_census_incomplete_without_dropping_the_unit(self) -> None:
        def boom(_s: Occurrence, _r: Occurrence) -> MatchedOutcome:
            raise RuntimeError("resolver blew up mid-enumeration")

        source = [_occ("source", "s0", "5", "replace", _BODY5), _occ("source", "s1", "9", "insert", "b")]
        reference = [_occ("reference", "r0", "5", "replace", _BODY5), _occ("reference", "r1", "9", "insert", "b")]
        acc = assess_universe(
            source, reference, resolve_matched=boom, source_lowering_id="s", reference_lowering_id="r"
        )
        # Both matched cells raised, yet the universe stays TOTAL: 2 typed CENSUS_INCOMPLETE units.
        assert len(acc.units) == 2
        assert sum(acc.lawvm_census.values()) == 2
        assert all(
            isinstance(u.disposition, Unresolved)
            and u.disposition.reason is UnresolvedReason.CENSUS_INCOMPLETE
            for u in acc.units
        )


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
        assert bundle["view_requirements"] == []
        assert bundle["alignment_evidence"] == []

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
    def test_lawvm_only_reasons_map_to_nearest_assessment_tokens(self) -> None:
        
        assert reason_projection(UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE) == "no_verifying_evidence"
        assert reason_projection(UnresolvedReason.EQUIVALENCE_MASKING_RISK) == "content_difference"
        assert reason_projection(UnresolvedReason.INDEPENDENT_APPLY_DISAGREEMENT) == "witness_disagreement"
        assert reason_projection(UnresolvedReason.WITHIN_SOURCE_CONTRADICTION) == "source_ambiguous"
        
        assert reason_projection(UnresolvedReason.CONTENT_DIFFERENCE) == "content_difference"
        assert reason_projection(UnresolvedReason.CENSUS_INCOMPLETE) == "census_incomplete"

    def test_every_lawvm_reason_has_a_mapping(self) -> None:
        for reason in UnresolvedReason:
            assert isinstance(reason_projection(reason), str)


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

    def test_broken_xml_degrades_reference_side_but_stays_total(self) -> None:
        # An unparsable XML reference => empty reference enumeration; any source ops surface as
        # source_only. The universe stays total and structurally conformant (never a crash).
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
        structural_check(report.bundle)
