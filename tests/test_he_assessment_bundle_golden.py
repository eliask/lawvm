"""Golden assessment-bundle conformance fixture.

The producer emits a synthetic HE operation census. The local structural check
and field assertions verify the canonical bundle pinned in GOLDEN_PATH.

The synthetic universe (one bundle) covers the six required cases:

  * ``unit:5``  — a byte-IDENTICAL independent match           → **reference_exact** (the ACCEPTED cell);
  * ``unit:7``  — a matched PAYLOAD-DIFF                        → Unresolved(content_difference);
  * ``unit:9``  — a SOURCE-ONLY op                             → Unresolved(witness_disagreement);
  * ``unit:11`` — a REFERENCE-ONLY op                          → Unresolved(census_incomplete);
  * ``unit:13`` — a DUPLICATE/ambiguous source locus (poisoned)→ Unresolved(ownership_conflict) ×2;
  * ``enumeration:reference`` — a BLOCKING incomplete reference lane → Unresolved(census_incomplete).

THE EXACT REGISTERED LINEAGE CLASS STRINGS:

  * SOURCE (candidate) ENGINE_LINEAGE: ``engine:pdfium_text_layer`` + ``engine:clause_parser_lowerer``
  * REFERENCE            ENGINE_LINEAGE: ``engine:lxml_libxml2_xml_parse`` + ``engine:akn_lowerer``

Both sets are non-empty and DISJOINT, so the sole matched byte-identical cell mints a real
lineage-independent ``ReferenceExact``; both claim values are carried and byte-equal, the spec is
STRICT (empty materiality scope), and the cited comparator carries an EMPTY fired-difference
receipt — the only reliance-grade case. The exact-only ``view_requirements`` names exactly the
one ``reference_exact`` cell.
"""
import hashlib
import json
from pathlib import Path

from lawvm.core.assessment_bundle import (
    ENGINE_LINEAGE_KIND,
    REFERENCE_ENGINE_LINEAGE_CLASSES,
    SOURCE_ENGINE_LINEAGE_CLASSES,
    STRICT_EQUIVALENCE_SPEC_REF,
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
from lawvm.finland.assessment_reason_projection import ASSESSMENT_V1_REASON_PROJECTION

#: Committed golden for the public producer.
GOLDEN_PATH = Path(__file__).parent / "fixtures" / "he_assessment_bundle_golden.json"

#: Synthetic (non-HE) producer identity — a golden, never a real submission.
_PRODUCER_ID = "lawvm.core.assessment_bundle.golden/v1"
_CONSUMER_PROFILE_ID = "lawvm.consumer.he_op_reference_exact/v1"
_POLICY_ID = "lawvm.policy.he_reference_exact_view/v1"

# Two DISTINCT synthetic bodies (ASCII only — no real HE prose). The RX cell rests on byte
# identity of ``_BODY_MATCH``; the payload-diff cell contrasts it with ``_BODY_OTHER``.
_BODY_MATCH = "SYNTHETIC SECTION FIVE BODY exact match across both independent lanes."
_BODY_OTHER = "SYNTHETIC SECTION SEVEN BODY differing between the two lanes here."

def _content_ref(prefix: str, marker: str) -> str:
    """A synthetic CONTENT-ADDRESSED source-package ref (a sha256 over a deterministic marker)."""
    return f"{prefix}:sha256:{hashlib.sha256(marker.encode('utf-8')).hexdigest()}"


def _local_id(side: str, action: str, target: str, payload: str | None) -> str:
    digest = hashlib.sha256(
        "\x00".join((side, action, target, "\x01" if payload is None else payload)).encode("utf-8")
    ).hexdigest()[:16]
    return f"{side}:{digest}"


def _occ(side: str, action: str, key: str, payload: str | None) -> Occurrence:
    return Occurrence(
        side=side,
        local_id=_local_id(side, action, key, payload),
        match_key=key,
        action=action,
        payload=payload,
        raw_ref=key,
    )


def _synthetic_resolver(source_occ: Occurrence, reference_occ: Occurrence) -> MatchedOutcome:
    """Mint a byte-identical ``ReferenceExact`` iff the two independent bodies are EQUAL.

    Reuses the disposition vocabulary (no new equivalence machinery): a byte-identical pair is a
    ``ReferenceExact`` with an EMPTY fired receipt (the sole reliance-grade case); a differing pair
    is a typed ``Unresolved(CONTENT_DIFFERENCE)`` — never a fold-masked promotion.
    """
    if (
        source_occ.payload is not None
        and reference_occ.payload is not None
        and source_occ.payload == reference_occ.payload
    ):
        return MatchedOutcome(
            disposition=ReferenceExact(
                reference_id=source_occ.match_key, equivalence_id="golden:strict_byte_identity"
            ),
            fired_difference_classes=(),
            candidate_payload=source_occ.payload,
            reference_payload=reference_occ.payload,
        )
    return MatchedOutcome(
        disposition=Unresolved(
            reason=UnresolvedReason.CONTENT_DIFFERENCE, required_action="adjudicate_payload"
        ),
    )


def build_golden_bundle() -> dict:
    """Build the golden bundle from the synthetic universe (the single source of the fixture)."""
    source = (
        _occ("source", "replace", "5", _BODY_MATCH),  # -> reference_exact
        _occ("source", "replace", "7", _BODY_MATCH),  # matched, payload differs -> content_difference
        _occ("source", "insert", "9", "SYNTHETIC SOURCE-ONLY BODY."),  # -> source_only
        # An ambiguous duplicate locus (two same-action source occurrences at key 13): the whole
        # locus is poisoned, so NEITHER can silently become a reference_exact representative.
        _occ("source", "replace", "13", "SYNTHETIC DUPLICATE BODY A."),
        _occ("source", "replace", "13", "SYNTHETIC DUPLICATE BODY B."),
    )
    reference = (
        _occ("reference", "replace", "5", _BODY_MATCH),  # byte-identical -> reference_exact
        _occ("reference", "replace", "7", _BODY_OTHER),  # differs -> content_difference
        _occ("reference", "repeal", "11", None),  # -> reference_only
    )
    account = assess_universe(
        source,
        reference,
        resolve_matched=_synthetic_resolver,
        source_lowering_id="golden:source_shared_clause_parser",
        reference_lowering_id="golden:reference_akn_independent",
        # The reference lane is a BLOCKING incomplete enumeration (a partial/failed lowering):
        # this contributes a typed ``enumeration:reference`` sentinel + a blocking coverage verdict,
        # exercising hole #5 without tainting the per-cell RX certification (the validator decides
        # each cell independently of the coverage receipt).
        reference_enumeration_complete=False,
    )
    bundle = build_assessment_bundle(
        account,
        # The emitting boundary declares the reason vocabulary its consumer accepts; this golden
        # pins the same projection the FI producer uses.
        reason_projection=ASSESSMENT_V1_REASON_PROJECTION,
        producer_id=_PRODUCER_ID,
        consumer_profile_id=_CONSUMER_PROFILE_ID,
        policy_id=_POLICY_ID,
        source_package_refs=(
            _content_ref("xml", "golden-synthetic-reference-xml"),
            _content_ref("pdf_reading", "golden-synthetic-source-reading"),
        ),
        source_signature_ref="sig:source_pdf_shared_parser",
        source_signature_components=[
            (ENGINE_LINEAGE_KIND, cls) for cls in SOURCE_ENGINE_LINEAGE_CLASSES
        ],
        reference_signature_ref="sig:reference_akn_independent",
        reference_signature_components=[
            (ENGINE_LINEAGE_KIND, cls) for cls in REFERENCE_ENGINE_LINEAGE_CLASSES
        ],
        equivalence_implementation_digest="golden:strict_byte_identity:empty_fold_set",
        candidate_grounding_component_hex=hashlib.sha256(
            b"golden-synthetic-source-reading"
        ).hexdigest(),
        reference_grounding_component_hex=hashlib.sha256(
            b"golden-synthetic-reference-xml"
        ).hexdigest(),
    )
    structural_check(bundle)
    return dict(bundle)


# --------------------------------------------------------------------------- #
# The committed-fixture pin + the hardened-contract shape assertions.         #
# --------------------------------------------------------------------------- #


def _ledger_by_unit(bundle: dict) -> dict[str, dict]:
    return {row["unit"]: row for row in bundle["disposition_ledger"]}


class TestGoldenFixture:
    def test_emitted_bundle_matches_committed_golden(self) -> None:
        # The committed fixture is EXACTLY the canonical JSON this module emits — regenerate and
        # compare, so any drift in the emitter (or an accidental fixture edit) fails CI.
        emitted = canonical_json(build_golden_bundle())
        committed = GOLDEN_PATH.read_text(encoding="utf-8")
        assert emitted == committed, (
            "golden fixture drift: regenerate the committed fixture with "
            "`uv run python -c \"from tests.test_he_assessment_bundle_golden import "
            "build_golden_bundle, GOLDEN_PATH; from lawvm.core.assessment_bundle import "
            "canonical_json; GOLDEN_PATH.write_text(canonical_json(build_golden_bundle()), "
            "encoding='utf-8')\"` and review the diff before committing"
        )
        # the committed file is itself canonical (sorted keys, compact).
        assert committed == canonical_json(json.loads(committed))

    def test_golden_passes_local_structural_check(self) -> None:
        structural_check(build_golden_bundle())


class TestPositiveCellIsRelianceGrade:
    def test_reference_exact_cell_shape(self) -> None:
        bundle = build_golden_bundle()
        rx = _ledger_by_unit(bundle)["unit:5"]["disposition"]
        assert rx["variant"] == "reference_exact"
        assert rx["equivalence_spec_ref"] == STRICT_EQUIVALENCE_SPEC_REF
        # STRICT spec => EMPTY materiality scope (only raw byte identity certifies).
        spec = next(
            s for s in bundle["equivalence_specs"] if s["spec_ref"] == STRICT_EQUIVALENCE_SPEC_REF
        )
        assert spec["materiality_scope"] == {"inert_classes": [], "material_classes": []}
        # the cited comparator carries an EMPTY fired-difference receipt + SUPPORTS polarity.
        (ev_ref,) = rx["comparison_evidence_refs"]
        ev = next(e for e in bundle["comparison_evidence"] if e["evidence_ref"] == ev_ref)
        assert ev["fired_difference_classes"] == []
        assert ev["polarity"] == "supports"

    def test_both_independent_claim_values_present_and_equal(self) -> None:
        bundle = build_golden_bundle()
        rx = _ledger_by_unit(bundle)["unit:5"]["disposition"]
        ev_ref = rx["comparison_evidence_refs"][0]
        ev = next(e for e in bundle["comparison_evidence"] if e["evidence_ref"] == ev_ref)
        cand = next(
            c for c in bundle["candidate_claims"] if c["claim_ref"] == ev["candidate_claim_ref"]
        )
        ref = next(
            c for c in bundle["reference_claims"] if c["claim_ref"] == rx["reference_claim_ref"]
        )
        # BOTH values present AND byte-equal (the validator PERFORMS this equality itself).
        assert cand["value"] == ref["value"]
        assert cand["value"]["codepoints"] == [ord(c) for c in _BODY_MATCH]

    def test_lineage_is_the_exact_registered_disjoint_classes(self) -> None:
        bundle = build_golden_bundle()
        rx = _ledger_by_unit(bundle)["unit:5"]["disposition"]
        sigs = {
            s["signature_ref"]: [c["value"] for c in s["components"] if c["kind"] == ENGINE_LINEAGE_KIND]
            for s in bundle["dependency_signatures"]
        }
        cand = sigs[rx["candidate_dependency_signature_ref"]]
        ref = sigs[rx["reference_dependency_signature_ref"]]
        # the registered class strings for each lane.
        assert cand == ["engine:pdfium_text_layer", "engine:clause_parser_lowerer"]
        assert ref == ["engine:lxml_libxml2_xml_parse", "engine:akn_lowerer"]
        # non-empty + disjoint (a real reference-independence, never a shared/empty lineage).
        assert set(cand) and set(ref) and not (set(cand) & set(ref))

    def test_view_is_exact_only_over_the_single_rx_cell(self) -> None:
        bundle = build_golden_bundle()
        assert bundle["view_requirements"] == [
            {"unit": "unit:5", "dimension": "unicode_codepoints", "accepted_bases": ["reference_exact"]}
        ]


class TestNegativeCellsAreRefused:
    def test_each_negative_is_typed_unresolved_never_reference_exact(self) -> None:
        ledger = _ledger_by_unit(build_golden_bundle())
        # matched payload-diff, source-only, reference-only, and the enumeration sentinel.
        assert ledger["unit:7"]["disposition"] == {
            "variant": "unresolved", "reason": "content_difference"
        }
        assert ledger["unit:9"]["disposition"] == {
            "variant": "unresolved", "reason": "witness_disagreement"
        }
        assert ledger["unit:11"]["disposition"] == {
            "variant": "unresolved", "reason": "census_incomplete"
        }
        assert ledger["enumeration:reference"]["disposition"] == {
            "variant": "unresolved", "reason": "census_incomplete"
        }
        # no negative cell is a reference_exact.
        assert not any(
            row["disposition"]["variant"] == "reference_exact"
            for unit, row in ledger.items()
            if unit != "unit:5"
        )

    def test_ambiguous_duplicate_locus_is_poisoned(self) -> None:
        ledger = _ledger_by_unit(build_golden_bundle())
        dup_units = [u for u in ledger if u.startswith("dup:source:")]
        assert len(dup_units) == 2
        for u in dup_units:
            assert ledger[u]["disposition"] == {
                "variant": "unresolved", "reason": "source_ambiguous"
            }
        # the ambiguous key 13 mints NO reference_exact / matched cell.
        assert "unit:13" not in ledger

    def test_coverage_receipt_is_blocking_incomplete(self) -> None:
        (receipt,) = build_golden_bundle()["coverage_receipts"]
        assert receipt["reference_enumeration_complete"] is False
        assert receipt["enumeration_complete"] is False
        assert receipt["blocking_incomplete_enumeration"] is True


class TestBundleAccounting:
    def test_source_package_refs_are_content_addressed(self) -> None:
        refs = build_golden_bundle()["source_package_refs"]
        assert all(":sha256:" in r for r in refs)
        assert all(len(r.rsplit(":", 1)[1]) == 64 for r in refs)

    def test_census_re_derives_from_ledger(self) -> None:
        bundle = build_golden_bundle()
        census = bundle["disposition_census"]
        # 1 reference_exact (unit:5) + 6 unresolved (7, 9, 11, sentinel, 2 dups).
        assert census["by_class"] == {"reference_exact": 1, "unresolved": 6}
        assert census["by_reason"] == {
            "content_difference": 1,
            "witness_disagreement": 1,
            "census_incomplete": 2,
            "source_ambiguous": 2,
        }
