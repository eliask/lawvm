"""The HE-PAYLOAD claim family's Disposition derivation (the first adopting family).

Two contracts:
  1. :func:`lawvm.tools.fi_he_ir_compare.payload_disposition` maps each existing payload STATUS
     to the correct typed :class:`Disposition` (closed + total). Sol ruling §4.1: a shared-parser
     ``exact`` is NOT ``ReferenceExact`` — it is ``Unresolved(independent_path_unavailable)`` unless
     the unit carries an independent-lowering verdict.
  2. :func:`lawvm.tools.fi_he_ir_corpus.payload_disposition_census` re-projects the payload status
     counts by disposition KIND (total-conserving; shared-parser exact → independent_path_unavailable,
     never reference_exact), and is ADDITIVE — the default corpus wire output (JSON + text) is
     byte-identical; the census appears only under the opt-in flag.

Hermetic — no farchive, no geom, no vision.
"""
from __future__ import annotations

from typing import cast

from lawvm.core.source_document.disposition import (
    ReferenceExact,
    Unresolved,
    UnresolvedReason,
)
from lawvm.tools.fi_he_ir_compare import (
    FI_HE_PAYLOAD_EQUIVALENCE_ID,
    FI_HE_PAYLOAD_STRATUM,
    FOLD_SET_FINGERPRINT,
    PARSER_ID,
    HECompareResult,
    OpDivergence,
    _PDF_PAYLOAD_CORROBORATED,
    _PDF_PAYLOAD_MISMATCH,
    _PDF_PAYLOAD_WITNESS_DISAGREEMENT,
    payload_disposition,
)
from lawvm.tools.fi_he_ir_corpus import (
    _row_from_result,
    aggregate_rows,
    payload_disposition_census,
    payload_status_counts,
    report_to_json,
    render_report,
)


# --------------------------------------------------------------------------- #
# 1. The per-status mapping.                                                    #
# --------------------------------------------------------------------------- #


class TestPayloadDispositionMapping:
    def test_shared_parser_exact_is_not_reference_exact(self) -> None:
        # CARDINAL-SIN FIX (Sol ruling §4.1): a shared-parser "exact" — both witnesses agreeing
        # THROUGH ONE clause parser — cannot convict that parser, so it is NOT ReferenceExact. The
        # honest default terminal state is Unresolved(INDEPENDENT_PATH_UNAVAILABLE). (Was: minted a
        # ReferenceExact from shared-parser agreement alone — a live false-certification.)
        d = payload_disposition("exact", reference_id="fi/2020/1/§3")
        assert not isinstance(d, ReferenceExact)
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE
        assert d.required_action == "independent_lower"

    def test_exact_with_independent_reference_exact_promotes(self) -> None:
        # The ONLY way a payload "exact" earns ReferenceExact: this specific unit ALSO carries a
        # successful independent-lowering + non-masking + dual-apply verdict (a ReferenceExact from
        # ``independent_promotion``), passed in as ``independent_disposition``.
        ind = ReferenceExact(
            reference_id="123/2020/5", equivalence_id="independent_operation_equality:xyz"
        )
        d = payload_disposition("exact", independent_disposition=ind)
        assert d is ind

    def test_exact_with_masking_risk_independent_verdict_does_not_certify(self) -> None:
        # If the independent verdict is itself an Unresolved (masking risk / apply disagreement /
        # path unavailable), the payload disposition is that honest Unresolved — never upgraded.
        masked = Unresolved(reason=UnresolvedReason.EQUIVALENCE_MASKING_RISK)
        d = payload_disposition("exact", independent_disposition=masked)
        assert d is masked

    def test_equivalence_id_carries_both_qualifiers(self) -> None:
        # The declared vocabulary: reference-equivalent-UNDER-the-shared-parser (a caveat, not
        # operation-correctness) AND modulo the inert prose fold set.
        assert FI_HE_PAYLOAD_EQUIVALENCE_ID == (
            f"reference_equivalent_under_parser:{PARSER_ID}"
            f"+prose_inert:{FOLD_SET_FINGERPRINT}"
        )
        assert "he_branch_parser" in PARSER_ID

    def test_fold_fingerprint_is_stable_and_short(self) -> None:
        assert isinstance(FOLD_SET_FINGERPRINT, str)
        assert len(FOLD_SET_FINGERPRINT) == 16
        # Re-keys off the DECLARED fold set (a hash of EncodingFold member values).
        import hashlib

        from lawvm.finland.op_equivalence import EncodingFold

        joined = "|".join(sorted(f.value for f in EncodingFold))
        assert FOLD_SET_FINGERPRINT == hashlib.sha256(joined.encode()).hexdigest()[:16]

    def test_corroborated_status_is_unresolved_pending_calibration(self) -> None:
        # A settled pixel-pair candidate, but with NO calibrated risk bound yet the mission
        # forbids an uncalibrated ``Corroborated`` (cold-start rule): it is Unresolved, carrying
        # the pattern+stratum a Tier-2 bound must be measured over.
        d = payload_disposition(_PDF_PAYLOAD_CORROBORATED)
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.CALIBRATION_INSUFFICIENT
        assert d.required_action == f"calibrate:independent_pixel_pair@{FI_HE_PAYLOAD_STRATUM}"

    def test_mismatch_is_unresolved_content_difference(self) -> None:
        d = payload_disposition(_PDF_PAYLOAD_MISMATCH)
        assert d == Unresolved(reason=UnresolvedReason.CONTENT_DIFFERENCE)

    def test_witness_disagreement(self) -> None:
        d = payload_disposition(_PDF_PAYLOAD_WITNESS_DISAGREEMENT)
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.WITNESS_DISAGREEMENT

    def test_source_semantic_split(self) -> None:
        d = payload_disposition("source_semantic_split")
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.SOURCE_SEMANTIC_SPLIT
        assert d.required_action == "vision_reread"

    def test_unknown_status_raises(self) -> None:
        import pytest

        with pytest.raises(ValueError):
            payload_disposition("not_a_payload_status")


# --------------------------------------------------------------------------- #
# 2. The census reproduces the status counts EXACTLY.                          #
# --------------------------------------------------------------------------- #


def _div(kind: str, ref: str) -> OpDivergence:
    return OpDivergence(kind, ref, None, None, "detail")


def _compared(he_id: str, *, payload_compared: int, divs=()) -> HECompareResult:
    return HECompareResult(
        he_id=he_id,
        branch_id="fi/he/2020/1",
        compare_status="compared",
        divergences=tuple(divs),
        xml_op_count=5,
        pdf_op_count=5,
        payload_compared=payload_compared,
    )


def _typed(he_id: str, status: str) -> HECompareResult:
    return HECompareResult(he_id, "fi/he/2020/1", status, (), 0, 0, "detail")


def _corpus_rows():
    # HE A: 3 ops compared, 1 payload_mismatch → 2 exact + 1 content_difference.
    a = _compared(
        "HE 1/2020 vp",
        payload_compared=3,
        divs=(_div(_PDF_PAYLOAD_MISMATCH, "a/1"),),
    )
    # HE B: 2 ops compared, 1 corroborated + 1 witness_disagreement → 0 exact.
    b = _compared(
        "HE 2/2020 vp",
        payload_compared=2,
        divs=(
            _div(_PDF_PAYLOAD_CORROBORATED, "b/1"),
            _div(_PDF_PAYLOAD_WITNESS_DISAGREEMENT, "b/2"),
        ),
    )
    # HE C: a scan+hidden-OCR sandwich (payload unreadable) — one HE-level Unresolved.
    c = _typed("HE 3/2020 vp", "source_semantic_split")
    # HE D: a benign non-compared stratum contributes NO payload claim.
    d = _typed("HE 4/2020 vp", "new_statute_only")
    return [_row_from_result(r) for r in (a, b, c, d)]


class TestCensusReproducesStatusCounts:
    def test_status_counts(self) -> None:
        counts = payload_status_counts(_corpus_rows())
        assert counts["exact"] == 2
        assert counts["payload_mismatch"] == 1
        assert counts["payload_corroborated"] == 1
        assert counts["payload_witness_disagreement"] == 1
        assert counts["source_semantic_split"] == 1

    def test_census_reproduces_each_status_count(self) -> None:
        rows = _corpus_rows()
        census = payload_disposition_census(rows)
        status = payload_status_counts(rows)
        # Sol ruling §4.1: shared-parser exact is NOT reference_exact — it maps to
        # independent_path_unavailable. The census mints NO reference_exact from shared agreement.
        assert census.get("reference_exact", 0) == 0
        assert (
            census["unresolved:independent_path_unavailable"] == status["exact"] == 2
        )
        # payload_corroborated is a settled candidate with no calibrated bound → cold-start
        # Unresolved(calibration_insufficient), NEVER an uncalibrated ``corroborated`` headline.
        assert (
            census["unresolved:calibration_insufficient"]
            == status["payload_corroborated"]
            == 1
        )
        assert census.get("corroborated", 0) == 0
        assert census["unresolved:content_difference"] == status["payload_mismatch"] == 1
        assert (
            census["unresolved:witness_disagreement"]
            == status["payload_witness_disagreement"]
            == 1
        )
        assert (
            census["unresolved:source_semantic_split"]
            == status["source_semantic_split"]
            == 1
        )

    def test_census_conserves_total(self) -> None:
        rows = _corpus_rows()
        assert sum(payload_disposition_census(rows).values()) == sum(
            payload_status_counts(rows).values()
        )

    def test_aggregate_report_carries_census(self) -> None:
        report = aggregate_rows(_corpus_rows())
        assert report.payload_disposition_census.get("reference_exact", 0) == 0
        assert (
            report.payload_disposition_census["unresolved:independent_path_unavailable"] == 2
        )
        assert report.payload_disposition_census["unresolved:source_semantic_split"] == 1


# --------------------------------------------------------------------------- #
# 3. Additive: the census is emitted ONLY under the opt-in flag.               #
# --------------------------------------------------------------------------- #


class TestAdditiveEmission:
    def test_json_default_omits_census(self) -> None:
        report = aggregate_rows(_corpus_rows())
        assert "payload_disposition_census" not in report_to_json(report)

    def test_json_flag_emits_census(self) -> None:
        report = aggregate_rows(_corpus_rows())
        out = report_to_json(report, include_disposition_census=True)
        census = cast("dict[str, int]", out["payload_disposition_census"])
        assert census["unresolved:independent_path_unavailable"] == 2
        assert census.get("reference_exact", 0) == 0

    def test_json_default_is_a_subset_of_flagged(self) -> None:
        report = aggregate_rows(_corpus_rows())
        default = report_to_json(report)
        flagged = report_to_json(report, include_disposition_census=True)
        # The ONLY difference is the additive census key — every pre-existing field is unchanged.
        assert set(flagged) - set(default) == {"payload_disposition_census"}
        for k in default:
            assert flagged[k] == default[k]

    def test_text_render_default_omits_census(self) -> None:
        report = aggregate_rows(_corpus_rows())
        assert "DISPOSITION CENSUS" not in render_report(report)
        assert "DISPOSITION CENSUS" in render_report(
            report, include_disposition_census=True
        )


# --------------------------------------------------------------------------- #
# 4. Two-independent-paths promotion (T3.2): additive + guard-liveness.        #
# --------------------------------------------------------------------------- #

_SEC = "§"


def _modern_he_xml(clause: str, bodies: dict[str, str]) -> bytes:
    sections = "".join(
        f'<section eId="bill_1__sec_{k}"><p>{v}</p></section>' for k, v in bodies.items()
    )
    return (
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        "<act><mainBody>"
        '<hcontainer name="bills"><hcontainer name="bill" eId="bill_1">'
        f'<hcontainer name="enactingClause"><p>{clause}</p></hcontainer>'
        f'<hcontainer name="statuteProvisionsWrapper">{sections}</hcontainer>'
        "</hcontainer></hcontainer></mainBody></act></akomaNtoso>"
    ).encode("utf-8")


def _pdf_page(clause: str, body5: str) -> str:
    return (
        "Hallituksen esitys eduskunnalle laiksi testilain muuttamisesta "
        "YLEISPERUSTELUT jossa säädetään monista asioista. "
        "Lakiehdotukset 1. Laki testilain muuttamisesta " + clause
        + f" 5 {_SEC} {body5} "
        + "——— Tämä laki tulee voimaan päivänä kuuta 20 ."
    )


_BODY5 = "Viidennen pykälän uusi teksti riittävän pitkänä vertailua varten tässä kohdassa."
_PURE_REPLACE = f"Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} seuraavasti:"
# A coordinated clause whose §5 is claimed by BOTH the replace AND the insert span: the shared
# parser lowers it (and can call it exact), but the independent lowerer REFUSES it as a typed
# ``ambiguous_span_segmentation`` residual — a DURABLE guard-liveness fixture (ambiguity is a
# permanent residual, not something a grammar expansion "fixes"). NOTE: a plain mixed-verb bill is
# no longer such a fixture — task #40 taught the independent lowerer to SEGMENT it into verb-governed
# spans and lower each, so a mixed-verb §5 whose body is present now DOES promote independently.
_AMBIGUOUS_SPAN = (
    f"Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} "
    f"ja lisätään 5 {_SEC}:ään uusi 4 momentti seuraavasti:"
)


class TestIndependentPromotionViaCompareHe:
    def test_default_compare_he_computes_no_independent_census(self) -> None:
        """The DEFAULT compare_he (independent=False) leaves the T3.2 fields 0 → byte-identical."""
        from lawvm.tools.fi_he_ir_compare import compare_he

        xml = _modern_he_xml(_PURE_REPLACE, {"5": f"5 {_SEC} {_BODY5}"})
        r = compare_he(xml, _pdf_page(_PURE_REPLACE, _BODY5), he_year=2020, he_number=99)
        assert r.exact_equivalent is True
        assert r.independent_exact == 0
        assert r.independent_path_unavailable == 0
        assert r.independent_apply_disagreement == 0

    def test_clean_whole_section_replace_promotes_independently(self) -> None:
        from lawvm.tools.fi_he_ir_compare import compare_he

        xml = _modern_he_xml(_PURE_REPLACE, {"5": f"5 {_SEC} {_BODY5}"})
        r = compare_he(
            xml, _pdf_page(_PURE_REPLACE, _BODY5), he_year=2020, he_number=99, independent=True
        )
        assert r.exact_equivalent is True  # shared-parser exact...
        assert r.independent_exact == 1  # ...AND independently corroborated

    def test_guard_liveness_shared_exact_alone_does_not_promote(self) -> None:
        """The KEY guard: a shared-parser EXACT unit whose reference the independent path cannot
        lower (here §5 is genuinely AMBIGUOUS — claimed by both the replace and the insert span)
        does NOT promote — shared agreement ALONE is not enough."""
        from lawvm.tools.fi_he_ir_compare import compare_he

        xml = _modern_he_xml(_AMBIGUOUS_SPAN, {"5": f"5 {_SEC} {_BODY5}"})
        r = compare_he(
            xml, _pdf_page(_AMBIGUOUS_SPAN, _BODY5), he_year=2020, he_number=99, independent=True
        )
        # The shared op-5 payload is exact (a shared reference_exact-under-parser)...
        assert r.counts.get("payload_mismatch", 0) == 0
        # ...yet NOTHING promotes to independent ReferenceExact (the independent path is withheld
        # because §5's governing verb is ambiguous — a typed ambiguous_span_segmentation residual).
        assert r.independent_exact == 0
        assert r.independent_path_unavailable >= 1


class TestIndependentCensusUsesTheGenuinePdfSourceOp:
    """DEFECT-2 REGRESSION: the census must compare the PDF SOURCE op against the independently
    lowered XML op — NOT the XML op relabelled as source (which would be XML-vs-XML, fake
    independence). A homograph-``matched`` pair (PDF Roman ``II`` / XML arabic ``11``) must NOT
    promote, because the PDF's genuine target differs from the independent XML op's target."""

    @staticmethod
    def _xml() -> bytes:
        clause = (
            f"Eduskunnan päätöksen mukaisesti muutetaan testilain (180/1958) 11 {_SEC} "
            "seuraavasti:"
        )
        return _modern_he_xml(clause, {"11": f"11 {_SEC} {_BODY5}"})

    def test_homograph_pdf_target_does_not_falsely_promote(self) -> None:
        from lawvm.tools.fi_he_ir_compare import (
            HEFlatOp,
            _independent_dual_apply_census,
        )

        # The genuine PDF source op read the SECTION as Roman "II" (the op-diff still MATCHED it
        # to XML "11" via the homograph key — a LOOSER equivalence than dual-apply exactness).
        pdf_op = HEFlatOp(action="replace", target_ref="180/1958/II")
        pdf_bodies = {("180/1958", "II"): _BODY5, ("180/1958", "11"): _BODY5}
        exact, unavailable, disagreement = _independent_dual_apply_census(
            self._xml(), (pdf_op,), pdf_bodies
        )
        # BEFORE the fix the census substituted the XML target "11" and reported (1, 0, 0).
        assert exact == 0
        assert unavailable == 1

    def test_genuine_arabic_agreement_still_promotes(self) -> None:
        # Control: when the PDF genuinely read arabic "11" (same as the independent XML op), the
        # two independent paths agree and the op DOES promote.
        from lawvm.tools.fi_he_ir_compare import (
            HEFlatOp,
            _independent_dual_apply_census,
        )

        pdf_op = HEFlatOp(action="replace", target_ref="180/1958/11")
        exact, unavailable, disagreement = _independent_dual_apply_census(
            self._xml(), (pdf_op,), {("180/1958", "11"): _BODY5}
        )
        assert (exact, unavailable, disagreement) == (1, 0, 0)

    def test_matched_pdf_source_ops_recovers_the_pdf_side(self) -> None:
        # The pairing helper must return the PDF op (Roman "II"), NOT the XML op (arabic "11").
        from lawvm.tools.fi_he_ir_compare import (
            HEFlatOp,
            OpDivergence,
            _matched_pdf_source_ops,
        )

        pdf_flat = (HEFlatOp(action="replace", target_ref="180/1958/II"),)
        divergences = (
            OpDivergence(
                "matched", "180/1958/11", "replace 180/1958/11", "replace 180/1958/II", ""
            ),
        )
        recovered, contradictions = _matched_pdf_source_ops(divergences, pdf_flat)
        assert [op.target_ref for op in recovered] == ["180/1958/II"]
        assert contradictions == frozenset()  # no within-source contradiction here


class TestB1bWithinSourceContradiction:
    """Review B1b: a CONTRADICTORY within-PDF duplicate (the single PDF witness extracted
    materially-different ops — e.g. REPLACE and REPEAL — for the SAME target) must NOT first-wins
    one op into a false independent ReferenceExact. It is EXCLUDED from the promotable set, typed
    ``within_source_contradiction``, and never promotes. BYTE/SEMANTIC-identical duplicate
    extractions, by contrast, preserve multiplicity and still promote if the XML agrees."""

    @staticmethod
    def _xml() -> bytes:
        clause = (
            f"Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} "
            "seuraavasti:"
        )
        return _modern_he_xml(clause, {"5": f"5 {_SEC} {_BODY5}"})

    def test_pdf_source_groups_flags_materially_different_ops(self) -> None:
        from lawvm.tools.fi_he_ir_compare import (
            HEFlatOp,
            _canon_ordinal_homograph_key,
            _pdf_source_groups,
        )

        key = _canon_ordinal_homograph_key("123/2020/5")
        # REPLACE + REPEAL of the SAME target → a within-source contradiction (order-invariant).
        contradictory = (
            HEFlatOp(action="replace", target_ref="123/2020/5"),
            HEFlatOp(action="repeal", target_ref="123/2020/5"),
        )
        reps, contradictions = _pdf_source_groups(contradictory)
        assert contradictions == frozenset({key})
        assert key not in reps  # a contradictory group has NO representative
        # Order-invariance: the reverse order flags the same contradiction.
        reps_r, contradictions_r = _pdf_source_groups(tuple(reversed(contradictory)))
        assert contradictions_r == frozenset({key})

    def test_identical_duplicates_preserve_multiplicity_and_a_representative(self) -> None:
        from lawvm.tools.fi_he_ir_compare import (
            HEFlatOp,
            _canon_ordinal_homograph_key,
            _pdf_source_groups,
        )

        key = _canon_ordinal_homograph_key("123/2020/5")
        # Two byte-identical extractions (a rinnakkaisteksti reprint) + a glyph-homograph re-read
        # (luku_II ≡ luku_11): all the SAME action → NOT a contradiction, a representative stands.
        dups = (
            HEFlatOp(action="replace", target_ref="123/2020/5"),
            HEFlatOp(action="replace", target_ref="123/2020/5"),
        )
        reps, contradictions = _pdf_source_groups(dups)
        assert contradictions == frozenset()
        assert reps[key].action == "replace"

    def test_contradiction_key_is_excluded_and_never_promotes(self) -> None:
        from lawvm.tools.fi_he_ir_compare import (
            HEFlatOp,
            OpDivergence,
            _independent_dual_apply_census,
            _matched_pdf_source_ops,
        )

        pdf_flat = (
            HEFlatOp(action="replace", target_ref="123/2020/5"),
            HEFlatOp(action="repeal", target_ref="123/2020/5"),
        )
        # The op-diff matched XML REPLACE 5 to the (first-wins) PDF REPLACE 5.
        divergences = (
            OpDivergence("matched", "123/2020/5", "replace 123/2020/5", "replace 123/2020/5", ""),
        )
        matched_source_ops, contradictions = _matched_pdf_source_ops(divergences, pdf_flat)
        assert matched_source_ops == ()  # the contradictory key is EXCLUDED, not first-won
        assert len(contradictions) == 1
        # With the contradictory op excluded, the census promotes NOTHING for that group.
        exact, unavailable, disagreement = _independent_dual_apply_census(
            self._xml(), matched_source_ops, {("123/2020", "5"): _BODY5}
        )
        assert exact == 0

    def test_disposition_by_key_types_the_contradiction(self) -> None:
        from lawvm.core.source_document.disposition import UnresolvedReason
        from lawvm.tools.fi_he_ir_compare import (
            _canon_ordinal_homograph_key,
            _independent_op_disposition_by_key,
        )

        key = _canon_ordinal_homograph_key("123/2020/5")
        disp = _independent_op_disposition_by_key(
            self._xml(), (), {}, frozenset({key})
        )
        assert disp[key] == f"unresolved:{UnresolvedReason.WITHIN_SOURCE_CONTRADICTION.value}"

    def test_end_to_end_replace_plus_repeal_yields_no_independent_exact(self) -> None:
        # A PDF johtolause that both AMENDS and REPEALS the same section 5 is self-contradictory;
        # the independent census emits NO ReferenceExact for it and counts a contradiction.
        from lawvm.tools.fi_he_ir_compare import HEFlatOp, _matched_pdf_source_ops

        pdf_flat = (
            HEFlatOp(action="replace", target_ref="123/2020/5"),
            HEFlatOp(action="repeal", target_ref="123/2020/5"),
        )
        from lawvm.tools.fi_he_ir_compare import OpDivergence

        divergences = (
            OpDivergence("matched", "123/2020/5", "replace 123/2020/5", "replace 123/2020/5", ""),
        )
        ops, contradictions = _matched_pdf_source_ops(divergences, pdf_flat)
        # NO ReferenceExact route survives, and the contradiction is surfaced (typed + counted).
        assert ops == () and len(contradictions) == 1

