"""Contract tests for the INDEPENDENT XML/AKN reference lowering + promotion (roadmap T3.2).

:mod:`lawvm.finland.he_independent_lowering` lowers the trusted XML reference through a SECOND,
independent path (never ``he_branch_parser``) and — with the pure sentinel dual-applier —
promotes a matched op to a two-independent-paths ``ReferenceExact`` ONLY when both lower and a
dual application agrees. Most cases are hermetic scripted AKN; one corpus-gated regression pins
the real chapter-nested structure that motivated behaviour version b3.
"""
import gzip
import time
from dataclasses import replace
from pathlib import Path

import pytest

import lawvm.finland.he_independent_lowering as he_lowering
from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import LegalAddress
from lawvm.core.source_document.disposition import (
    ReferenceExact,
    Unresolved,
    UnresolvedReason,
)
from lawvm.finland.he_independent_lowering import (
    CANDIDATE_LOWERING_ID,
    LOWERING_ID,
    ExecutableHEOp,
    LoweringResult,
    legal_address_for,
    lower_xml_reference_for_proposals,
    lower_xml_reference_independently,
    independent_promotion,
)

_SEC = "§"
_SRC_PARSER = "lawvm.finland.he_branch_parser._parse_one_clause@b1"  # a distinct (shared) id
_HE_ARCHIVE = resolve_farchive_path("fi_government_proposal.farchive", explicit_env="LAWVM_HE_ARCHIVE_DB")[0]
_REAL_RESIDUAL_FIXTURES = Path(__file__).parent / "fixtures" / "he_candidate_frontier_sources"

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
    ).encode()


def _modern_xml_with_raw_wrapper(clause: str, wrapper_xml: str) -> bytes:
    return (
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        "<act><mainBody>"
        '<hcontainer name="bills"><hcontainer name="bill" eId="bill_1">'
        f'<hcontainer name="enactingClause"><p>{clause}</p></hcontainer>'
        f'<hcontainer name="statuteProvisionsWrapper">{wrapper_xml}</hcontainer>'
        "</hcontainer></hcontainer></mainBody></act></akomaNtoso>"
    ).encode()


def _modern_chaptered_xml(
    clause: str,
    chapters: dict[str, dict[str, str]],
) -> bytes:
    """Build a modern HE whose wrapper owns chapter-scoped section bodies."""
    chapter_xml = ""
    for chapter_label, bodies in chapters.items():
        sections = "".join(
            f'<section eId="bill_1__chp_{chapter_label}__sec_{key}">'
            f"<p>{text}</p></section>"
            for key, text in bodies.items()
        )
        chapter_xml += (
            f'<chapter eId="bill_1__chp_{chapter_label}">'
            f"<num>{chapter_label} luku</num>{sections}</chapter>"
        )
    return (
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        "<act><mainBody>"
        '<hcontainer name="bills"><hcontainer name="bill" eId="bill_1">'
        f'<hcontainer name="enactingClause"><p>{clause}</p></hcontainer>'
        f'<hcontainer name="statuteProvisionsWrapper">{chapter_xml}</hcontainer>'
        "</hcontainer></hcontainer></mainBody></act></akomaNtoso>"
    ).encode()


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

    def test_chapter_scoped_repeal_refuses_bare_section_address(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti kumotaan testilain (123/2020) "
            f"2 luvun 5 {_SEC}."
        )

        result = lower_xml_reference_independently(_modern_xml(clause))

        assert result.ops == ()
        assert len(result.residuals) == 1
        assert result.residuals[0].code == "chapter_scope_required"
        assert "2 luvun 5 §" in result.residuals[0].detail

    def test_verbless_clause_is_a_typed_residual_not_a_fallback(self) -> None:
        # A clause with NO governing verb in its operative part lowers NOTHING — a typed residual,
        # never a shared-parser fallback.
        clause = f"Eduskunnan päätöksen mukaisesti testilain (123/2020) 5 {_SEC} seuraavasti:"
        xml = _modern_xml(clause, bodies={"5": f"5 {_SEC} {_BODY5}"})
        lr = lower_xml_reference_independently(xml)
        assert lr.ops == ()
        assert any(r.code == "no_governing_verb" for r in lr.residuals)

    def test_legacy_structure_is_a_typed_residual(self) -> None:
        legacy = (
            '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            '<act><mainBody><hcontainer name="enactment-text">'
            "<section><p>Ehdotetaan, että testilain (123/2020) 5 § muutetaan.</p></section>"
            "</hcontainer></mainBody></act></akomaNtoso>"
        ).encode()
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

    @pytest.mark.skipif(not _HE_ARCHIVE.exists(), reason="HE farchive not present")
    def test_he_101_2023_preserves_real_chapter_scope(self) -> None:
        """HE 101/2023's nested AKN sections retain their structural chapter address."""
        from farchive import Farchive

        archive = Farchive(str(_HE_ARCHIVE), readonly=True)
        try:
            xml = archive.get("akn/fi/doc/government-proposal/2023/101/fin@/main.xml")
        finally:
            archive.close()

        assert xml is not None
        result = lower_xml_reference_independently(xml)
        chapter_target = legal_address_for("447/2016", "10b", chapter_label="3")

        assert result.op_for(chapter_target) is not None
        assert not any(r.code == "span_target_unresolved" for r in result.residuals)
        assert all(
            op.target != legal_address_for("447/2016", "10b")
            for op in result.ops
        )


# --------------------------------------------------------------------------- #
# Task #40: COORDINATED MULTI-VERB enacting clauses segment into verb spans.   #
# GENERAL fixtures (NOT HE 1/2023-specific) — synthetic AKN by construction.   #
# --------------------------------------------------------------------------- #


class TestMultiVerbSpanSegmentation:
    """A coordinated enacting clause is segmented into one verb-governed span per verb and each
    span lowered independently; every ambiguity is a TYPED residual, never a silent drop and never
    a shared-parser fallback."""

    @staticmethod
    def _ops(lr) -> dict:
        return {(op.action, op.target): op for op in lr.ops}

    def test_replace_plus_insert_coordination_lowers_both(self) -> None:
        clause = (
            f"Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} "
            f"ja lisätään testilakiin uusi 6 {_SEC} seuraavasti:"
        )
        xml = _modern_xml(
            clause,
            bodies={"5": f"5 {_SEC} viidennen pykälän uusi teksti", "6": f"6 {_SEC} kuudennen sisältö"},
        )
        lr = lower_xml_reference_independently(xml)
        ops = self._ops(lr)
        assert ("replace", legal_address_for("123/2020", "5")) in ops
        assert ("insert", legal_address_for("123/2020", "6")) in ops
        assert lr.residuals == ()

    def test_replace_plus_repeal_coordination_lowers_both(self) -> None:
        clause = (
            f"Eduskunnan päätöksen mukaisesti kumotaan testilain (123/2020) 9 {_SEC} "
            f"sekä muutetaan 5 {_SEC} seuraavasti:"
        )
        xml = _modern_xml(clause, bodies={"5": f"5 {_SEC} viidennen uusi teksti"})
        lr = lower_xml_reference_independently(xml)
        ops = self._ops(lr)
        assert ("replace", legal_address_for("123/2020", "5")) in ops
        assert ("repeal", legal_address_for("123/2020", "9")) in ops
        assert ops[("repeal", legal_address_for("123/2020", "9"))].payload is None

    def test_three_verb_coordination_lowers_all_three(self) -> None:
        clause = (
            f"Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC}, "
            f"kumotaan 9 {_SEC} ja lisätään uusi 6 {_SEC} seuraavasti:"
        )
        xml = _modern_xml(
            clause, bodies={"5": f"5 {_SEC} viides teksti", "6": f"6 {_SEC} kuudes teksti"}
        )
        lr = lower_xml_reference_independently(xml)
        ops = self._ops(lr)
        assert ("replace", legal_address_for("123/2020", "5")) in ops
        assert ("insert", legal_address_for("123/2020", "6")) in ops
        assert ("repeal", legal_address_for("123/2020", "9")) in ops

    def test_section_claimed_by_no_span_is_unclaimed_section_residual(self) -> None:
        # A wrapper body for §8 exists but NEITHER the replace nor the insert span names §8 → the
        # section is a typed ``unclaimed_section`` residual, and NO op is minted for it.
        clause = (
            f"Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} "
            f"ja lisätään uusi 6 {_SEC} seuraavasti:"
        )
        xml = _modern_xml(
            clause,
            bodies={
                "5": f"5 {_SEC} viides teksti",
                "6": f"6 {_SEC} kuudes teksti",
                "8": f"8 {_SEC} kahdeksas orpo teksti",
            },
        )
        lr = lower_xml_reference_independently(xml)
        assert lr.op_for(legal_address_for("123/2020", "8")) is None
        assert any(r.code == "unclaimed_section" for r in lr.residuals)

    def test_section_claimed_by_two_spans_is_ambiguous_residual(self) -> None:
        # BOTH the replace and the insert span name §5 → which verb governs its body is genuinely
        # ambiguous → typed ``ambiguous_span_segmentation``, NO op minted (never an arbitrary pick).
        clause = (
            f"Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} "
            f"ja lisätään 5 {_SEC}:ään uusi 4 momentti seuraavasti:"
        )
        xml = _modern_xml(clause, bodies={"5": f"5 {_SEC} viides teksti"})
        lr = lower_xml_reference_independently(xml)
        assert lr.op_for(legal_address_for("123/2020", "5")) is None
        assert any(r.code == "ambiguous_span_segmentation" for r in lr.residuals)

    def test_span_target_with_no_wrapper_body_is_span_target_unresolved(self) -> None:
        # The insert span names §7 but NO wrapper body satisfies it → typed ``span_target_unresolved``
        # (a structural incompleteness), never a silent drop. The replace §5 still lowers.
        clause = (
            f"Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} "
            f"ja lisätään uusi 7 {_SEC} seuraavasti:"
        )
        xml = _modern_xml(clause, bodies={"5": f"5 {_SEC} viides teksti"})
        lr = lower_xml_reference_independently(xml)
        op5 = lr.op_for(legal_address_for("123/2020", "5"))
        assert op5 is not None and op5.action == "replace"
        assert lr.op_for(legal_address_for("123/2020", "7")) is None
        assert any(r.code == "span_target_unresolved" for r in lr.residuals)

    def test_single_distinct_verb_repeated_still_governs_whole_wrapper(self) -> None:
        # Two ``muutetaan`` spans (a single DISTINCT action) govern EVERY wrapper section
        # unconditionally — preserving the pre-#40 single-verb behaviour — even a §8 the operative
        # target list never enumerated (no ambiguity: the action is unambiguously replace).
        clause = (
            f"Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} "
            f"ja muutetaan 6 {_SEC} seuraavasti:"
        )
        xml = _modern_xml(
            clause,
            bodies={
                "5": f"5 {_SEC} viides teksti",
                "6": f"6 {_SEC} kuudes teksti",
                "8": f"8 {_SEC} kahdeksas teksti listaamatta",
            },
        )
        lr = lower_xml_reference_independently(xml)
        assert {op.action for op in lr.ops} == {"replace"}
        op8 = lr.op_for(legal_address_for("123/2020", "8"))
        assert op8 is not None and op8.action == "replace"
        assert lr.residuals == ()

    def test_history_marker_does_not_swallow_a_following_verb_span(self) -> None:
        # A "sellaisina kuin …" provenance clause after the FIRST span must NOT hide the SECOND
        # verb: the ``lisätään`` span still lowers, and a prior-act "N §" inside the history (written
        # "laissa N/Y") injects no phantom target.
        clause = (
            f"Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC}, "
            f"sellaisina kuin niistä ovat 5 {_SEC} laissa 900/2019, "
            f"ja lisätään uusi 6 {_SEC} seuraavasti:"
        )
        xml = _modern_xml(
            clause, bodies={"5": f"5 {_SEC} viides teksti", "6": f"6 {_SEC} kuudes teksti"}
        )
        lr = lower_xml_reference_independently(xml)
        ops = self._ops(lr)
        assert ("replace", legal_address_for("123/2020", "5")) in ops
        assert ("insert", legal_address_for("123/2020", "6")) in ops


class TestChapterScopedWrapperLowering:
    """AKN chapter structure must survive into candidate addresses.

    A repeated bare section label in a mixed-action clause is not enough to select one chapter:
    that case stays typed and unresolved until the clause grammar binds chapter scope.
    """

    def test_sole_action_lowers_repeated_labels_to_distinct_chapter_addresses(
        self,
    ) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"1 luvun 5 {_SEC} ja 2 luvun 5 {_SEC} seuraavasti:"
        )
        xml = _modern_chaptered_xml(
            clause,
            {
                "1": {"5": f"5 {_SEC} ensimmäisen luvun viides"},
                "2": {"5": f"5 {_SEC} toisen luvun viides"},
            },
        )

        result = lower_xml_reference_independently(xml)

        assert result.residuals == ()
        assert {op.target for op in result.ops} == {
            legal_address_for("123/2020", "5", chapter_label="1"),
            legal_address_for("123/2020", "5", chapter_label="2"),
        }

    def test_mixed_actions_lower_unique_labels_with_structural_chapter_scope(
        self,
    ) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"1 luvun 5 {_SEC} ja lisätään 2 lukuun uusi 6 {_SEC} seuraavasti:"
        )
        xml = _modern_chaptered_xml(
            clause,
            {
                "1": {"5": f"5 {_SEC} ensimmäisen luvun viides"},
                "2": {"6": f"6 {_SEC} toisen luvun kuudes"},
            },
        )

        result = lower_xml_reference_independently(xml)

        assert result.residuals == ()
        assert {(op.action, op.target) for op in result.ops} == {
            (
                "replace",
                legal_address_for("123/2020", "5", chapter_label="1"),
            ),
            (
                "insert",
                legal_address_for("123/2020", "6", chapter_label="2"),
            ),
        }

    def test_mixed_actions_bind_repeated_label_by_explicit_chapter(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"1 luvun 5 {_SEC} ja lisätään 2 lukuun uusi 5 {_SEC} seuraavasti:"
        )
        xml = _modern_chaptered_xml(
            clause,
            {
                "1": {"5": f"5 {_SEC} ensimmäisen luvun viides"},
                "2": {"5": f"5 {_SEC} toisen luvun viides"},
            },
        )

        result = lower_xml_reference_for_proposals(xml)

        assert result.residuals == ()
        assert {(operation.action, operation.target) for operation in result.ops} == {
            (
                "replace",
                legal_address_for("123/2020", "5", chapter_label="1"),
            ),
            (
                "insert",
                legal_address_for("123/2020", "5", chapter_label="2"),
            ),
        }

    def test_mixed_actions_refuse_repeated_bare_label_across_chapters(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"5 {_SEC} ja lisätään uusi 6 {_SEC} seuraavasti:"
        )
        xml = _modern_chaptered_xml(
            clause,
            {
                "1": {"5": f"5 {_SEC} ensimmäisen luvun viides"},
                "2": {
                    "5": f"5 {_SEC} toisen luvun viides",
                    "6": f"6 {_SEC} toisen luvun kuudes",
                },
            },
        )

        result = lower_xml_reference_independently(xml)

        assert {
            row.source_span
            for row in result.residuals
            if row.code == "chapter_scope_required"
        } == {
            "bill_1__chp_1__sec_5",
            "bill_1__chp_2__sec_5",
        }
        assert result.op_for(
            legal_address_for("123/2020", "6", chapter_label="2")
        ) is not None

    def test_unreadable_chapter_num_is_typed_not_erased(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"5 {_SEC} seuraavasti:"
        )
        source = _modern_chaptered_xml(
            clause,
            {"1": {"5": f"5 {_SEC} viides"}},
        ).replace(b"<num>1 luku</num>", b"<num>Tuntematon luku</num>")

        result = lower_xml_reference_independently(source)

        assert result.ops == ()
        assert len(result.residuals) == 1
        assert result.residuals[0].code == "unparsable_chapter_header"


class TestBoundedTargetListGrammar:
    """Shared-sign lists/ranges and whole chapters are exact, bounded, and non-masking."""

    def test_shared_section_sign_lists_bind_each_action(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"4 ja 5 {_SEC} sekä lisätään uusi 6, 7 ja 8 {_SEC} seuraavasti:"
        )
        xml = _modern_xml(
            clause,
            bodies={
                str(label): f"{label} {_SEC} sisältö {label}"
                for label in range(4, 9)
            },
        )

        result = lower_xml_reference_for_proposals(xml)

        assert result.residuals == ()
        assert {(operation.action, operation.target.path[-1][1]) for operation in result.ops} == {
            ("replace", "4"),
            ("replace", "5"),
            ("insert", "6"),
            ("insert", "7"),
            ("insert", "8"),
        }

    def test_numeric_and_abbreviated_letter_ranges_expand(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"4–6 {_SEC} ja lisätään uusi 41 a–c {_SEC} seuraavasti:"
        )
        xml = _modern_xml(
            clause,
            bodies={
                "4": f"4 {_SEC} neljä",
                "5": f"5 {_SEC} viisi",
                "6": f"6 {_SEC} kuusi",
                "41a": f"41 a {_SEC} a",
                "41b": f"41 b {_SEC} b",
                "41c": f"41 c {_SEC} c",
            },
        )

        result = lower_xml_reference_for_proposals(xml)

        assert result.residuals == ()
        assert {(operation.action, operation.target.path[-1][1]) for operation in result.ops} == {
            ("replace", "4"),
            ("replace", "5"),
            ("replace", "6"),
            ("insert", "41a"),
            ("insert", "41b"),
            ("insert", "41c"),
        }

    def test_target_list_scanner_rejects_long_malformed_surface_within_budget(self) -> None:
        """The candidate-only target grammar remains linear on a separator-heavy refusal."""
        expression = ("5" + " " * 3 + "ja" + " " * 3) * 1_500 + "x"
        started = time.perf_counter()

        assert he_lowering._expand_target_list(expression) == ()

        elapsed_ms = (time.perf_counter() - started) * 1000
        assert elapsed_ms < 100, f"target-list scanner regressed: {elapsed_ms:.1f} ms"

    def test_point_range_never_becomes_section_targets(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"5 {_SEC} ja lisätään 5 {_SEC}:ään uusi 12–19 kohta seuraavasti:"
        )
        xml = _modern_xml(clause, bodies={"5": f"5 {_SEC} viides"})

        result = lower_xml_reference_for_proposals(xml)

        operation = result.op_for(legal_address_for("123/2020", "5"))
        assert operation is not None and operation.action == "replace"
        assert {row.code for row in result.residuals} == {
            "unsupported_target_granularity"
        }
        assert all(
            operation.target.path[-1][1] not in {"12", "19"}
            for operation in result.ops
        )

    def test_finer_replace_refuses_whole_section_escalation(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"5 {_SEC}:n 2 momentti ja lisätään uusi 6 {_SEC} seuraavasti:"
        )
        xml = _modern_xml(
            clause,
            bodies={
                "5": f"5 {_SEC} viidennen koko uusi snapshot",
                "6": f"6 {_SEC} kuudes",
            },
        )

        result = lower_xml_reference_for_proposals(xml)

        assert {
            (operation.action, operation.target.path[-1][1])
            for operation in result.ops
        } == {("insert", "6")}
        assert any(
            row.code == "unsupported_target_granularity"
            and row.detail.startswith("replace 5 § host:")
            for row in result.residuals
        )
        assert any(
            row.code == "unsupported_target_granularity"
            and row.detail.startswith("replace unclosed target surface:")
            for row in result.residuals
        )
        assert any(
            row.code == "unclaimed_section" and row.detail == "5"
            for row in result.residuals
        )

    def test_omission_marker_refuses_incomplete_whole_section_snapshot(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"5 {_SEC}:n 2 momentti seuraavasti:"
        )
        xml = _modern_xml(
            clause,
            bodies={
                "5": (
                    f"5 {_SEC} uusi momentti"
                    '<hcontainer name="omission"><p>— — —</p></hcontainer>'
                )
            },
        )

        result = lower_xml_reference_for_proposals(xml)

        assert result.ops == ()
        details = {row.detail for row in result.residuals}
        assert any(detail.startswith("replace 5 § host:") for detail in details)
        assert any(
            detail.startswith(
                "wrapper section contains an explicit omission marker:"
            )
            for detail in details
        )
        assert any(
            detail.startswith("replace unclosed target surface:") for detail in details
        )

    def test_finer_repeal_is_accounted_as_unsupported(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti kumotaan testilain (123/2020) "
            f"5 {_SEC}:n 2 momentti ja 6 {_SEC}."
        )

        result = lower_xml_reference_for_proposals(_modern_xml(clause))

        assert {
            (operation.action, operation.target.path[-1][1])
            for operation in result.ops
        } == {("repeal", "6")}
        assert any(
            row.code == "unsupported_target_granularity"
            and row.detail.startswith("repeal 5 § host:")
            for row in result.residuals
        )

    @pytest.mark.parametrize(
        ("target_text", "kind"),
        (
            ("nimike ja 5 §", "statute_title"),
            ("5 § ja liite", "appendix"),
            ("3 luvun otsikko ja 5 §", "chapter_heading"),
            ("uusi 3 luku ja 5 §", "new_chapter"),
            ("I osa ja 5 §", "part"),
            ("5 § ja väliotsikko", "other_heading"),
            ("5 § ja johtolause", "other_heading"),
        ),
    )
    def test_unrepresentable_structural_target_is_typed_residual(
        self, target_text: str, kind: str
    ) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"{target_text} seuraavasti:"
        )

        result = lower_xml_reference_for_proposals(
            _modern_xml(clause, bodies={"5": f"5 {_SEC} viides"})
        )

        assert any(
            row.code == "unsupported_target_granularity"
            and row.detail.startswith(f"replace target kind {kind}:")
            for row in result.residuals
        )

    def test_appendix_target_residual_has_named_witness(self) -> None:
        """Keep a stable non-parametrized witness for the E2 residual mutant."""
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"5 {_SEC} ja liite seuraavasti:"
        )

        result = lower_xml_reference_for_proposals(
            _modern_xml(clause, bodies={"5": f"5 {_SEC} viides"})
        )

        assert any(
            row.code == "unsupported_target_granularity"
            and row.detail.startswith("replace target kind appendix:")
            for row in result.residuals
        )

    def test_unresolved_commencement_placeholder_refuses_wrapper_boundary(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"8 {_SEC} seuraavasti:"
        )
        xml = _modern_xml(
            clause,
            bodies={
                "8": (
                    f"8 {_SEC} Voimaantulo Tämä laki tulee voimaan 1 päivänä tammikuuta "
                    "2027. Tämä laki tulee voimaan päivänä kuuta 20."
                )
            },
        )

        result = lower_xml_reference_for_proposals(xml)

        assert result.ops == ()
        assert len(result.residuals) == 1
        assert result.residuals[0].code == "ambiguous_wrapper_boundary"
        assert result.residuals[0].detail.startswith(
            "wrapper section contains an unresolved commencement placeholder:"
        )

    def test_appendix_plural_cannot_be_consumed_as_section_numbers(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"liitteet 1 ja 2 sekä 5 {_SEC} seuraavasti:"
        )
        result = lower_xml_reference_for_proposals(
            _modern_xml(
                clause,
                bodies={
                    "1": f"1 {_SEC} yksi",
                    "2": f"2 {_SEC} kaksi",
                    "5": f"5 {_SEC} viisi",
                },
            )
        )

        assert any(
            row.code == "unsupported_target_granularity"
            and row.detail.startswith("replace unclosed target surface:")
            for row in result.residuals
        )

    @pytest.mark.parametrize(
        "extra",
        (
            '<hcontainer name="omission"><p>— — —</p></hcontainer>',
            '<hcontainer name="entryIntoForce">'
            "<p>Tämä laki tulee voimaan päivänä kuuta 20.</p></hcontainer>",
            "<tblock><p>unowned wrapper unit</p></tblock>",
        ),
    )
    def test_wrapper_level_unit_never_disappears(self, extra: str) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"5 {_SEC} seuraavasti:"
        )
        result = lower_xml_reference_for_proposals(
            _modern_xml_with_raw_wrapper(
                clause,
                f'<section eId="bill_1__sec_5"><p>5 {_SEC} viisi</p></section>'
                f"{extra}",
            )
        )

        assert result.residuals
        assert any(
            row.code
            in {"unsupported_target_granularity", "ambiguous_wrapper_boundary"}
            for row in result.residuals
        )

    def test_untyped_omission_run_never_becomes_payload(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"5 {_SEC} seuraavasti:"
        )
        result = lower_xml_reference_for_proposals(
            _modern_xml(clause, bodies={"5": f"5 {_SEC} uusi — — — jatko"})
        )

        assert result.ops == ()
        assert any(
            row.code == "unsupported_target_granularity"
            and row.detail.startswith(
                "wrapper section contains an untyped omission:"
            )
            for row in result.residuals
        )

    @pytest.mark.parametrize(
        "marker",
        ("- - -", "− − −", "― ― ―", ". . .", "… … …"),
    )
    def test_known_untyped_omission_glyph_families_never_become_payload(
        self, marker: str
    ) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"5 {_SEC} seuraavasti:"
        )
        result = lower_xml_reference_for_proposals(
            _modern_xml(clause, bodies={"5": f"5 {_SEC} uusi {marker} jatko"})
        )

        assert result.ops == ()
        assert any(
            row.code == "unsupported_target_granularity"
            and row.detail.startswith("wrapper section contains an untyped omission:")
            for row in result.residuals
        )

    @pytest.mark.parametrize(
        "wrapper_xml",
        (
            '— — —<section eId="bill_1__sec_5"><p>5 § viisi</p></section>',
            '<section eId="bill_1__sec_5"><p>5 § viisi</p></section>— — —',
            '<chapter eId="bill_1__chp_1">raw<num>1 luku</num>'
            '<section eId="bill_1__chp_1__sec_5"><p>5 § viisi</p></section>'
            "tail</chapter>",
        ),
    )
    def test_non_whitespace_wrapper_text_and_tails_never_disappear(
        self, wrapper_xml: str
    ) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"5 {_SEC} seuraavasti:"
        )
        result = lower_xml_reference_for_proposals(
            _modern_xml_with_raw_wrapper(clause, wrapper_xml)
        )

        assert result.residuals
        assert any(
            row.code == "unsupported_target_granularity"
            and row.detail.startswith(("unowned wrapper text:", "unowned wrapper tail:"))
            for row in result.residuals
        )

    def test_duplicate_provisions_wrappers_are_all_residualized(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"5 {_SEC} seuraavasti:"
        )
        xml = (
            '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            "<act><mainBody>"
            '<hcontainer name="bills"><hcontainer name="bill" eId="bill_1">'
            f'<hcontainer name="enactingClause"><p>{clause}</p></hcontainer>'
            '<hcontainer name="statuteProvisionsWrapper" eId="wrapper_1">'
            '<section eId="bill_1__sec_5"><p>5 § viisi</p></section></hcontainer>'
            '<hcontainer name="statuteProvisionsWrapper" eId="wrapper_2">'
            '— — —<section eId="bill_1__sec_6"><p>6 § kuusi</p></section></hcontainer>'
            "</hcontainer></hcontainer></mainBody></act></akomaNtoso>"
        ).encode()

        result = lower_xml_reference_for_proposals(xml)

        assert result.ops == ()
        duplicate_rows = [
            row
            for row in result.residuals
            if row.code == "ambiguous_wrapper_boundary"
            and row.detail.startswith("duplicate statuteProvisionsWrapper")
        ]
        assert [row.source_span for row in duplicate_rows] == ["wrapper_1", "wrapper_2"]
        assert all(row.detail for row in duplicate_rows)

    @pytest.mark.parametrize("action", ("muutetaan", "kumotaan"))
    def test_new_modifier_is_not_accepted_for_replace_or_repeal(
        self, action: str
    ) -> None:
        clause = (
            f"Eduskunnan päätöksen mukaisesti {action} testilain (123/2020) "
            f"uusi 5 {_SEC} seuraavasti:"
        )
        result = lower_xml_reference_for_proposals(
            _modern_xml(clause, bodies={"5": f"5 {_SEC} viisi"})
        )

        assert any(
            row.code == "unsupported_target_granularity"
            and "unclosed target surface" in row.detail
            for row in result.residuals
        )

    def test_reversed_range_does_not_match_its_end_as_a_section(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"9–4 {_SEC} ja lisätään uusi 8 {_SEC} seuraavasti:"
        )
        xml = _modern_xml(
            clause,
            bodies={
                "4": f"4 {_SEC} neljä",
                "8": f"8 {_SEC} kahdeksan",
            },
        )

        result = lower_xml_reference_for_proposals(xml)

        assert result.op_for(legal_address_for("123/2020", "4")) is None
        assert result.op_for(legal_address_for("123/2020", "8")) is not None
        assert any(
            row.code == "unclaimed_section" and row.detail == "4"
            for row in result.residuals
        )

    def test_missing_range_member_is_explicit_not_partial_silent(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"4–6 {_SEC} ja lisätään uusi 8 {_SEC} seuraavasti:"
        )
        xml = _modern_xml(
            clause,
            bodies={
                "4": f"4 {_SEC} neljä",
                "6": f"6 {_SEC} kuusi",
                "8": f"8 {_SEC} kahdeksan",
            },
        )

        result = lower_xml_reference_for_proposals(xml)

        assert any(
            row.code == "span_target_unresolved" and "replace 5" in row.detail
            for row in result.residuals
        )

    def test_explicit_chapter_mismatch_never_falls_back_to_unique_label(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"1 luvun 5 {_SEC} ja lisätään 2 lukuun uusi 6 {_SEC} seuraavasti:"
        )
        xml = _modern_chaptered_xml(
            clause,
            {"2": {"5": f"5 {_SEC} väärä luku", "6": f"6 {_SEC} kuudes"}},
        )

        result = lower_xml_reference_for_proposals(xml)

        assert result.op_for(
            legal_address_for("123/2020", "5", chapter_label="2")
        ) is None
        assert any(
            row.code == "span_target_unresolved" and "replace 1/5" in row.detail
            for row in result.residuals
        )

    def test_chapter_title_does_not_claim_descendants(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            "2 luvun otsikko ja lisätään uusi 3 luku seuraavasti:"
        )
        xml = _modern_chaptered_xml(
            clause,
            {
                "2": {"5": f"5 {_SEC} toisen luvun viides"},
                "3": {"6": f"6 {_SEC} kolmannen luvun kuudes"},
            },
        )

        result = lower_xml_reference_for_proposals(xml)

        assert result.op_for(
            legal_address_for("123/2020", "5", chapter_label="2")
        ) is None
        assert result.op_for(
            legal_address_for("123/2020", "6", chapter_label="3")
        ) is None
        assert any(
            row.code == "unclaimed_section" and row.detail == "5"
            for row in result.residuals
        )
        unsupported = [
            row.detail
            for row in result.residuals
            if row.code == "unsupported_target_granularity"
        ]
        assert any(
            detail.startswith("replace target kind chapter_heading:")
            for detail in unsupported
        )
        assert any(
            detail.startswith("insert target kind new_chapter:")
            for detail in unsupported
        )
        assert any(detail.startswith("insert chapter 3:") for detail in unsupported)

    def test_whole_chapter_lists_claim_exact_structural_descendants(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            "2 ja 3 luku sekä lisätään uusi 4 luku seuraavasti:"
        )
        xml = _modern_chaptered_xml(
            clause,
            {
                "2": {"5": f"5 {_SEC} toinen"},
                "3": {"6": f"6 {_SEC} kolmas"},
                "4": {"7": f"7 {_SEC} neljäs"},
            },
        )

        result = lower_xml_reference_for_proposals(xml)

        assert result.ops == ()
        unsupported = [
            row.detail
            for row in result.residuals
            if row.code == "unsupported_target_granularity"
        ]
        for prefix in (
            "replace chapter 2:",
            "replace chapter 3:",
            "insert chapter 4:",
            "insert target kind new_chapter:",
        ):
            assert any(detail.startswith(prefix) for detail in unsupported)
        assert {
            row.detail for row in result.residuals if row.code == "unclaimed_section"
        } == {"5", "6", "7"}

    def test_chapter_receives_implicit_new_section_range(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti lisätään testilain (123/2020) "
            "3 lukuun uusi 4 a–4 c seuraavasti:"
        )
        xml = _modern_chaptered_xml(
            clause,
            {
                "3": {
                    "4a": f"4 a {_SEC} a",
                    "4b": f"4 b {_SEC} b",
                    "4c": f"4 c {_SEC} c",
                },
            },
        )

        result = lower_xml_reference_for_proposals(xml)

        assert result.residuals == ()
        assert {
            (operation.action, operation.target.path[-1][1])
            for operation in result.ops
        } == {
            ("insert", "4a"),
            ("insert", "4b"),
            ("insert", "4c"),
        }

    def test_replace_history_labels_do_not_become_new_targets(self) -> None:
        clause = (
            "Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) "
            f"1 luvun 5 {_SEC}, sellaisena kuin se on laissa 456/2021, "
            f"2 luvun 6 {_SEC}, ja lisätään 3 lukuun uusi 7 {_SEC} seuraavasti:"
        )
        xml = _modern_chaptered_xml(
            clause,
            {
                "1": {"5": f"5 {_SEC} viides"},
                "2": {"6": f"6 {_SEC} kuudes"},
                "3": {"7": f"7 {_SEC} seitsemäs"},
            },
        )

        result = lower_xml_reference_for_proposals(xml)

        assert result.op_for(
            legal_address_for("123/2020", "5", chapter_label="1")
        ) is not None
        assert result.op_for(
            legal_address_for("123/2020", "6", chapter_label="2")
        ) is None
        inserted = result.op_for(
            legal_address_for("123/2020", "7", chapter_label="3")
        )
        assert inserted is not None and inserted.action == "insert"
        assert any(
            row.code == "unclaimed_section" and row.detail == "6"
            for row in result.residuals
        )


@pytest.mark.parametrize(
    ("he_number", "required_detail"),
    (
        (13, "insert target kind new_chapter:"),
        (60, "repeal 32 § host:"),
        (97, "wrapper section contains an unresolved commencement placeholder:"),
        (100, "insert target kind appendix:"),
        (104, "replace target kind statute_title:"),
    ),
)
def test_real_he_candidate_frontier_is_fail_closed(
    he_number: int, required_detail: str
) -> None:
    source = gzip.decompress(
        (
            _REAL_RESIDUAL_FIXTURES / f"he_{he_number}_2023_source.xml.gz"
        ).read_bytes()
    )

    result = lower_xml_reference_for_proposals(source)

    assert result.residuals
    assert any(row.detail.startswith(required_detail) for row in result.residuals)


class TestMultiVerbPromotionMutations:
    """A mis-association MUST NOT silently promote: the op tuple (action) still has to agree with the
    INDEPENDENT source read, so a wrong-verb association degrades to a typed disagreement / path-
    unavailable, never a false ReferenceExact."""

    _B5 = "Viidennen pykaelan uusi teksti riittaevaen pitkaenae vertailua varten"
    _B6 = "Kuudennen pykaelan uusi sisaeltoe riittaevaen pitkaenae vertailua varten"

    @classmethod
    def _xml(cls) -> bytes:
        clause = (
            f"Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} "
            f"ja lisätään testilakiin uusi 6 {_SEC} seuraavasti:"
        )
        return _modern_xml(
            clause,
            bodies={"5": f"5 {_SEC} {cls._B5}", "6": f"6 {_SEC} {cls._B6}"},
        )

    def test_each_span_promotes_under_its_own_verb(self) -> None:
        assert isinstance(
            independent_promotion(self._xml(), "replace", "123/2020/5", self._B5, source_lowering_id=_SRC_PARSER),
            ReferenceExact,
        )
        assert isinstance(
            independent_promotion(self._xml(), "insert", "123/2020/6", self._B6, source_lowering_id=_SRC_PARSER),
            ReferenceExact,
        )

    def test_swapped_verb_on_insert_target_never_promotes(self) -> None:
        # MUTATION: claim §6 (independently an INSERT) is a REPLACE with the same body. The action
        # disagreement is surfaced — NEVER a ReferenceExact minted off a mis-associated verb.
        d = independent_promotion(
            self._xml(), "replace", "123/2020/6", self._B6, source_lowering_id=_SRC_PARSER
        )
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.INDEPENDENT_APPLY_DISAGREEMENT

    def test_swapped_verb_on_replace_target_never_promotes(self) -> None:
        # MUTATION (mirror): claim §5 (independently a REPLACE) is an INSERT. Action disagreement.
        d = independent_promotion(
            self._xml(), "insert", "123/2020/5", self._B5, source_lowering_id=_SRC_PARSER
        )
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.INDEPENDENT_APPLY_DISAGREEMENT

    def test_ambiguous_section_is_never_promoted(self) -> None:
        # A §5 claimed by BOTH a replace and an insert span is an ambiguous residual → NO independent
        # op → a source claim on §5 (either verb) fail-closes to path-unavailable, never a promotion.
        clause = (
            f"Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} "
            f"ja lisätään 5 {_SEC}:ään uusi 4 momentti seuraavasti:"
        )
        xml = _modern_xml(clause, bodies={"5": f"5 {_SEC} {self._B5}"})
        d = independent_promotion(
            xml, "replace", "123/2020/5", self._B5, source_lowering_id=_SRC_PARSER
        )
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE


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

    def test_candidate_lowering_result_cannot_enter_proof_promotion(self) -> None:
        xml = _replace_xml()
        candidate = lower_xml_reference_for_proposals(xml)

        disposition = independent_promotion(
            xml,
            "replace",
            "123/2020/5",
            _BODY5,
            source_lowering_id=_SRC_PARSER,
            lowering_result=candidate,
        )

        assert isinstance(disposition, Unresolved)
        assert disposition.reason is UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE

    def test_result_operation_identity_mismatch_cannot_enter_promotion(self) -> None:
        xml = _replace_xml()
        proof = lower_xml_reference_independently(xml)
        forged = LoweringResult(
            proof.ops,
            proof.residuals,
            CANDIDATE_LOWERING_ID,
        )

        disposition = independent_promotion(
            xml,
            "replace",
            "123/2020/5",
            _BODY5,
            source_lowering_id=_SRC_PARSER,
            lowering_result=forged,
        )

        assert isinstance(disposition, Unresolved)
        assert disposition.reason is UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE

    def test_operation_identity_mismatch_cannot_enter_promotion(self) -> None:
        xml = _replace_xml()
        proof = lower_xml_reference_independently(xml)
        forged = LoweringResult(
            tuple(
                replace(operation, lowering_id=CANDIDATE_LOWERING_ID)
                for operation in proof.ops
            ),
            proof.residuals,
            LOWERING_ID,
        )

        disposition = independent_promotion(
            xml,
            "replace",
            "123/2020/5",
            _BODY5,
            source_lowering_id=_SRC_PARSER,
            lowering_result=forged,
        )

        assert isinstance(disposition, Unresolved)
        assert disposition.reason is UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE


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

    def test_multi_verb_reference_lowers_the_governed_span(self) -> None:
        # Task #40: a coordinated multi-verb clause is SEGMENTED into verb-governed spans and each
        # span lowered independently. The ``muutetaan`` span governs §5 (its wrapper body is present),
        # so the source's matching replace §5 now PROMOTES — no longer withheld as a whole-bill mixed
        # residual. The ``lisätään`` §7 span has no wrapper body → span_target_unresolved, so a source
        # insert §7 stays path-unavailable (proven in the multi-verb test class below).
        clause = (
            f"Eduskunnan päätöksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} "
            f"ja lisätään uusi 7 {_SEC} seuraavasti:"
        )
        xml = _modern_xml(clause, bodies={"5": f"5 {_SEC} {_BODY5}"})
        d = independent_promotion(
            xml, "replace", "123/2020/5", _BODY5, source_lowering_id=_SRC_PARSER
        )
        assert isinstance(d, ReferenceExact)
        assert d.reference_id == "123/2020/5"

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
# THE INDEPENDENCE FIREWALL (reliance-critical): the AKN lowerer must NOT import #
# he_branch_parser or the shared fi_he_ir_compare op-lowering symbols.           #
# --------------------------------------------------------------------------- #


class TestIndependenceImportFirewall:
    """A reviewer WILL grep for a firewall breach. This makes it an executable, AST-level gate: the
    independent lowerer derives its ops from the AKN/XML structure + its OWN regexes, so importing
    the shared clause parser or the shared action/target-normalization helpers — which would collapse
    the two paths into one — must FAIL the build.
    """

    @staticmethod
    def _module_source() -> str:
        import inspect

        import lawvm.finland.he_independent_lowering as mod

        return inspect.getsource(mod)

    @staticmethod
    def _imported_names() -> set[str]:
        import ast

        tree = ast.parse(TestIndependenceImportFirewall._module_source())
        names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    names.add(alias.name)
            elif isinstance(node, ast.ImportFrom):
                mod_name = node.module or ""
                names.add(mod_name)
                for alias in node.names:
                    names.add(f"{mod_name}.{alias.name}")
        return names

    def test_never_imports_he_branch_parser(self) -> None:
        assert not any("he_branch_parser" in n for n in self._imported_names()), (
            "INDEPENDENCE FIREWALL BREACH: the AKN lowerer imported he_branch_parser — that "
            "collapses the two independent paths into one."
        )

    def test_never_imports_shared_op_lowering_symbols(self) -> None:
        # The shared action/target normalization in fi_he_ir_compare must NOT be imported: writing an
        # INDEPENDENT helper here is required instead (module docstring's INDEPENDENCE DISCIPLINE).
        forbidden = {
            "flatten_branch_ops",
            "partition_branch_ops",
            "operation_locus_key",
            "operation_locus_family",
            "_canon_ordinal_homograph_key",
            "_parse_one_clause",
        }
        imported = self._imported_names()
        offenders = {n for n in imported if n.rsplit(".", 1)[-1] in forbidden}
        assert not offenders, f"INDEPENDENCE FIREWALL BREACH: shared op-lowering imported: {offenders}"
        # fi_he_ir_compare itself is not imported at all (FOLD_SET_FINGERPRINT is recomputed locally
        # to avoid a circular import AND to keep the paths disjoint).
        assert not any(
            n == "lawvm.tools.fi_he_ir_compare" or n.startswith("lawvm.tools.fi_he_ir_compare.")
            for n in imported
        )

    def test_behavior_version_id_reflects_the_chapter_aware_grammar(self) -> None:
        assert LOWERING_ID == "lawvm.finland.he_independent_lowering.akn_structural@b3"
        assert CANDIDATE_LOWERING_ID == (
            "lawvm.finland.he_independent_lowering.akn_structural@b5"
        )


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
