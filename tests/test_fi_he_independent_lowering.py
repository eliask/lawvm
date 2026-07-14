"""Contract tests for the INDEPENDENT XML/AKN reference lowering + promotion (roadmap T3.2).

:mod:`lawvm.finland.he_independent_lowering` lowers the trusted XML reference through a SECOND,
independent path (never ``he_branch_parser``) and — with the pure sentinel dual-applier —
promotes a matched op to a two-independent-paths ``ReferenceExact`` ONLY when both lower and a
dual application agrees. Hermetic: scripted modern-HE AKN, no farchive.
"""
from __future__ import annotations

from lawvm.core.ir import LegalAddress
from lawvm.core.source_document.disposition import (
    ReferenceExact,
    Unresolved,
    UnresolvedReason,
)
from lawvm.finland.he_independent_lowering import (
    LOWERING_ID,
    ExecutableHEOp,
    legal_address_for,
    lower_xml_reference_independently,
    independent_promotion,
)

_SEC = "§"
_SRC_PARSER = "lawvm.finland.he_branch_parser._parse_one_clause@b1"  # a distinct (shared) id


def _modern_xml(clause: str, bodies: dict[str, str] | None = None) -> bytes:
    """Build a modern HE main.xml (bills/bill/enactingClause[+statuteProvisionsWrapper])."""
    sections = ""
    for label, text in (bodies or {}).items():
        sections += f'<section eId="bill_1__sec_{label}"><p>{text}</p></section>'
    wrapper = (
        f'<hcontainer name="statuteProvisionsWrapper">{sections}</hcontainer>'
        if sections
        else ""
    )
    return (
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        "<act><mainBody>"
        '<hcontainer name="bills"><hcontainer name="bill" eId="bill_1">'
        f'<hcontainer name="enactingClause"><p>{clause}</p></hcontainer>{wrapper}'
        "</hcontainer></hcontainer></mainBody></act></akomaNtoso>"
    ).encode("utf-8")


_REPLACE_CLAUSE = f"Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} seuraavasti:"
_BODY5 = "Viidennen pykälän uusi teksti riittävän pitkänä vertailua varten."


# --------------------------------------------------------------------------- #
# Lowering: the clean replace / insert / repeal slice.                        #
# --------------------------------------------------------------------------- #


class TestLowering:
    def test_replace_lowers_one_op_per_wrapper_section(self) -> None:
        xml = _modern_xml(_REPLACE_CLAUSE, bodies={"5": f"5 {_SEC} {_BODY5}"})
        lr = lower_xml_reference_independently(xml)
        assert lr.lowering_id == LOWERING_ID
        assert len(lr.ops) == 1
        op = lr.ops[0]
        assert op.action == "replace"
        assert op.target == legal_address_for("123/2020", "5")
        assert _BODY5 in (op.payload or "")

    def test_insert_lowers_from_wrapper(self) -> None:
        clause = f"Eduskunnan päätöksen mukaisesti lisätään testilakiin (123/2020) uusi 7 {_SEC} seuraavasti:"
        xml = _modern_xml(clause, bodies={"7": f"7 {_SEC} Seitsemännen pykälän sisältö tähän."})
        lr = lower_xml_reference_independently(xml)
        assert len(lr.ops) == 1
        assert lr.ops[0].action == "insert"
        assert lr.ops[0].target == legal_address_for("123/2020", "7")

    def test_repeal_lowers_from_clause_provision_list(self) -> None:
        clause = f"Eduskunnan päätöksen mukaisesti kumotaan testilain (123/2020) 5 {_SEC} ja 7 {_SEC}."
        xml = _modern_xml(clause)  # a repeal carries no wrapper body
        lr = lower_xml_reference_independently(xml)
        actions = {op.action for op in lr.ops}
        targets = {op.target for op in lr.ops}
        assert actions == {"repeal"}
        assert legal_address_for("123/2020", "5") in targets
        assert legal_address_for("123/2020", "7") in targets
        assert all(op.payload is None for op in lr.ops)

    def test_mixed_verb_clause_is_a_typed_residual_not_a_fallback(self) -> None:
        clause = (
            f"Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} "
            f"sekä lisätään uusi 7 {_SEC} seuraavasti:"
        )
        xml = _modern_xml(clause, bodies={"5": f"5 {_SEC} {_BODY5}"})
        lr = lower_xml_reference_independently(xml)
        assert lr.ops == ()
        assert any(r.code == "mixed_or_no_verb" for r in lr.residuals)

    def test_legacy_structure_is_a_typed_residual(self) -> None:
        legacy = (
            '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            '<act><mainBody><hcontainer name="enactment-text">'
            "<section><p>Ehdotetaan, että testilain (123/2020) 5 § muutetaan.</p></section>"
            "</hcontainer></mainBody></act></akomaNtoso>"
        ).encode("utf-8")
        lr = lower_xml_reference_independently(legacy)
        assert lr.ops == ()
        assert any(r.code == "no_modern_enacting_clause" for r in lr.residuals)

    def test_duplicate_target_drops_both(self) -> None:
        # Two wrapper sections whose bodies BOTH header as "5 §" (distinct eIds) → same target.
        xml = _modern_xml(
            _REPLACE_CLAUSE,
            bodies={
                "5": f"5 {_SEC} first body long enough for compare",
                "5b": f"5 {_SEC} second colliding body long enough",
            },
        )
        lr = lower_xml_reference_independently(xml)
        assert lr.op_for(legal_address_for("123/2020", "5")) is None
        assert any(r.code == "duplicate_target" for r in lr.residuals)

    def test_xml_parse_error_is_typed(self) -> None:
        lr = lower_xml_reference_independently(b"<not-xml")
        assert lr.ops == ()
        assert any(r.code == "xml_parse_error" for r in lr.residuals)


# --------------------------------------------------------------------------- #
# Promotion: two independent paths must agree.                                #
# --------------------------------------------------------------------------- #


def _replace_xml() -> bytes:
    return _modern_xml(_REPLACE_CLAUSE, bodies={"5": f"5 {_SEC} {_BODY5}"})


class TestPromotionPositive:
    def test_matching_replace_promotes_to_independent_reference_exact(self) -> None:
        xml = _replace_xml()
        d = independent_promotion(
            xml, "replace", "123/2020/5", _BODY5, source_lowering_id=_SRC_PARSER
        )
        assert isinstance(d, ReferenceExact)
        assert d.reference_id == "123/2020/5"
        # Review B1a: the equivalence names the INDEPENDENT OPERATION-TUPLE equality, NOT the
        # shared-parser caveat and NOT a sentinel dual-apply "state proof".
        assert "independent_operation_equality:" in d.equivalence_id
        assert "dual_apply" not in d.equivalence_id
        assert "reference_equivalent_under_parser" not in d.equivalence_id
        assert "prose_inert:" in d.equivalence_id

    def test_whitespace_only_payload_difference_now_escalates(self) -> None:
        # Sol §4.5 audit (honest correctness fix): WHITESPACE is no longer a certifying fold. A
        # whitespace-only difference is closed by the diagnostic quotient but is a masking risk
        # (collapses materially-significant line/table structure), so it escalates rather than
        # certifies. Only a byte-identical payload promotes (see the matching-replace test above).
        xml = _replace_xml()
        d = independent_promotion(
            xml, "replace", "123/2020/5", f"  {_BODY5}   ", source_lowering_id=_SRC_PARSER
        )
        assert not isinstance(d, ReferenceExact)
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.EQUIVALENCE_MASKING_RISK

    def test_repeal_promotes_without_payload(self) -> None:
        clause = f"Eduskunnan päätöksen mukaisesti kumotaan testilain (123/2020) 5 {_SEC}."
        xml = _modern_xml(clause)
        d = independent_promotion(
            xml, "repeal", "123/2020/5", None, source_lowering_id=_SRC_PARSER
        )
        assert isinstance(d, ReferenceExact)


class TestPromotionNearestWrong:
    def test_wrong_verb_same_payload_disagrees(self) -> None:
        # Reference independently lowers this as an INSERT; the source claims REPLACE.
        clause = f"Eduskunnan päätöksen mukaisesti lisätään testilakiin (123/2020) uusi 5 {_SEC} seuraavasti:"
        xml = _modern_xml(clause, bodies={"5": f"5 {_SEC} {_BODY5}"})
        d = independent_promotion(
            xml, "replace", "123/2020/5", _BODY5, source_lowering_id=_SRC_PARSER
        )
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.INDEPENDENT_APPLY_DISAGREEMENT

    def test_wrong_body_disagrees(self) -> None:
        xml = _replace_xml()
        d = independent_promotion(
            xml, "replace", "123/2020/5", "aivan eri sisältö tähän", source_lowering_id=_SRC_PARSER
        )
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.INDEPENDENT_APPLY_DISAGREEMENT

    def test_missing_source_payload_never_promotes(self) -> None:
        # DEFECT-1 REGRESSION: a None (missing) source body must NEVER be `or ""`-coerced into a
        # fold-equality. A replace with no source body cannot form an independent comparison.
        xml = _replace_xml()
        d = independent_promotion(
            xml, "replace", "123/2020/5", None, source_lowering_id=_SRC_PARSER
        )
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE

    def test_none_source_against_EMPTY_reference_body_never_promotes(self) -> None:
        # DEFECT-1 WITNESS (fails before the fix, passes after): an EMPTY XML section body plus a
        # None source payload previously fold-equalled ("" == "") into a FALSE ReferenceExact.
        # Missingness is not part of the text-equivalence quotient → never a promotion.
        xml = _modern_xml(_REPLACE_CLAUSE, bodies={"5": f"5 {_SEC}"})  # section header, empty body
        d = independent_promotion(
            xml, "replace", "123/2020/5", None, source_lowering_id=_SRC_PARSER
        )
        assert not isinstance(d, ReferenceExact)
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE

    def test_no_matching_independent_op_is_path_unavailable(self) -> None:
        xml = _replace_xml()  # only section 5 exists independently
        d = independent_promotion(
            xml, "replace", "123/2020/99", _BODY5, source_lowering_id=_SRC_PARSER
        )
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE

    def test_finer_than_section_source_ref_is_path_unavailable(self) -> None:
        # A momentti-level source ref (123/2020/5/1) is outside the clean whole-section slice.
        xml = _replace_xml()
        d = independent_promotion(
            xml, "replace", "123/2020/5/1", _BODY5, source_lowering_id=_SRC_PARSER
        )
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE

    def test_mixed_verb_reference_is_path_unavailable(self) -> None:
        # The shared parser would still lower this bill, but the independent path residuals it,
        # so the promotion is withheld (shared agreement alone never promotes).
        clause = (
            f"Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} "
            f"sekä lisätään uusi 7 {_SEC} seuraavasti:"
        )
        xml = _modern_xml(clause, bodies={"5": f"5 {_SEC} {_BODY5}"})
        d = independent_promotion(
            xml, "replace", "123/2020/5", _BODY5, source_lowering_id=_SRC_PARSER
        )
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE

    def test_same_lineage_cannot_self_promote(self) -> None:
        # HONEST STRENGTHENING (Sol §4.2; was: keyed on the same lowering_id STRING). If the
        # "source" declares the SAME engine LINEAGE as the independent AKN reference, the pair is
        # ONE path, not two — never a promotion. Independence is now proven by typed lineage
        # disjointness, so the test simulates the collapse by handing the source the reference's
        # own lineage (INDEPENDENT_AKN_LINEAGE); the lowering_id string is no longer the gate.
        from lawvm.finland.he_independent_lowering import INDEPENDENT_AKN_LINEAGE

        xml = _replace_xml()
        d = independent_promotion(
            xml,
            "replace",
            "123/2020/5",
            _BODY5,
            source_lowering_id=LOWERING_ID,
            source_lineage=INDEPENDENT_AKN_LINEAGE,
        )
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE

    def test_shared_component_source_lineage_is_refused_despite_distinct_id_string(self) -> None:
        # THE REGRESSION (the bug being fixed): the source lowering_id STRING differs from the
        # reference's, and the source acquisition engine differs too, but the source path SHARES
        # the reference's AKN LOWERING grammar component. The old string inequality would promote
        # a false ReferenceExact; the typed lineage predicate REFUSES it (shared lowering engine).
        from lawvm.core.lowering_lineage import (
            LineageComponent,
            LineageComponentKind,
            LoweringLineage,
        )

        shared_with_reference_grammar = (
            "lowerer:lawvm.finland.he_independent_lowering.akn_structural"
        )
        colliding_source_lineage = LoweringLineage(
            path_label="masquerade_source",
            components=frozenset(
                {
                    LineageComponent(
                        LineageComponentKind.ACQUISITION_ENGINE, "engine:pdfium_text_layer"
                    ),
                    LineageComponent(
                        LineageComponentKind.LOWERING_ENGINE, shared_with_reference_grammar
                    ),
                }
            ),
        )
        xml = _replace_xml()
        d = independent_promotion(
            xml,
            "replace",
            "123/2020/5",
            _BODY5,
            source_lowering_id="some.other.parser@b9",  # a DIFFERENT id string...
            source_lineage=colliding_source_lineage,  # ...but a SHARED lowering component
        )
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE


# --------------------------------------------------------------------------- #
# Non-masking equivalence gate (Sol ruling §4.4).                             #
# --------------------------------------------------------------------------- #


class TestNonMaskingCertificationGate:
    """A payload equality that leaned on a fold NOT proven non-masking (WHITESPACE_MIDWORD, a
    visible dash-run/dot-leader deletion) MUST NOT mint a ReferenceExact — it escalates to
    ``Unresolved(EQUIVALENCE_MASKING_RISK)``. Only the CERTIFYING (non-masking) fold subset
    earns a certification. "No counterexample in one corpus" is not non-masking.
    """

    @staticmethod
    def _xml(body: str) -> bytes:
        return _modern_xml(_REPLACE_CLAUSE, bodies={"5": f"5 {_SEC} {body}"})

    def test_tyon_antaja_wordboundary_split_is_masking_risk_not_exact(self) -> None:
        # THE negative pin (Sol ruling §4.4): the reference reads the SINGLE word "työnantaja"
        # (employer); the source reads TWO words "työn antaja" (an agent of work). These are a
        # GENUINE lexical distinction that only WHITESPACE_MIDWORD collapses. It must NOT certify.
        body_ref = "työnantaja maksaa palkan ja tämä teksti on riittävän pitkä vertailua varten"
        body_src = body_ref.replace("työnantaja", "työn antaja")
        d = independent_promotion(
            self._xml(body_ref), "replace", "123/2020/5", body_src,
            source_lowering_id=_SRC_PARSER,
        )
        assert not isinstance(d, ReferenceExact)
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.EQUIVALENCE_MASKING_RISK

    def test_dash_run_deletion_is_masking_risk_not_exact(self) -> None:
        # A visible dash-run "— — —" deletion was graduated by empirical adjudication, not a
        # structural non-masking proof → excluded from certification.
        body_ref = "Viidennen pykälän uusi teksti riittävän pitkänä vertailua varten tässä"
        body_src = body_ref + " — — —"
        d = independent_promotion(
            self._xml(body_ref), "replace", "123/2020/5", body_src,
            source_lowering_id=_SRC_PARSER,
        )
        assert not isinstance(d, ReferenceExact)
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.EQUIVALENCE_MASKING_RISK

    def test_whitespace_only_difference_now_escalates_not_certifies(self) -> None:
        # Sol §4.5 audit (honest correctness fix, NOT a weakening): WHITESPACE is no longer a
        # certifying fold — it collapses materially-significant line/table structure. A payload
        # pair equal ONLY via a whitespace difference must now escalate to EQUIVALENCE_MASKING_RISK,
        # never a ReferenceExact. Only a byte-identical payload certifies (see the control below).
        body = "Viidennen pykälän uusi teksti riittävän pitkänä vertailua varten tässä"
        d = independent_promotion(
            self._xml(body), "replace", "123/2020/5", f"   {body}    ",
            source_lowering_id=_SRC_PARSER,
        )
        assert not isinstance(d, ReferenceExact)
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.EQUIVALENCE_MASKING_RISK

    def test_byte_identical_payload_still_certifies(self) -> None:
        # THE surviving certifying path: a raw BYTE-IDENTICAL payload fires NO fold, so the
        # (now-empty) certifying gate passes and the full independence/op-tuple/dual-apply gate
        # mints a ReferenceExact. This is the control proving the empty-fold change did not break
        # the legitimate byte-exact promotion.
        body = "Viidennen pykälän uusi teksti riittävän pitkänä vertailua varten tässä"
        d = independent_promotion(
            self._xml(body), "replace", "123/2020/5", body,
            source_lowering_id=_SRC_PARSER,
        )
        assert isinstance(d, ReferenceExact)

    def test_certifying_fingerprint_is_distinct_from_full_fold_set(self) -> None:
        # Re-key discipline (§4.4.v): the strict certifying profile has its OWN content-address.
        from lawvm.finland.he_independent_lowering import (
            NON_MASKING_FOLD_SET_FINGERPRINT,
            FOLD_SET_FINGERPRINT,
            independent_equivalence_id,
        )

        assert NON_MASKING_FOLD_SET_FINGERPRINT != FOLD_SET_FINGERPRINT
        eid = independent_equivalence_id("src@b1", "ref@b1")
        assert f"prose_inert:{NON_MASKING_FOLD_SET_FINGERPRINT}" in eid


# --------------------------------------------------------------------------- #
# Carrier hygiene.                                                             #
# --------------------------------------------------------------------------- #


class TestDeclaredLineagesAreProvablyDisjoint:
    """Sol §4.2: the two HE paths DECLARE their real engine lineages and are PROVEN disjoint.

    This is the positive proof that the two-independent-paths ReferenceExact is honestly earned:
    the source (PDF + shared ``he_branch_parser``) and reference (XML + independent AKN grammar)
    lineages share NO engine-lineage component, so the typed predicate returns independent.
    """

    def test_source_and_reference_lineages_share_no_component(self) -> None:
        from lawvm.core.lowering_lineage import LineageIndependent, lineage_independent
        from lawvm.finland.he_independent_lowering import (
            INDEPENDENT_AKN_LINEAGE,
            SOURCE_SHARED_PARSER_LINEAGE,
        )

        # No shared token in either direction — genuinely disjoint (acquisition AND lowering).
        assert not (
            SOURCE_SHARED_PARSER_LINEAGE.component_tokens()
            & INDEPENDENT_AKN_LINEAGE.component_tokens()
        )
        verdict = lineage_independent(
            SOURCE_SHARED_PARSER_LINEAGE, INDEPENDENT_AKN_LINEAGE
        )
        assert isinstance(verdict, LineageIndependent)

    def test_reference_lowering_component_names_this_modules_akn_grammar(self) -> None:
        # The reference LOWERING engine must name THIS module's AKN grammar (never he_branch_parser)
        # — the code-level independence discipline, made an inspectable typed fact.
        from lawvm.finland.he_independent_lowering import INDEPENDENT_AKN_LINEAGE

        tokens = INDEPENDENT_AKN_LINEAGE.component_tokens()
        assert (
            "lowering_engine=lowerer:lawvm.finland.he_independent_lowering.akn_structural"
            in tokens
        )
        assert not any("he_branch_parser" in t for t in tokens)


class TestCarriers:
    def test_executable_op_is_frozen(self) -> None:
        from dataclasses import FrozenInstanceError

        import pytest

        op = ExecutableHEOp("replace", legal_address_for("1/2020", "1"), "x", "span")
        field_name = "action"  # dynamic → not a constant setattr (ruff B010)
        with pytest.raises(FrozenInstanceError):
            setattr(op, field_name, "insert")

    def test_target_is_the_explicit_legal_address_type(self) -> None:
        op = ExecutableHEOp("replace", legal_address_for("1/2020", "1"), "x", "span")
        assert isinstance(op.target, LegalAddress)

    def test_fold_fingerprint_parity_with_compare_module(self) -> None:
        from lawvm.finland.he_independent_lowering import FOLD_SET_FINGERPRINT as HIL_FP
        from lawvm.tools.fi_he_ir_compare import FOLD_SET_FINGERPRINT as CMP_FP

        assert HIL_FP == CMP_FP

    def test_independent_lowering_id_is_distinct_from_shared_parser(self) -> None:
        from lawvm.tools.fi_he_ir_compare import PARSER_ID

        assert LOWERING_ID != PARSER_ID


# --------------------------------------------------------------------------- #
# B1a: the sentinel dual-apply's epistemic ROLE is a DERIVED consistency check. #
# --------------------------------------------------------------------------- #


class TestDualApplyRoleIsDerivedConsistencyCheck:
    """Review B1a: the pure sentinel dual-apply is DEMOTED from an independent-state proof to a
    deterministic projection-consistency check over already-established operation-tuple equality.
    Pin the ROLE LABEL so the epistemic claim cannot silently drift back to "independent state
    proof".
    """

    def test_role_label_is_the_derived_projection_consistency_semantics(self) -> None:
        from lawvm.core.op_dual_apply import DERIVED_OPERATION_PROJECTION_CONSISTENT
        from lawvm.finland.he_independent_lowering import DUAL_APPLY_ROLE

        # The promotion layer re-exports the derived role; it is NOT an "independent state proof".
        assert DUAL_APPLY_ROLE == DERIVED_OPERATION_PROJECTION_CONSISTENT
        assert DUAL_APPLY_ROLE == "derived_operation_projection_consistent"
        assert "proof" not in DUAL_APPLY_ROLE
        assert "independent_state" not in DUAL_APPLY_ROLE

    def test_module_docstrings_demote_the_dual_apply_from_proof_to_derived_check(self) -> None:
        import lawvm.core.op_dual_apply as oda

        doc = oda.__doc__ or ""
        # The module doc must state the DERIVED role and the vacuity of the state/receipt match.
        assert "DERIVED" in doc
        assert "BY CONSTRUCTION" in doc
        assert "NO independent information" in doc

    def test_promotion_equivalence_id_names_operation_equality_not_state_proof(self) -> None:
        from lawvm.finland.he_independent_lowering import independent_equivalence_id

        eid = independent_equivalence_id("src@b1", "ref@b1")
        assert eid.startswith("independent_operation_equality:")
        assert "dual_apply" not in eid
