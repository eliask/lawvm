"""Starter-shard tests for the U.S. federal amendatory lowering surface.

Covers: prose/href USC target-address parsing under the PINNED convention; the
strike/insert -> TEXT_REPLACE lowering on real Title-11 fixtures; the each-place
occurrence flag; the grounded named-act -> Table III target lane plus its typed
unresolved holdout; and the window scan over a tmp farchive built from fixtures
(no network).
"""

import os
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from lawvm.us_federal import amendatory as us_amendatory
from lawvm.core.ir import LegalAddress, TextPatchSpec, TextSelector
from lawvm.core.branch_authority import COMMENCED_STATUS, PENDING_CONDITION_STATUS
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.us_federal.amendatory import (
    CHAPTER_ANALYSIS_STRIKE_FINDING_RULE_ID,
    CHAPTER_ANALYSIS_INSERT_FINDING_RULE_ID,
    CHAPTER_ANALYSIS_REDESIGNATE_FINDING_RULE_ID,
    UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID,
    CHAPTER_TABLE_INSERT_FINDING_RULE_ID,
    ADD_AT_END_MISSING_PAYLOAD_FINDING_RULE_ID,
    COMPOUND_STRIKE_INSERT_FINDING_RULE_ID,
    CROSS_ACT_EFFECTIVE_DATE_RESOLUTION_FINDING_RULE_ID,
    APPLICABILITY_AT_ENACTMENT_RULE_ID,
    CONDITIONAL_NO_FORCE_EFFECT_SCOPE_RULE_ID,
    RULE_SIBLING_SUBSECTION_EFFECTIVE_SCOPE,
    RULE_APPLICATION_BEGINNING_SCOPE,
    RULE_EFFECTIVE_AS_OF_AFTER_ENACTMENT,
    RULE_CODIFICATION_TEXT_FROM_UNDERLYING_ACT,
    CODIFICATION_TEXT_FROM_UNDERLYING_ACT_UNAVAILABLE_FINDING_RULE_ID,
    USCodificationBodyPayload,
    build_codification_body_payload,
    extract_codification_text_references,
    LOCAL_EFFECTIVE_DATE_REFERENCE_RULE_ID,
    CONTEXTUAL_STRIKE_INSERT_UNPARSED_FINDING_RULE_ID,
    CONTEXTUAL_STRIKE_UNPARSED_FINDING_RULE_ID,
    RULE_COMPOUND_GROUP_ATOMIC,
    DEFERRED_AMEND_TO_READ_FINDING_RULE_ID,
    EACH_PLACE_APPLIES_RULE_ID,
    EXPLICIT_TEXT_OCCURRENCE_PROVENANCE,
    DESIGNATION_STRIKE_FINDING_RULE_ID,
    HEADING_STRIKE_FINDING_RULE_ID,
    HEADING_REPLACE_FINDING_RULE_ID,
    HEADING_INSERT_FINDING_RULE_ID,
    HEADING_CAPITALIZATION_FINDING_RULE_ID,
    HEADING_BODY_DUPLICATE_ANCHOR_OCCURRENCE_PROVENANCE,
    RULE_PARAGRAPH_BODY_ANCHOR_OCCURRENCE,
    INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID,
    END_PUNCT_INSERT_NO_QUOTED_CAPTURE_FINDING_RULE_ID,
    UNRECOGNIZED_AMENDATORY_FORM_FINDING_RULE_ID,
    INSERT_AFTER_TABLE_OF_SECTIONS_MISSING_CATCHLINE_FINDING_RULE_ID,
    DASHED_SECTION_INSERT_FINDING_RULE_ID,
    NON_TITLE_TARGET_RULE_ID,
    RULE_ADD_AT_END,
    RULE_ADD_AT_END_PUNCT,
    RULE_ADD_AT_END_NEW_SECTIONS,
    OPERATION_ID_COLLISION_WITNESS_RULE_ID,
    RULE_AMEND_AS_FOLLOWS,
    RULE_AMEND_TO_READ,
    RULE_AMEND_TO_READ_SOURCE_CATCHLINE,
    RULE_AMEND_TO_READ_QUOTED_TARGET_PREFIX,
    RULE_AMEND_TO_READ_TYPED_CHILD_SCOPE,
    RULE_FLAT_SECTION_PARAGRAPH_AMEND_TO_READ,
    RULE_TECHNICAL_AMENDMENT_OVERRIDE,
    TECHNICAL_AMENDMENT_UNRESOLVED_FINDING_RULE_ID,
    RULE_ACT_SECTION_REFERENCE_MAPPING,
    RULE_CROSS_ACT_EFFECTIVE_DATE_RESOLVED,
    RULE_EXPLICIT_SUBUNIT_SCOPE,
    RULE_ROMAN_SUBUNIT_EXPLICIT_SCOPE,
    RULE_SENTENCE_PARENT_SCOPE,
    RULE_EXPLICIT_TEXT_OCCURRENCE,
    RULE_FOLLOWING_SECTION_LIST,
    RULE_RELATIVE_PLURAL_SECTION_TARGET,
    RULE_RELATIVE_SIBLING_TITLE_SCOPE,
    RULE_RELATIVE_CONTAINER_TITLE_SCOPE,
    RULE_REPEAL_SECTION_NUMBER,
    RULE_EXPLICIT_SUBUNIT_TARGET_LIST,
    RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING,
    PRIOR_SIBLING_TARGET_AMBIGUOUS_FINDING_RULE_ID,
    RULE_INSERT_AFTER,
    RULE_INSERT_AFTER_QUOTED_CONTENT,
    RULE_INSERT_AFTER_UNQUOTED_ANCHOR,
    RULE_INSERT_BEFORE_UNQUOTED_ITEM_ANCHOR,
    RULE_INSERT_BEFORE,
    RULE_INSERT_BEFORE_QUOTED_CONTENT,
    RULE_INSERT_END_PUNCT,
    RULE_INSERT_NODE_AFTER,
    RULE_INSERT_NODE_AFTER_SUCH,
    RULE_INSERT_NODE_AFTER_CONSISTING,
    RULE_INSERT_AFTER_UNQUOTED_ITEM_ANCHOR,
    RULE_ITEM_RELATING_DETERMINER_NORMALIZED,
    RULE_INSERT_AFTER_QUOTED_ITEM_ANCHOR,
    RULE_INSERT_AFTER_QUOTED_ANCHOR,
    RULE_TARGET_TITLE_SCOPE_INSERT_NODE_AFTER,
    RULE_INSERT_AT_END_SUBUNIT,
    RULE_INSERT_AT_END_NEW_SUBUNIT,
    RULE_INSERT_NODE_EXPLICIT_SUBUNIT_SCOPE,
    RULE_INSERT_NODE_BEFORE,
    RULE_INSERT_NODE_BEFORE_PREFIX,
    RULE_INSERT_END_PUNCT_PREFIX,
    RULE_INSERT_END_PUNCT_STRUCTURAL,
    RULE_INSERT_REDESIGNATE_COMPOUND,
    RULE_INSERT_AFTER_TABLE_OF_SECTIONS,
    RULE_INSERT_NESTED_SECTION_AFTER_HOST,
    RULE_INSERT_PUNCT_WORD_ANCHOR,
    RULE_COMPOUND_PUNCTUATION_INSERT,
    COMPOUND_PUNCTUATION_INSERT_FINDING_RULE_ID,
    SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID,
    FLUSH_SENTENCE_FINDING_RULE_ID,
    FLUSH_MATTER_FINDING_RULE_ID,
    TERMINAL_PUNCTUATION_STRIKE_FINDING_RULE_ID,
    POSITIONAL_WORD_STRIKE_FINDING_RULE_ID,
    SENTENCE_REDESIGNATE_FINDING_RULE_ID,
    STRIKE_AFTER_PUNCTUATION_TAIL_FINDING_RULE_ID,
    SUBCHAPTER_INSERT_FINDING_RULE_ID,
    SUBPART_INSERT_FINDING_RULE_ID,
    SUBSECTION_RANGE_INSERT_FINDING_RULE_ID,
    NEW_SECTION_INSERT_FINDING_RULE_ID,
    NESTED_SECTION_INSERT_FINDING_RULE_ID,
    DESIGNATION_ANCHOR_INSERT_FINDING_RULE_ID,
    RULE_REDESIGNATE_PAIRS,
    RULE_REDESIGNATE_EXPLICIT_PARENT_CONTEXT,
    RULE_REDESIGNATE_OPERAND_DESCRIPTOR,
    RULE_REDESIGNATE_COMPOUND_CHAIN,
    RULE_REDESIGNATE_NESTED_COMPOUND,
    RULE_REDESIGNATE_INSERT_COMPOUND,
    RULE_REDESIGNATE_PAIRED_PARENT_CONTEXT,
    RULE_REDESIGNATE_EACH_PARENT_CONTEXT,
    RULE_REDESIGNATE_RANGE,
    RULE_REDESIGNATE_RANGE_THOUGH,
    RULE_REDESIGNATE_RANGE_COMMA,
    RULE_REDESIGNATE_BARE_ADDED_BY,
    RULE_REDESIGNATE_RANGE_CROSS_KIND,
    RULE_REDESIGNATE_RANGE_ROMAN,
    RULE_REDESIGNATE_MIXED_LIST,
    RULE_REDESIGNATE_ORDINAL_DROPPED,
    RULE_REDESIGNATE_MULTI_KIND_PAIRS,
    RULE_REDESIGNATE_COMPOUND_HELD_OUT,
    RULE_REDESIGNATE_ORDERING_HELD_OUT,
    RULE_REDESIGNATE_TABLE,
    RULE_REDESIGNATE_SECTION,
    RULE_REDESIGNATE_CHAPTER,
    RULE_REDESIGNATE_SUBCHAPTER,
    RULE_REDESIGNATE_SUCH,
    RULE_RECONSTITUTED_TARGET_LABEL,
    RULE_STRIKE_INSERT,
    RULE_STRIKE_INSERT_STRUCTURAL_COMPOUND,
    RULE_STRIKE,
    RULE_STRIKE_INSERT_UNQUOTED_REFERENCE,
    RULE_STRIKE_INSERT_UNQUOTED_SECTION_LIST,
    RULE_STRIKE_UNQUOTED_ITEM_ANCHOR,
    RULE_STRIKE_INSERT_CONTEXTUAL,
    RULE_STRIKE_CONTEXTUAL,
    RULE_STRIKE_DUPLICATE_PUNCT,
    RULE_STRIKE_SECOND_PERIOD_AT_END,
    RULE_STRIKE_INSERT_END_PUNCT,
    RULE_STRIKE_INSERT_PUNCT_WORD,
    RULE_STRIKE_PUNCT_AFTER_DASH,
    RULE_STRIKE_PUNCT_AFTER_QUOTED,
    RULE_STRIKE_PUNCT_WORD_ANCHOR,
    STRIKE_SECOND_PERIOD_AT_END_UNRECOGNIZED_FINDING_RULE_ID,
    STRIKE_PUNCT_WORD_ANCHOR_COMPOUND_FINDING_RULE_ID,
    RULE_STRIKE_INSERT_TAIL,
    RULE_STRIKE_INSERT_TAIL_SUBSECTION_END_PAYLOAD,
    RULE_STRIKE_INSERT_TAIL_SUBSECTION_END_QUOTED,
    RULE_STRIKE_INSERT_TAIL_PUNCT_WORD,
    RULE_STRIKE_INSERT_THROUGH_TAIL,
    RULE_STRIKE_INSERT_THROUGH_TAIL_DUPLICATE_FOR_THE,
    RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT,
    RULE_STRIKE_INSERT_THROUGH_TAIL_PAYLOAD,
    RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END,
    RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END_MULTI_CHILD,
    RULE_STRIKE_QUOTED_AT_END,
    RULE_STRIKE_QUOTED_AT_END_SUBUNIT,
    RULE_STRIKE_UNIT,
    RULE_STRIKE_UNIT_ORDINAL_DROPPED,
    RULE_STRIKE_UNIT_LIST,
    RULE_STRIKE_UNIT_EXPLICIT_PARENT_CONTEXT,
    RULE_STRIKE_INSERT_UNIT_RANGE,
    RULE_STRIKE_INSERT_UNIT_RANGE_PARTIAL_PAYLOAD,
    RULE_STRIKE_INSERT_UNIT_LIST,
    RULE_STRIKE_INSERT_UNIT_LIST_PARTIAL_PAYLOAD,
    RULE_STRIKE_UNIT_RANGE,
    RULE_STRIKE_UNIT_RANGE_THOUGH,
    RULE_STRIKE_UNIT_MIXED_RANGE_LIST,
    STRIKE_INSERT_UNIT_RANGE_PAYLOAD_FINDING_RULE_ID,
    STRIKE_INSERT_UNIT_LIST_PAYLOAD_FINDING_RULE_ID,
    RULE_STRIKE_COMPOUND_HELD_OUT,
    RULE_STRIKE_REDESIGNATE_COMPOUND,
    RULE_REDESIGNATE_STRIKE_INSERT_COMPOUND,
    SECTION_NUMBER_STRIKE_FINDING_RULE_ID,
    SENTENCE_STRIKE_FINDING_RULE_ID,
    STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID,
    STRIKE_INSERT_UNQUOTED_REFERENCE_UNPARSED_FINDING_RULE_ID,
    STRIKE_INSERT_UNQUOTED_SECTION_LIST_UNPARSED_FINDING_RULE_ID,
    STRIKE_QUOTED_AT_END_SUBUNIT_UNPARSED_FINDING_RULE_ID,
    STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID,
    TAIL_STRIKE_FINDING_RULE_ID,
    TAIL_STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID,
    NAMED_ACT_TARGET_UNRESOLVED_FINDING_RULE_ID,
    NAMED_ACT_SUBUNIT_SCOPE_UNPROVEN_FINDING_RULE_ID,
    TARGET_UNRESOLVED_FINDING_RULE_ID,
    UNDESIGNATED_PARAGRAPH_OCCURRENCE_PROVENANCE,
    UNLOWERED_FINDING_RULE_ID,
    _first_usc_ref,
    _join_insert_after,
    _join_insert_before,
    _parse_embedded_strike_target_list,
    _payload_opens_new_section,
    _resolve_target,
    _shallow_text,
    cross_act_effective_date_references,
    lower_plaw_amendatory,
    parse_relative_usc_target,
    parse_usc_target_href,
    parse_usc_target_phrase,
    TARGET_TITLE_FROM_SECTION_CLASSIFICATION,
    TARGET_TITLE_FROM_PLAW_METADATA,
    PLAW_METADATA_SCOPE_CONFLICT_RULE_ID,
)
from lawvm.us_federal.dry_run import (
    USDryRunRefusal,
    US_DRY_RUN_REFUSED_APPEND_SELECTOR_RULE_ID,
    _materialize_one,
)
from lawvm.us_federal.act_name_registry import PopularNameRegistry
from lawvm.us_federal.import_table3 import Table3Record
from lawvm.us_federal.source_tree import (
    UscSection,
    UscStatutoryParagraph,
    synthetic_usc_section,
    usc_section_address,
)
from lawvm.us_federal.table3 import Table3Resolver

_USLM_NS = "http://schemas.gpo.gov/xml/uslm"

def _synthetic_plaw_with_title(title_text: str, section_body: str) -> bytes:
    """Wrap a section body with a dc:title naming a USC title."""
    dc_ns = "http://purl.org/dc/elements/1.1/"
    return (
        f'<lawDoc xmlns="{_USLM_NS}" xmlns:dc="{dc_ns}">'
        "<meta><congress>116</congress><docNumber>900</docNumber>"
        "<approvedDate>2020-01-01</approvedDate>"
        f"<dc:title>{title_text}</dc:title></meta>"
        f"<main>{section_body}</main></lawDoc>"
    ).encode()


def _synthetic_plaw(section_body: str) -> bytes:
    """Wrap one amendatory <section> body into a minimal lowerable USLM lawDoc."""
    return (
        f'<lawDoc xmlns="{_USLM_NS}">'
        "<meta><congress>116</congress><docNumber>900</docNumber>"
        "<approvedDate>2020-01-01</approvedDate></meta>"
        f"<main>{section_body}</main></lawDoc>"
    ).encode()


def _technical_override_section(*, second_label: str = "2") -> str:
    return (
        '<section identifier="/us/pl/116/900/s1">'
        '<num value="1">SEC. 1. </num><content>'
        '<amendingAction type="amend">Section 1079(a) is amended to read as '
        'follows:</amendingAction>'
        '<quotedContent><subsection><num value="a">“(a) </num>'
        '<heading>Annual Report.</heading>'
        '<chapeau>Section 2374a of title 10, United States Code, is amended—'
        '<ref href="/us/usc/t10/s2374a">Section 2374a of title 10, United States '
        'Code</ref></chapeau>'
        '<paragraph><num value="1">“(1) </num><content>by striking subsection '
        '(f); and</content></paragraph>'
        f'<paragraph><num value="{second_label}">“({second_label}) </num>'
        '<content>by redesignating subsection (g) as subsection (f).</content>'
        '</paragraph></subsection></quotedContent>.</content></section>'
    )


def test_technical_amendment_override_lowers_typed_replacement_pair() -> None:
    report = lower_plaw_amendatory(
        _synthetic_plaw(_technical_override_section()),
        statute_id="PL 114-328",
        enacted="2016-12-23",
        proof_title="10",
    )

    assert len(report.technical_overrides) == 1
    override = report.technical_overrides[0]
    assert override.rule_id == RULE_TECHNICAL_AMENDMENT_OVERRIDE
    assert override.superseded_instruction_prefix == "/s1079/a/"
    assert override.target == LegalAddress(
        path=(("title", "10"), ("section", "2374a"))
    )
    assert report.operations() == ()
    instruction = report.instructions[0]
    assert instruction.instruction_status.value == "needs_review"
    assert instruction.witness_rule_id == RULE_TECHNICAL_AMENDMENT_OVERRIDE
    assert instruction.finding is None
    assert [operation.action for operation in override.replacement_operations] == [
        StructuralAction.REPEAL,
        StructuralAction.RENUMBER,
    ]
    repeal, renumber = override.replacement_operations
    assert repeal.target == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2374a"),
            ("subsection", "f"),
        )
    )
    assert renumber.target == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2374a"),
            ("subsection", "g"),
        )
    )
    assert renumber.destination == repeal.target
    assert report.coverage()["technical_overrides_total"] == 1


def test_technical_amendment_override_malformed_payload_is_typed_residual() -> None:
    report = lower_plaw_amendatory(
        _synthetic_plaw(_technical_override_section(second_label="3")),
        statute_id="PL 114-328",
        enacted="2016-12-23",
        proof_title="10",
    )

    assert report.technical_overrides == ()
    instruction = report.instructions[0]
    assert instruction.operation is None
    assert instruction.instruction_status.value == "unsupported"
    assert instruction.witness_rule_id == TECHNICAL_AMENDMENT_UNRESOLVED_FINDING_RULE_ID
    assert instruction.finding is not None
    assert instruction.finding.rule_id == TECHNICAL_AMENDMENT_UNRESOLVED_FINDING_RULE_ID
    assert instruction.raw_text
    assert any(
        finding.rule_id == TECHNICAL_AMENDMENT_UNRESOLVED_FINDING_RULE_ID
        for finding in report.findings
    )


def test_amendatory_xml_boundary_does_not_expand_entities_into_statute_identity():
    """The production lowerer must not let an XML entity become source metadata.

    This drives the actual ``lower_plaw_amendatory`` path rather than testing the
    shared parser in isolation.  With the old stdlib parser, ``&leaked;`` became
    ``LEAK`` and changed the derived Public Law id; the hardened source waist
    leaves the unresolved entity outside the projected semantic tree.
    """
    data = (
        f'<!DOCTYPE lawDoc [<!ENTITY leaked "LEAK">]>'
        f'<lawDoc xmlns="{_USLM_NS}">'
        "<meta><congress>&leaked;</congress><docNumber>900</docNumber>"
        "<approvedDate>2020-01-01</approvedDate></meta><main /></lawDoc>"
    ).encode()

    report = lower_plaw_amendatory(data)

    assert report.statute_id == "PL ?-?"
    assert "LEAK" not in repr(report)
    root = us_amendatory._parse_uslm_xml(data)
    assert root.findtext(".//u:meta/u:congress", namespaces={"u": _USLM_NS}) == ""


def test_amendatory_xml_boundary_preserves_fail_loud_parse_errors():
    """Malformed Public Law XML remains a typed parse failure at the boundary."""
    with pytest.raises(ET.ParseError):
        lower_plaw_amendatory(f'<lawDoc xmlns="{_USLM_NS}">'.encode())


def test_itertext_cache_is_flag_sensitive_and_compile_scoped() -> None:
    """Pure source-text memoization preserves both pruning modes and does not leak."""
    root = ET.fromstring(
        "<quotedContent><content>head<sidenote>Evaluation.</sidenote></content>tail"
        "</quotedContent>"
    )
    assert us_amendatory._US_ITER_TEXT_CACHE_CTX.get() is None
    token = us_amendatory._US_ITER_TEXT_CACHE_CTX.set({})
    try:
        plain = us_amendatory._itertext_excluding_sidenotes(root)
        assert plain == "headEvaluation.tail"
        assert us_amendatory._itertext_excluding_sidenotes(root) == plain
        cache = us_amendatory._US_ITER_TEXT_CACHE_CTX.get()
        assert cache is not None
        assert len(cache) == 1

        pruned = us_amendatory._itertext_excluding_sidenotes(
            root, prune_unclassified_sidenotes=True
        )
        assert pruned == "headtail"
        assert len(cache) == 2
        assert us_amendatory._itertext_excluding_sidenotes(
            root, prune_unclassified_sidenotes=True
        ) == pruned
    finally:
        us_amendatory._US_ITER_TEXT_CACHE_CTX.reset(token)
    assert us_amendatory._US_ITER_TEXT_CACHE_CTX.get() is None


def test_lowerer_resets_itertext_cache_after_compile() -> None:
    """The production lowerer owns and evicts the per-source text cache."""
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s1">Section 1 of title 10, United States Code'
        '</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="strike">striking</amendingAction> "old".</content>'
        "</section>"
    )
    lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    assert us_amendatory._US_ITER_TEXT_CACHE_CTX.get() is None


def test_first_usc_ref_cache_is_exclusion_sensitive() -> None:
    """The source-only ref memo cannot reuse a result across excluded subtrees."""
    root = ET.fromstring(
        '<section><ref href="/us/usc/t10/s1">Section 1 of title 10</ref>'
        '<paragraph><ref href="/us/usc/t10/s2">Section 2 of title 10</ref>'
        "</paragraph></section>"
    )
    excluded = next(iter(root))
    assert us_amendatory._US_FIRST_USC_REF_CACHE_CTX.get() is None
    token = us_amendatory._US_FIRST_USC_REF_CACHE_CTX.set({})
    try:
        assert us_amendatory._first_usc_ref(root) == (
            "Section 1 of title 10",
            "/us/usc/t10/s1",
        )
        assert us_amendatory._first_usc_ref(root, exclude=excluded) == (
            "Section 2 of title 10",
            "/us/usc/t10/s2",
        )
        cache = us_amendatory._US_FIRST_USC_REF_CACHE_CTX.get()
        assert cache is not None
        assert len(cache) == 2
    finally:
        us_amendatory._US_FIRST_USC_REF_CACHE_CTX.reset(token)


def test_lowerer_resets_first_usc_ref_cache_after_compile() -> None:
    """The first-ref memo is evicted at the same source-root boundary as text caches."""
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s1">Section 1 of title 10, United States Code'
        '</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="strike">striking</amendingAction> "old".</content>'
        "</section>"
    )
    lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    assert us_amendatory._US_FIRST_USC_REF_CACHE_CTX.get() is None


def _canonical_archive_available() -> bool:
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if not root:
        return False
    return (Path(root) / "data" / "us_federal.farchive").exists()


from lawvm.us_federal.effect_candidates import (
    SOURCE_UNAVAILABLE_RULE_ID,
    USCandidateSourceStatus,
    USLawCandidateRow,
    USTitleEffectCandidateReport,
    scan_title_effect_candidates,
)
from lawvm.us_federal.sources import (
    PlawMemberIdentity,
    open_us_federal_farchive,
    plaw_locator,
)

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "us_federal"


def _read(name: str) -> bytes:
    return (FIXTURE_DIR / name).read_bytes()


# ---------------------------------------------------------------------------
# Target address parsing (pinned USC convention)
# ---------------------------------------------------------------------------


def test_prose_target_phrase_pinned_address():
    addr = parse_usc_target_phrase("Section 362(c)(1) of title 11, United States Code")
    assert addr == LegalAddress(path=(("title", "11"), ("section", "362"), ("subsection", "c"), ("paragraph", "1")))


def test_prose_target_phrase_lowercase_and_no_us_code_suffix():
    addr = parse_usc_target_phrase("section 1325(b)(4) of title 11")
    assert addr == LegalAddress(path=(("title", "11"), ("section", "1325"), ("subsection", "b"), ("paragraph", "4")))


def test_prose_target_phrase_named_act_is_not_a_usc_target():
    # "Section 4(b) of the National Guard ... Act of 2008" has no "of title N".
    assert parse_usc_target_phrase("Section 4(b) of the National Guard and Reservists Debt Relief Act of 2008") is None


def test_href_target_parsing_drops_note_facet():
    # "(10A)" is a digit-led definitional label -> paragraph level in USC §101.
    assert parse_usc_target_href("/us/usc/t11/s101/10A") == LegalAddress(
        path=(("title", "11"), ("section", "101"), ("paragraph", "10A"))
    )
    assert parse_usc_target_href("/us/usc/t11/s362/c/1") == LegalAddress(
        path=(("title", "11"), ("section", "362"), ("subsection", "c"), ("paragraph", "1"))
    )


def test_href_full_ladder_chain_is_not_truncated():
    # 18:2261A repro: /s2261A/b/1/A/ii must keep EVERY rung of the descent — the
    # leaf clause (ii) hangs under subparagraph (A) under paragraph (1) under
    # subsection (b), never a bare ``clause:ii`` with the ancestors dropped.
    assert parse_usc_target_href("/us/usc/t18/s2261A/b/1/A/ii") == LegalAddress(
        path=(
            ("title", "18"),
            ("section", "2261A"),
            ("subsection", "b"),
            ("paragraph", "1"),
            ("subparagraph", "A"),
            ("clause", "ii"),
        )
    )


def test_href_leading_roman_letter_is_a_subsection_not_a_clause():
    # 18:983 repro: a leading single roman-ambiguous letter ``/s983/i`` is the
    # SUBSECTION (i), and the chain stays in ladder order subsection→paragraph→
    # subparagraph (NOT the out-of-order clause:i/paragraph:2/subparagraph:D the
    # isolated-token typing produced).
    assert parse_usc_target_href("/us/usc/t18/s983/i/2/D") == LegalAddress(
        path=(
            ("title", "18"),
            ("section", "983"),
            ("subsection", "i"),
            ("paragraph", "2"),
            ("subparagraph", "D"),
        )
    )


def test_prose_leading_roman_letter_subsection_matches_href_typing():
    # The prose channel must type the leading "(i)" identically to the href, so a
    # path and the split node it locates against share one (kind,label) convention.
    assert parse_usc_target_phrase("section 983(i)(2)(D) of title 18") == LegalAddress(
        path=(
            ("title", "18"),
            ("section", "983"),
            ("subsection", "i"),
            ("paragraph", "2"),
            ("subparagraph", "D"),
        )
    )


def test_chain_typer_does_not_fabricate_a_level_not_present_in_the_href():
    # The chain has exactly the rungs the href names — no invented intervening
    # level. A two-segment href types to exactly two below-section segments.
    addr = parse_usc_target_href("/us/usc/t18/s2261A/b/1")
    assert addr is not None
    below = [seg for seg in addr.path if seg[0] not in ("title", "section")]
    assert below == [("subsection", "b"), ("paragraph", "1")]


# ---------------------------------------------------------------------------
# Non-positive-law title routing through the act-section→USC resolver
# ---------------------------------------------------------------------------


def test_nonpositive_target_resolves_via_act_section_resolver():
    # A non-positive title (15 Commerce): the enacted target names a free-standing
    # Act. The codified address stays on the classification witness and is not
    # the write address.
    from lawvm.us_federal.nonpositive import resolve_nonpositive_target

    phrase = "Section 5 of the Securities Act of 1933 (15 U.S.C. 77e)"
    href = "/us/usc/t15/s77e"
    address, status = _resolve_target(phrase, href)
    assert address is None
    assert status == "nonpositive_code_placement_withheld"
    witness = resolve_nonpositive_target(target_phrase=phrase, target_href=href)
    assert witness.address == LegalAddress(path=(("title", "15"), ("section", "77e")))


def test_nonpositive_note_only_target_is_held_out_never_guessed():
    # A non-positive target whose only codified channel is a ``note`` cross-ref is
    # an UNCODIFIED Statutes-at-Large note: it is held out (unresolved), never
    # guessed onto the codified section t7/s2011. The Prime Directive at the
    # lowering boundary.
    address, status = _resolve_target(
        "Section 702(a) of division N of the Consolidated Appropriations Act, 2021",
        "/us/usc/t7/s2011/note",
    )
    assert address is None
    assert status == "unresolved"


def test_nonpositive_irc_single_letter_subsection_typed_by_position():
    # IRC "(l)" is a SUBSECTION, not a roman-numeral clause "l". The witness
    # keeps that USC address; it is not the write target.
    from lawvm.us_federal.nonpositive import resolve_nonpositive_target

    phrase = "Section 461(l)(1) of the Internal Revenue Code of 1986 (26 U.S.C. 461(l)(1))"
    href = "/us/usc/t26/s461/l/1"
    address, status = _resolve_target(phrase, href)
    assert address is None
    assert status == "nonpositive_code_placement_withheld"
    witness = resolve_nonpositive_target(target_phrase=phrase, target_href=href)
    assert witness.address == LegalAddress(
        path=(
            ("title", "26"),
            ("section", "461"),
            ("subsection", "l"),
            ("paragraph", "1"),
        )
    )


def test_nonpositive_routing_does_not_consult_raw_text_paren_cross_ref():
    # A stray "(42 U.S.C. 4332)" cross-citation in the instruction BODY must never
    # hijack the target: only the unit's OWN phrase / href are consulted. With no
    # own codified channel the non-positive target stays unresolved.
    address, status = _resolve_target(
        "Chapter 1 of title 15, United States Code, is amended",
        "",
        raw_text="see section 102 (42 U.S.C. 4332) of this Act",
    )
    assert address is None
    assert status == "unresolved"


def test_positive_law_title_routing_is_unchanged():
    # A positive-law title (11) is NOT routed through the non-positive resolver: the
    # prose/href direct path resolves it with the existing status vocabulary.
    address, status = _resolve_target("Section 362 of title 11, United States Code", "/us/usc/t11/s362")
    assert address == LegalAddress(path=(("title", "11"), ("section", "362")))
    assert status == "prose_href_agree"


def test_empty_target_surface_stays_unresolved() -> None:
    # Converter-flattened empty units carry no target evidence. The lowering
    # fast path must preserve the typed unresolved result rather than allowing
    # a later scope/default lane to invent an address.
    assert _resolve_target("", "", raw_text="") == (None, "unresolved")


def test_direct_singular_subunit_scope_refines_target_without_phantom_child() -> None:
    # A converter may expose only the enclosing section href even though the
    # enacted verb names the singular child.  The source-owned operand refines the
    # target exactly once; the redesignation lowerer must not append a second
    # ladder level (the §716(a)(2) shape).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s1079b">Section 1079b of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="amend">amending</amendingAction> subsection (b) '
        'to read as follows: <quotedContent><subsection><num value="b">“(b) '
        '</num><content>New b.</content></subsection></quotedContent>.</content></section>'
        '<section identifier="/us/pl/116/900/s2"><num value="2">SEC. 2. </num>'
        '<content><ref href="/us/usc/t10/s1079b">Section 1079b of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsection (c) as subsection (d).</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    amend, renumber = report.instructions

    assert amend.target_address == LegalAddress(
        path=(("title", "10"), ("section", "1079b"), ("subsection", "b"))
    )
    assert amend.operation is not None
    assert amend.operation.target == amend.target_address
    assert RULE_EXPLICIT_SUBUNIT_SCOPE in amend.operation.provenance_tags

    assert renumber.target_address == LegalAddress(
        path=(("title", "10"), ("section", "1079b"), ("subsection", "c"))
    )
    assert renumber.operation is not None
    assert renumber.operation.target == renumber.target_address
    assert renumber.operation.destination == LegalAddress(
        path=(("title", "10"), ("section", "1079b"), ("subsection", "d"))
    )
    assert RULE_EXPLICIT_SUBUNIT_SCOPE in renumber.operation.provenance_tags
    assert all(
        len(address.path) == 3
        for address in (renumber.operation.target, renumber.operation.destination)
        if address is not None
    )


def test_prior_sibling_recovery_does_not_scan_quoted_payload_for_scope() -> None:
    # ``Such section`` is recovered from one unique prior sibling.  The quoted
    # insertion contains a valid-looking ``in subparagraph (A)—`` phrase, but it
    # is payload, not target scope; the operation remains anchored after subsection
    # (b), and the strict-rejectable prior-sibling finding is conserved.
    body = (
        '<section identifier="/us/pl/116/900/s716"><num value="716">SEC. 716. </num>'
        '<subsection identifier="/us/pl/116/900/s716/a" role="instruction">'
        '<num value="a">(a) </num><chapeau><ref href="/us/usc/t10/s1079b">'
        'Section 1079b of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction>—</chapeau>'
        '<paragraph identifier="/us/pl/116/900/s716/a/1" role="instruction">'
        '<num value="1">(1) </num><content>by <amendingAction type="amend">'
        'amending</amendingAction> subsection (b) to read as follows:'
        '<quotedContent><subsection><num value="b">“(b) </num><content>New b.'
        '</content></subsection></quotedContent>; and</content></paragraph>'
        '</subsection>'
        '<subsection identifier="/us/pl/116/900/s716/b" role="instruction">'
        '<num value="b">(b) </num><chapeau>Such section is further amended—'
        '</chapeau><paragraph identifier="/us/pl/116/900/s716/b/1" role="instruction">'
        '<num value="1">(1) </num><content>by <amendingAction type="insert">'
        'inserting</amendingAction> after subsection (b), as amended by subsection '
        '(a), the following:<quotedContent><subsection><num value="c">“(c) '
        '</num><content>Except with respect to the copays specified in subparagraph '
        '(A)—</content></subsection></quotedContent>; and</content></paragraph>'
        '</subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    recovered = next(
        instruction
        for instruction in report.instructions
        if instruction.instruction_id.endswith("/s716/b/1")
    )

    assert recovered.target_address == LegalAddress(
        path=(("title", "10"), ("section", "1079b"))
    )
    assert recovered.operation is not None
    assert recovered.operation.target == LegalAddress(
        path=(("title", "10"), ("section", "1079b"), ("subsection", "c"))
    )
    assert recovered.operation.anchor == LegalAddress(
        path=(("title", "10"), ("section", "1079b"), ("subsection", "b"))
    )
    assert "subparagraph:A" not in str(recovered.operation.target)
    assert "subparagraph:A" not in str(recovered.operation.anchor)
    assert RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING in recovered.operation.provenance_tags
    assert recovered.finding is not None
    assert recovered.finding.rule_id == RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING


def test_prior_sibling_section_beats_container_only_heading_target() -> None:
    # PL 114-92 §814(b) carries an explicit ``Chapter 137`` heading/ref, while
    # the operative clause says ``Subsection (b) of such section``.  The unique
    # prior sibling proves §2373; the chapter-only channel is presentation
    # context and must not widen the patch to ``title:10/chapter:137``.
    body = (
        '<section identifier="/us/pl/116/900/s814"><num value="814">SEC. 814. </num>'
        '<subsection identifier="/us/pl/116/900/s814/a" role="instruction">'
        '<num value="a">(a) </num><content><ref href="/us/usc/t10/s2373">Section 2373 '
        'of title 10, United States Code</ref>, <amendingAction type="amend">is amended'
        '</amendingAction> by <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>transportation, energy, medical, space-flight,</quotedText>” before '
        '“<quotedText>and aeronautical supplies</quotedText>”.</content></subsection>'
        '<subsection identifier="/us/pl/116/900/s814/b" role="instruction">'
        '<num value="b">(b) </num><chapeau>Applicability of <ref href="/us/usc/t10/ch137">'
        'Chapter 137 of Title 10, United States Code</ref>—</chapeau><content>Subsection '
        '(b) of such section <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> “<quotedText>old '
        'quantity</quotedText>" and <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new quantity</quotedText>”.</content></subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    recovered = next(
        item for item in report.instructions if item.instruction_id.endswith("/s814/b")
    )

    expected = LegalAddress(
        path=(("title", "10"), ("section", "2373"), ("subsection", "b"))
    )
    assert recovered.target_address == expected
    assert recovered.operation is not None
    assert recovered.operation.target == expected
    assert RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING in recovered.operation.provenance_tags
    assert recovered.finding is not None
    assert recovered.finding.rule_id == RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING


def test_container_only_target_stays_container_without_prior_sibling_witness() -> None:
    # NEGATIVE: the container channel remains authoritative when no typed
    # prior-sibling recovery proves a section identity.
    address, status = us_amendatory._resolve_target(
        "Chapter 137 of Title 10, United States Code",
        "/us/usc/t10/ch137",
        raw_text="Chapter 137 is amended by striking \"old\".",
        inherited_address=LegalAddress(path=(("title", "10"), ("section", "2373"))),
    )
    assert address == LegalAddress(path=(("title", "10"), ("chapter", "137")))
    assert status == "container"


def test_prior_sibling_recovery_resolves_relative_section_before_such_section() -> None:
    # PL 113-291 §521(b) first names ``section 1553 of such title`` and then
    # says ``Such section is further amended``.  The preceding top-level branch
    # supplies the unique title (10); it must not leak that branch's section 1552
    # into the later add-at-end operation.
    body = (
        '<section identifier="/us/pl/113/900/s521"><num value="521">SEC. 521. </num>'
        '<subsection identifier="/us/pl/113/900/s521/a"><num value="a">(a) </num>'
        '<chapeau><ref href="/us/usc/t10/s1552">Section 1552 of title 10, United '
        'States Code</ref> <amendingAction type="amend">is amended</amendingAction>—'
        '</chapeau><paragraph identifier="/us/pl/113/900/s521/a/1"><num value="1">(1) </num>'
        '<content>by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old 1552 text</quotedText>”.</content></paragraph></subsection>'
        '<subsection identifier="/us/pl/113/900/s521/b"><num value="b">(b) </num>'
        '<paragraph identifier="/us/pl/113/900/s521/b/1"><num value="1">(1) </num>'
        '<content>Subsection (d)(1) of section 1553 of such title '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old 1553 text</quotedText>”.</content></paragraph>'
        '<paragraph identifier="/us/pl/113/900/s521/b/2"><num value="2">(2) </num>'
        '<content>Such section is further amended by <amendingAction type="add">adding'
        '</amendingAction> at the end the following:<quotedContent><subsection>'
        '<num value="e">“(e) </num><content>New 1553 subsection.</content>'
        '</subsection></quotedContent>.</content></paragraph></subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    relative = next(
        item for item in report.instructions if item.instruction_id.endswith("/s521/b/1")
    )
    recovered = next(
        item for item in report.instructions if item.instruction_id.endswith("/s521/b/2")
    )
    expected = LegalAddress(path=(("title", "10"), ("section", "1553")))
    assert relative.target_address == expected
    assert recovered.target_address == expected
    assert recovered.operation is not None
    assert recovered.operation.target == expected
    assert RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING in recovered.operation.provenance_tags


def test_explicit_text_occurrence_lowers_second_place_selector() -> None:
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content>Section 1553 of title 10, United States Code, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old 1553 text</quotedText>” the second place it appears '
        'and <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new 1553 text</quotedText>”.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instruction = report.instructions[0]
    assert instruction.operation is not None
    operation = instruction.operation
    assert operation.text_patch is not None
    assert operation.text_patch.selector.occurrence == 1
    assert operation.text_patch.selector.occurrence_mode == "Auto"
    assert RULE_EXPLICIT_TEXT_OCCURRENCE in operation.provenance_tags
    assert EXPLICIT_TEXT_OCCURRENCE_PROVENANCE in operation.provenance_tags

    section = synthetic_usc_section(
        title=10,
        section="1553",
        text="(a) old 1553 text; then old 1553 text.",
    )
    outcome = _materialize_one(
        operation,
        section.statutory_text,
        before_section=section,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized.count("old 1553 text") == 1
    assert materialized.count("new 1553 text") == 1


def test_strike_insert_quoted_old_unquoted_section_reference_lowers_typed_patch():
    # PL 114-94 §3012(a)(2)(A)(i) quotes the OLD reference but leaves the NEW
    # section reference bare. The bounded citation parser must own the NEW text;
    # generic raw-text capture is not sufficient replay authority.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t49/s5327/d/1">Paragraph (1) of subsection '
        '(d) of section 5327 of title 49, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>section 5338(i)</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        'section 5338(f);</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="49").instructions[0]
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_UNQUOTED_REFERENCE
    assert instr.operation is not None
    assert str(instr.operation.target) == (
        "title:49/section:5327/subsection:d/paragraph:1"
    )
    patch = instr.operation.text_patch
    assert patch is not None
    assert patch.selector.match_text == "section 5338(i)"
    assert patch.replacement == "section 5338(f)"


def test_strike_insert_unquoted_reference_rejects_payload_channel_mixing():
    # NEGATIVE: a surface citation shape carrying an unexpected quotedContent
    # payload must remain a typed residual, not let the raw NEW capture authorize
    # a phrase patch through the wrong operand channel.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t49/s5327/d/1">Paragraph (1) of subsection '
        '(d) of section 5327 of title 49, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>section 5338(j)</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        'section 5338(f);<quotedContent>unexpected payload</quotedContent>'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="49").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_INSERT_UNQUOTED_REFERENCE_UNPARSED_FINDING_RULE_ID


def test_strike_insert_unquoted_reference_rule_does_not_fire_on_two_quotes():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t49/s5327/d/1">Paragraph (1) of subsection '
        '(d) of section 5327 of title 49, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>section 5338(i)</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>section 5338(f)</quotedText>”.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="49").instructions[0]
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_STRIKE_INSERT


def test_strike_insert_source_quoted_section_list_lowers_typed_patch():
    """A raw source-quoted OLD list plus one typed NEW list stays bounded."""

    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t10/s2564/e">Section 2564(e) of title 10, '
        'United States Code</ref>, by “striking sections 375 and 376” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>sections 275 and 276</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    )
    assert instr.action == "strike_insert"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_UNQUOTED_SECTION_LIST
    assert instr.operation is not None
    patch = instr.operation.text_patch
    assert patch is not None
    assert patch.selector.match_text == "sections 375 and 376"
    assert patch.replacement == "sections 275 and 276"
    assert str(instr.operation.target) == "title:10/section:2564/subsection:e"


def test_strike_insert_source_quoted_section_list_requires_equal_cardinality():
    """A gapped source/destination list remains a typed residual."""

    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t10/s2564/e">Section 2564(e) of title 10, '
        'United States Code</ref>, by “striking sections 375 and 376” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>sections 275</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(
        _synthetic_plaw(body), proof_title="10"
    ).instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_INSERT_UNQUOTED_SECTION_LIST_UNPARSED_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl115_91_source_quoted_section_list_lowers():
    """PL 115-91 §1051(a)(20)(D) is the motivating archive witness."""

    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 115, 91)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 115-91",
        enacted="2017-12-12",
        proof_title="10",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s1051/a/20/D")
    )
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_UNQUOTED_SECTION_LIST
    assert instr.operation is not None
    assert instr.operation.target == LegalAddress(
        path=(("title", "10"), ("section", "2564"), ("subsection", "e"))
    )
    patch = instr.operation.text_patch
    assert patch is not None
    assert patch.selector.match_text == "sections 375 and 376"
    assert patch.replacement == "sections 275 and 276"


def test_through_tail_payload_materializes_only_the_proven_right_suffix() -> None:
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t99/s80">Section 80 of title 99, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old start</quotedText>” and all that follows through '
        '“<quotedText>old end.</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> the following: '
        '<quotedContent>new replacement</quotedContent>.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="99")
    instruction = report.instructions[0]
    assert instruction.operation is not None
    operation = instruction.operation
    assert operation.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_TAIL_PAYLOAD
    assert operation.text_patch is not None
    section = synthetic_usc_section(
        title=99,
        section="80",
        text="(a) old start middle old end. keep suffix.",
    )
    outcome = _materialize_one(
        operation,
        section.statutory_text,
        before_section=section,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert "new replacement" in materialized
    assert "keep suffix." in materialized
    assert "old start" not in materialized


def test_nested_prior_sibling_scope_conflict_stays_unresolved() -> None:
    # NEGATIVE: direct nested-sibling recovery must not let XML order choose a
    # target when the preceding children name different sections.  The alias is
    # conserved as the typed ambiguity finding instead of widening to either
    # sibling's address.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/a" role="instruction">'
        '<num value="a">(a) </num>'
        '<paragraph identifier="/us/pl/116/900/s1/a/1" role="instruction">'
        '<num value="1">(1) </num><content><ref href="/us/usc/t10/s100">Section 100 of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> “<quotedText>old ten</quotedText>”.'
        '</content></paragraph>'
        '<paragraph identifier="/us/pl/116/900/s1/a/2" role="instruction">'
        '<num value="2">(2) </num><content><ref href="/us/usc/t11/s100">Section 100 of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> “<quotedText>old eleven</quotedText>”.'
        '</content></paragraph>'
        '<paragraph identifier="/us/pl/116/900/s1/a/3" role="instruction">'
        '<num value="3">(3) </num><content>Such section is further amended by '
        '<amendingAction type="delete">striking</amendingAction> “<quotedText>old alias</quotedText>”.'
        '</content></paragraph>'
        '</subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    ambiguous = next(
        instruction
        for instruction in report.instructions
        if instruction.instruction_id.endswith("/s1/a/3")
    )
    assert ambiguous.target_address is None
    assert ambiguous.operation is None
    assert ambiguous.finding is not None
    assert ambiguous.finding.rule_id == PRIOR_SIBLING_TARGET_AMBIGUOUS_FINDING_RULE_ID


def test_nested_such_section_scope_uses_prior_section_and_preserves_heading_granularity():
    # A nested paragraph can say ``Subsection (c) of such section`` while prior
    # branches establish the same section on different child targets. Collapse
    # those witnesses to one exact section identity, then refine the current
    # child scope. A heading-only strike/insert must land on subsection (c), not
    # patch the first matching word across the whole section.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/a"><num value="a">(a) </num><content>'
        '<ref href="/us/usc/t10/s7306/a">Section 7306(a) of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> "<quotedText>old a</quotedText>" '
        'and <amendingAction type="insert">inserting</amendingAction> "<quotedText>new a</quotedText>".'
        '</content></subsection>'
        '<subsection identifier="/us/pl/116/900/s1/b"><num value="b">(b) </num><content>'
        '<ref href="/us/usc/t10/s7306/b">Section 7306(b) of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> "<quotedText>old b</quotedText>" '
        'and <amendingAction type="insert">inserting</amendingAction> "<quotedText>new b</quotedText>".'
        '</content></subsection>'
        '<subsection identifier="/us/pl/116/900/s1/c"><num value="c">(c) </num>'
        '<paragraph identifier="/us/pl/116/900/s1/c/1"><num value="1">(1) </num>'
        '<heading>In general.—</heading>'
        '<chapeau>Subsection (c) of such section '
        '<amendingAction type="amend">is amended</amendingAction>—</chapeau>'
        '<subparagraph identifier="/us/pl/116/900/s1/c/1/A"><num value="A">(A) </num><content>'
        'by <amendingAction type="delete">striking</amendingAction> "<quotedText>old c</quotedText>" '
        'and <amendingAction type="insert">inserting</amendingAction> "<quotedText>new c</quotedText>".'
        '</content></subparagraph></paragraph>'
        '<paragraph identifier="/us/pl/116/900/s1/c/2"><num value="2">(2) </num><content>'
        'The heading for subsection (c) of such section '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> "<quotedText>Old</quotedText>" '
        'and <amendingAction type="insert">inserting</amendingAction> "<quotedText>New</quotedText>".'
        '</content></paragraph></subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    leaf = next(
        item for item in report.instructions if item.instruction_id.endswith("/s1/c/1/A")
    )
    heading = next(
        item for item in report.instructions if item.instruction_id.endswith("/s1/c/2")
    )
    expected = LegalAddress(
        path=(("title", "10"), ("section", "7306"), ("subsection", "c"))
    )
    assert leaf.target_address == expected
    assert leaf.operation is not None and leaf.operation.target == expected
    assert RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING in leaf.operation.provenance_tags
    assert heading.target_address == expected
    assert heading.operation is not None and heading.operation.target == expected
    assert heading.operation.text_patch is not None
    assert heading.operation.text_patch.selector.match_text == "Old"
    assert heading.operation.text_patch.replacement == "New"


def test_nested_such_section_scope_preserves_prior_parent_context() -> None:
    # A direct nested sibling may inherit a parent below the section: the first
    # unit names §638a(b)(2), while the next names subparagraph (B) of such
    # section.  The recovery lane must retain ``(b)(2)`` before appending the
    # typed child scope, rather than collapsing to the bare section.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/a"><num value="a">(a) </num>'
        '<paragraph identifier="/us/pl/116/900/s1/a/1"><num value="1">(1) </num>'
        '<content>Subparagraph (A) of <ref href="/us/usc/t10/s638a/b/2">section 638a(b)(2) of title 10, '
        'United States Code</ref> is amended by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old A</quotedText>” and <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new A</quotedText>”.</content></paragraph>'
        '<paragraph identifier="/us/pl/116/900/s1/a/2"><num value="2">(2) </num>'
        '<content>Subparagraph (B) of such section is amended by '
        '<amendingAction type="delete">striking</amendingAction> “<quotedText>old B</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> “<quotedText>new B</quotedText>”.'
        '</content></paragraph></subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    recovered = next(
        item for item in report.instructions if item.instruction_id.endswith("/s1/a/2")
    )
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "638a"),
            ("subsection", "b"),
            ("paragraph", "2"),
            ("subparagraph", "b"),
        )
    )
    assert recovered.target_address == expected
    assert recovered.operation is not None and recovered.operation.target == expected
    assert RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING in recovered.operation.provenance_tags


def test_quoted_anchor_is_not_a_direct_target_scope_negative() -> None:
    # Nearby valid prose inside a quoted operand must not refine a direct section
    # href.  This is the negative guard for the singular-anchor recognizer.
    address, status = _resolve_target(
        "",
        "/us/usc/t10/s1079b",
        raw_text='is amended by inserting “in subparagraph (A)—”',
    )
    assert address == LegalAddress(path=(("title", "10"), ("section", "1079b")))
    assert status == "href"


# ---------------------------------------------------------------------------
# Strike/insert lowering on real Title-11 fixtures
# ---------------------------------------------------------------------------


def test_plaw_116_52_strike_subparagraph_and_insert_block_replace():
    report = lower_plaw_amendatory(_read("PLAW-116publ52.xml"))
    assert report.statute_id == "PL 116-52"
    assert report.enacted == "2019-08-23"
    assert "title 11" in report.title_targets
    # One amendatory instruction: §101(10A) strike subparagraph (B) + insert block.
    accepted = [i for i in report.instructions if i.instruction_status == "accepted"]
    assert len(accepted) == 1
    instr = accepted[0]
    assert instr.action == "strike_insert"
    assert instr.target_address is not None
    assert instr.target_address.path[0] == ("title", "11")
    assert instr.operation is not None
    # Quoted-block insert lowers to a whole-node REPLACE candidate.
    assert instr.operation.action is StructuralAction.REPLACE
    assert instr.operation.witness_rule_id == RULE_STRIKE_INSERT
    assert instr.operation.source is not None
    assert instr.operation.source.statute_id == "PL 116-52"


def test_plaw_116_51_each_place_text_replace():
    report = lower_plaw_amendatory(_read("PLAW-116publ51.xml"))
    accepted = [i for i in report.instructions if i.instruction_status == "accepted"]
    assert len(accepted) == 1
    op = accepted[0].operation
    assert op is not None
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.text_patch is not None
    assert op.text_patch.kind is TextPatchKindEnum.REPLACE
    assert op.text_patch.selector.match_text == "$3,237,000"
    assert op.text_patch.replacement == "$10,000,000"
    # "each place that term appears" -> occurrence -1 (all occurrences).
    assert op.text_patch.selector.occurrence == -1
    # §101(18) -> title:11/section:101/paragraph:18 (pinned convention).
    assert op.target == LegalAddress(path=(("title", "11"), ("section", "101"), ("paragraph", "18")))


def test_whole_title_each_place_strike_resolves_title_root_target():
    """A flattened whole-title chapeau owns a title-root text patch.

    The source has no ``<ref>`` target; the typed title-scope recognizer is the
    source witness.  Resolving it as a title-only scope would silently drop the
    enacted each-place strike, while resolving it through an incidental citation
    would hijack the target.
    """
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>(1) In general.—Title 35, United States Code, is amended by "
        "striking <amendingAction type=\"delete\">“<quotedText>of this title"
        "</quotedText>” each place that term appears.</amendingAction></content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="35")
    instruction = report.instructions[0]
    assert instruction.finding is None
    assert instruction.operation is not None
    assert instruction.operation.target == LegalAddress(path=(("title", "35"),))
    assert instruction.operation.text_patch is not None
    assert instruction.operation.text_patch.selector.occurrence == -1
    assert instruction.operation.applicability


def test_lowercase_title_each_place_chapeau_stays_unresolved():
    """A nearby non-canonical surface form cannot authorize a title mutation."""
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>(1) In general.—title 35, United States Code, is amended by "
        "striking <amendingAction type=\"delete\">“<quotedText>of this title"
        "</quotedText>” each place that term appears.</amendingAction></content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="35")
    instruction = report.instructions[0]
    assert instruction.operation is None
    assert instruction.finding is not None
    assert instruction.finding.rule_id == TARGET_UNRESOLVED_FINDING_RULE_ID


def test_both_places_wording_sets_all_occurrence_selector():
    # USLM uses ``both places it appears`` as an equivalent all-occurrence
    # instruction. It must not fall through to the first-occurrence default.
    body = (
        '<section identifier="/us/pl/116/900/s3"><num value="3">SEC. 3. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old term</quotedText>” in both places it appears and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new term</quotedText>”.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11")
    instr = report.instructions[0]
    assert instr.operation is not None
    patch = instr.operation.text_patch
    assert patch is not None
    assert patch.selector.match_text == "old term"
    assert patch.selector.occurrence == -1


def test_undesignated_paragraph_scope_lowers_as_paragraph_ordinal_provenance():
    # AIA §4(c) / 35 U.S.C. §112 witness shape: parent paragraphs say
    # "in the first/second/third undesignated paragraph" while leaf clauses only
    # carry the strike/insert text. The selector occurrence is the statutory
    # paragraph ordinal, not a global occurrence of the quoted anchor.
    body = (
        '<section identifier="/us/pl/116/900/s2" role="instruction">'
        "<num>2.</num>"
        "<chapeau>"
        '<ref href="/us/usc/t35/s112">Section 112 of title 35, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction>—'
        "</chapeau>"
        '<paragraph identifier="/us/pl/116/900/s2/1" role="instruction">'
        "<num>(1)</num><chapeau>in the first undesignated paragraph—</chapeau>"
        '<subparagraph identifier="/us/pl/116/900/s2/1/A" role="instruction">'
        "<num>(A)</num><content>by "
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>The specification</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>(a) In General.—The specification</quotedText>”</content>"
        "</subparagraph>"
        "</paragraph>"
        '<paragraph identifier="/us/pl/116/900/s2/2" role="instruction">'
        "<num>(2)</num><chapeau>in the second undesignated paragraph—</chapeau>"
        '<subparagraph identifier="/us/pl/116/900/s2/2/A" role="instruction">'
        "<num>(A)</num><content>by "
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>The specification</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>(b) Conclusion.—The specification</quotedText>”</content>"
        "</subparagraph>"
        "</paragraph>"
        '<paragraph identifier="/us/pl/116/900/s2/3" role="instruction">'
        "<num>(3)</num><content>in the third undesignated paragraph, by "
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>A claim</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>(c) Form.—A claim</quotedText>”</content>"
        "</paragraph>"
        "</section>"
    )

    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="35")
    accepted = [i for i in report.instructions if i.instruction_status == "accepted"]
    ops = [i.operation for i in accepted]
    assert len(ops) == 3
    selectors = [op.text_patch.selector for op in ops if op is not None and op.text_patch]
    assert [(s.match_text, s.occurrence) for s in selectors] == [
        ("The specification", 0),
        ("The specification", 1),
        ("A claim", 2),
    ]
    assert all(
        op is not None
        and UNDESIGNATED_PARAGRAPH_OCCURRENCE_PROVENANCE in op.provenance_tags
        for op in ops
    )


def test_undesignated_paragraph_insert_after_lowers_as_paragraph_ordinal():
    # AIA §3(i)(2) / 35 U.S.C. §251 witness shape: insert-after anchor under a
    # leaf-level "in the third undesignated paragraph" scope. The ordinal scopes
    # the statutory paragraph; it is not the third occurrence of the anchor text.
    body = (
        '<section identifier="/us/pl/116/900/s2" role="instruction">'
        "<num>2.</num><content>"
        '<ref href="/us/usc/t35/s251">Section 251 of title 35, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> in the third '
        "undesignated paragraph by "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>or the application was assigned</quotedText>” after "
        "“<quotedText>claims of the original patent</quotedText>”."
        "</content></section>"
    )

    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="35")
    accepted = [i for i in report.instructions if i.instruction_status == "accepted"]
    assert len(accepted) == 1
    op = accepted[0].operation
    assert op is not None
    assert op.text_patch is not None
    assert op.witness_rule_id == RULE_INSERT_AFTER
    assert op.text_patch.selector.match_text == "claims of the original patent"
    assert op.text_patch.selector.occurrence == 2
    assert UNDESIGNATED_PARAGRAPH_OCCURRENCE_PROVENANCE in op.provenance_tags


def test_precise_text_strike_with_roman_ambiguous_subsection_head_is_section_scoped():
    # 10:284 regression defense: a precise (two-quoted) strike whose target's leading
    # sub-section letter is a roman-form letter (the source-tree split flags it as
    # ambiguous and may leave a PHANTOM duplicate ``subsection:i`` node) must lower
    # with a SECTION-scoped op target, so the dry-run anchors on the unique
    # match_text rather than risking a locate onto the phantom node. The strike's
    # text patch is preserved verbatim; only the op target is relaxed to the section.
    body = (
        '<section identifier="/us/pl/116/900/s2" role="instruction">'
        "<num>2.</num>"
        "<content>"
        '<ref href="/us/usc/t11/s284/i/3">Section 284(i)(3) of title 11, '
        "United States Code</ref>, "
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>linguist and intelligence analysis</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>linguist, intelligence analysis, and planning</quotedText>”."
        "</content>"
        "</section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    accepted = [i for i in report.instructions if i.instruction_status == "accepted"]
    assert len(accepted) == 1
    instr = accepted[0]
    assert instr.action == "strike_insert"
    # The resolved target_address still records the FULL ladder (subsection (i) ...).
    assert instr.target_address == LegalAddress(
        path=(
            ("title", "11"),
            ("section", "284"),
            ("subsection", "i"),
            ("paragraph", "3"),
        )
    )
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.TEXT_PATCH
    # But the emitted OP target is section-scoped (drops the roman-ambiguous head),
    # so the strike anchors on its unique match_text, not the phantom split node.
    assert op.target == LegalAddress(path=(("title", "11"), ("section", "284")))
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "linguist and intelligence analysis"
    assert op.text_patch.replacement == "linguist, intelligence analysis, and planning"


def test_precise_text_strike_keeps_explicit_roman_subunit_scope():
    """A source-named ``in subsection (i)(7)`` scope beats the bare-head guard.

    The operation's target is proved by the typed source anchor, not by choosing
    an occurrence from rendered section text.  This is the synthetic production
    path for PL 114-328 §416(2) / 10 U.S.C. §115.
    """
    body = (
        '<section identifier="/us/pl/116/900/s1"><num>SEC. 1. </num><content>'
        '<ref href="/us/usc/t10/s115">Section 115 of title 10, United States Code</ref> '
        "is amended—</content>"
        '<paragraph identifier="/us/pl/116/900/s1/2"><num value="2">(2) </num>'
        "<content>in subsection (i)(7), by "
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>502(f)(1)</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>502(f)(1)(A)</quotedText>”.</content></paragraph></section>'
    )
    instruction = lower_plaw_amendatory(
        _synthetic_plaw_with_title("To amend title 10, United States Code, ...", body),
        proof_title="10",
    ).instructions[0]
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "115"),
            ("subsection", "i"),
            ("paragraph", "7"),
        )
    )
    assert instruction.target_address == expected
    operation = instruction.operation
    assert operation is not None
    assert operation.target == expected
    assert RULE_ROMAN_SUBUNIT_EXPLICIT_SCOPE in operation.provenance_tags


def test_precise_text_strike_with_letter_subsection_head_keeps_full_path():
    # Control: a NON-roman subsection head ((b), not (i)) is unambiguous, so the
    # precise strike keeps its full ladder target — the section-scoping fallback
    # fires ONLY for the roman-ambiguous head, never for an ordinary letter.
    body = (
        '<section identifier="/us/pl/116/900/s3" role="instruction">'
        "<num>3.</num>"
        "<content>"
        '<ref href="/us/usc/t11/s284/b/9">Section 284(b)(9) of title 11, '
        "United States Code</ref>, "
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>$750,000</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>$1,000,000</quotedText>”."
        "</content>"
        "</section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    accepted = [i for i in report.instructions if i.instruction_status == "accepted"]
    assert len(accepted) == 1
    op = accepted[0].operation
    assert op is not None
    assert op.target == LegalAddress(
        path=(
            ("title", "11"),
            ("section", "284"),
            ("subsection", "b"),
            ("paragraph", "9"),
        )
    )


def test_ancestor_target_carrier_threads_its_own_subunit_anchor_to_leaf():
    # Regression for 10 U.S.C. §8090 (PL 118-159 §923). A subsection carries the
    # section target in its chapeau AND a scope anchor in the same chapeau:
    # "Section 8090 ... is amended, in subsection (a)-". A nested paragraph then
    # says "(1) in paragraph (4), by striking ...". The ancestor's "in
    # subsection (a)" anchor must thread onto the section address before the leaf
    # anchor refines it, so the resolved target is /subsection:a/paragraph:4,
    # not a phantom /paragraph:4 directly under the section.
    body = (
        '<section identifier="/us/pl/118/159/dA/tIX/stB/s923">'
        '<num value="923">SEC. 923. </num>'
        "<heading>CODIFICATION.</heading>"
        '<subsection identifier="/us/pl/118/159/dA/tIX/stB/s923/a" role="instruction">'
        '<num value="a">(a) </num>'
        "<heading>Codification.-</heading>"
        '<chapeau><ref href="/us/usc/t10/s8090">Section 8090 of title 10, '
        "United States Code</ref>, "
        '<amendingAction type="amend">is amended</amendingAction>, '
        "in subsection (a)-</chapeau>"
        '<paragraph identifier="/us/pl/118/159/dA/tIX/stB/s923/a/1">'
        '<num value="1">(1) </num>'
        '<content>in paragraph (4), by '
        '<amendingAction type="delete">striking</amendingAction> '
        '"<quotedText>and</quotedText>";'
        "</content>"
        "</paragraph>"
        "</subsection>"
        "</section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    assert len(report.instructions) == 1
    instr = report.instructions[0]
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "8090"),
            ("subsection", "a"),
            ("paragraph", "4"),
        )
    )
    assert instr.target_address == expected


def test_ancestor_target_carrier_without_subunit_anchor_leaves_section_scope_to_leaf():
    # Negative control for test_ancestor_target_carrier_threads_its_own_subunit_anchor_to_leaf.
    # When the ancestor chapeau names only the section target (no "in subsection (a)-"
    # scope anchor), a leaf "in paragraph (4), by striking ..." resolves directly
    # under the section and does not invent a phantom subsection.
    body = (
        '<section identifier="/us/pl/118/159/dA/tIX/stB/s923">'
        '<num value="923">SEC. 923. </num>'
        "<heading>CODIFICATION.</heading>"
        '<subsection identifier="/us/pl/118/159/dA/tIX/stB/s923/a" role="instruction">'
        '<num value="a">(a) </num>'
        "<heading>Codification.-</heading>"
        '<chapeau><ref href="/us/usc/t10/s8090">Section 8090 of title 10, '
        "United States Code</ref>, "
        '<amendingAction type="amend">is amended</amendingAction>-</chapeau>'
        '<paragraph identifier="/us/pl/118/159/dA/tIX/stB/s923/a/1">'
        '<num value="1">(1) </num>'
        '<content>in paragraph (4), by '
        '<amendingAction type="delete">striking</amendingAction> '
        '"<quotedText>and</quotedText>";'
        "</content>"
        "</paragraph>"
        "</subsection>"
        "</section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    assert len(report.instructions) == 1
    instr = report.instructions[0]
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "8090"),
            ("paragraph", "4"),
        )
    )
    assert instr.target_address == expected


def test_ancestor_anchor_is_case_insensitive_for_title_case_chapeau():
    # Regression for PL 118-159 §557. USLM paragraph chapeaux use title-case "In"
    # after the enumerator: "(2) In subsection (b)—". The intermediate ancestor anchor
    # must thread onto the inherited section so a leaf "(A) in paragraph (1)" lands
    # at /subsection:b/paragraph:1, not a phantom /paragraph:1 under the section.
    body = (
        '<section identifier="/us/pl/118/159/dA/tV/stF/s557">'
        "<num value=\"557\">SEC. 557. </num>"
        "<heading>ALTERNATIVE SERVICE.</heading>"
        '<subsection identifier="/us/pl/118/159/dA/tV/stF/s557/a" role="instruction">'
        '<num value="a">(a) </num>'
        "<heading>United States Military Academy.—</heading>"
        '<chapeau><ref href="/us/usc/t10/s7448">Section 7448 of title 10, '
        "United States Code</ref>, "
        '<amendingAction type="amend">is amended</amendingAction> as follows:'
        "</chapeau>"
        '<paragraph identifier="/us/pl/118/159/dA/tV/stF/s557/a/2">'
        '<num value="2">(2) </num>'
        "<chapeau>In subsection (b)—</chapeau>"
        '<subparagraph identifier="/us/pl/118/159/dA/tV/stF/s557/a/2/A">'
        '<num value="A">(A) </num>'
        '<content>in paragraph (1), by '
        '<amendingAction type="delete">striking</amendingAction> '
        '"<quotedText>X</quotedText>";'
        "</content>"
        "</subparagraph>"
        "</paragraph>"
        "</subsection>"
        "</section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    assert len(report.instructions) == 1
    instr = report.instructions[0]
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "7448"),
            ("subsection", "b"),
            ("paragraph", "1"),
        )
    )
    assert instr.target_address == expected


def test_leaf_anchor_is_case_insensitive_for_title_case_chapeau():
    # A leaf whose own scope anchor is title-case "In paragraph (1)" (rather than
    # lowercase "in paragraph") still refines the inherited address.
    body = (
        '<section identifier="/us/pl/118/159/dA/tV/stF/s557">'
        "<num value=\"557\">SEC. 557. </num>"
        "<heading>ALTERNATIVE SERVICE.</heading>"
        '<subsection identifier="/us/pl/118/159/dA/tV/stF/s557/a" role="instruction">'
        '<num value="a">(a) </num>'
        "<heading>United States Military Academy.—</heading>"
        '<chapeau><ref href="/us/usc/t10/s7448">Section 7448 of title 10, '
        "United States Code</ref>, "
        '<amendingAction type="amend">is amended</amendingAction> as follows:'
        "</chapeau>"
        '<paragraph identifier="/us/pl/118/159/dA/tV/stF/s557/a/2">'
        '<num value="2">(2) </num>'
        "<chapeau>In subsection (b)—</chapeau>"
        '<subparagraph identifier="/us/pl/118/159/dA/tV/stF/s557/a/2/A">'
        '<num value="A">(A) </num>'
        '<content>In paragraph (1), by '
        '<amendingAction type="delete">striking</amendingAction> '
        '"<quotedText>X</quotedText>";'
        "</content>"
        "</subparagraph>"
        "</paragraph>"
        "</subsection>"
        "</section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    assert len(report.instructions) == 1
    instr = report.instructions[0]
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "7448"),
            ("subsection", "b"),
            ("paragraph", "1"),
        )
    )
    assert instr.target_address == expected


def test_explicit_singular_subunit_scope_refines_inherited_target_and_is_witnessed():
    # Production-path witness for the PL 117-263 §553 family.  The child unit
    # inherits the section from its parent ref, while the enacted chapeau names a
    # paragraph of a subsection.  The scope parser must preserve both levels;
    # resolving the child at the whole-section surface would replace unrelated
    # siblings.
    body = (
        '<section identifier="/us/pl/117/900/dA/tV/stF/s553">'
        '<num value="553">SEC. 553. </num>'
        '<subsection identifier="/us/pl/117/900/dA/tV/stF/s553/a" role="instruction">'
        '<num value="a">(a) </num>'
        '<chapeau><ref href="/us/usc/t10/s7448">Section 7448 of title 10, '
        'United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction>-</chapeau>'
        '<paragraph identifier="/us/pl/117/900/dA/tV/stF/s553/a/1">'
        '<num value="1">(1) </num>'
        '<content>Paragraph (5) of subsection (a) is amended '
        '<amendingAction type="amend">to read as follows</amendingAction>: '
        '<quotedContent>(5) replacement.</quotedContent></content>'
        '</paragraph>'
        '</subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    assert len(report.instructions) == 1
    instr = report.instructions[0]
    assert instr.target_address == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "7448"),
            ("subsection", "a"),
            ("paragraph", "5"),
        )
    )
    assert instr.operation is not None
    assert RULE_EXPLICIT_SUBUNIT_SCOPE in instr.operation.provenance_tags


def test_explicit_parent_scope_threads_to_nested_children_and_is_witnessed() -> None:
    # A parent chapeau can own the full target while its amendatory children
    # contain only the edits: ``Subsection (a)(1) of section 14701 ... is
    # amended—`` followed by several paragraph-level operations.  The parent
    # scope must thread to every child; resolving those leaves at section scope
    # would append/rewrite unrelated paragraphs.  The scope text is carried into
    # the operation provenance so the recovery remains auditable.
    body = (
        '<section identifier="/us/pl/116/900/dA/tV/stB/s511">'
        '<num value="511">SEC. 511. </num>'
        '<subsection identifier="/us/pl/116/900/dA/tV/stB/s511/a" role="instruction">'
        '<num value="a">(a) </num>'
        '<chapeau>Subsection (a)(1) of section 14701 of title 10, United States Code, '
        '<amendingAction type="amend">is amended</amendingAction>—</chapeau>'
        '<paragraph identifier="/us/pl/116/900/dA/tV/stB/s511/a/1">'
        '<num value="1">(1) </num><content>by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old one</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new one</quotedText>”.</content></paragraph>'
        '<paragraph identifier="/us/pl/116/900/dA/tV/stB/s511/a/2">'
        '<num value="2">(2) </num><content>by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old two</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new two</quotedText>”.</content></paragraph>'
        '</subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instructions = [
        item for item in report.instructions if "/s511/a/" in item.instruction_id
    ]
    assert len(instructions) == 2
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "14701"),
            ("subsection", "a"),
            ("paragraph", "1"),
        )
    )
    for instruction in instructions:
        assert instruction.target_address == expected
        assert instruction.operation is not None
        assert instruction.operation.target == expected
        assert RULE_EXPLICIT_SUBUNIT_SCOPE in instruction.operation.provenance_tags


def test_prior_sibling_scope_precedes_leaf_anchor() -> None:
    """A ``Such section`` branch composes its parent scope before leaf descent."""
    body = (
        '<section identifier="/us/pl/114/900/dA/tV/stF/s1051">'
        '<num value="1051">SEC. 1051. </num>'
        '<subsection identifier="/us/pl/114/900/dA/tV/stF/s1051/a" role="instruction">'
        '<num value="a">(a) </num>'
        '<chapeau><ref href="/us/usc/t10/s2576a">Section 2576a of title 10, '
        'United States Code</ref> is amended—</chapeau>'
        '<paragraph identifier="/us/pl/114/900/dA/tV/stF/s1051/a/1">'
        '<num value="1">(1) </num><content>by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old text</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new text</quotedText>”.</content></paragraph>'
        '</subsection>'
        '<subsection identifier="/us/pl/114/900/dA/tV/stF/s1051/b">'
        '<num value="b">(b) </num>'
        '<chapeau>Subsection (b) of such section is amended—</chapeau>'
        '<paragraph identifier="/us/pl/114/900/dA/tV/stF/s1051/b/1">'
        '<num value="1">(1) </num><content>in paragraph (3), by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>and</quotedText>” at the end;</content></paragraph>'
        '</subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instruction = next(
        item for item in report.instructions if item.instruction_id.endswith("/s1051/b/1")
    )
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2576a"),
            ("subsection", "b"),
            ("paragraph", "3"),
        )
    )
    assert instruction.target_address == expected
    assert instruction.operation is not None
    assert instruction.operation.target == expected
    assert RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING in instruction.operation.provenance_tags
    assert RULE_EXPLICIT_SUBUNIT_SCOPE in instruction.operation.provenance_tags


def test_explicit_singular_subunit_scope_accepts_named_parent_section() -> None:
    # PL 113-291 §916(a) says ``Subsection (a) of section 1501 of title 10 ...
    # is amended``.  The citation parser resolves section 1501, while the
    # singular scope recognizer owns the subsection descent.  Keeping the two
    # typed witnesses separate prevents a subsection replacement from widening
    # to the whole section and deleting untouched siblings.
    body = (
        '<section identifier="/us/pl/113/900/dA/tIX/stB/s916">'
        '<num value="916">SEC. 916. </num>'
        '<subsection identifier="/us/pl/113/900/dA/tIX/stB/s916/a" role="instruction">'
        '<num value="a">(a) </num>'
        '<content>Subsection (a) of section 1501 of title 10, United States Code, '
        '<amendingAction type="amend">is amended</amendingAction> to read as '
        'follows: <quotedContent><subsection><num value="a">“(a) </num>'
        '<content>Replacement responsibility for missing persons.</content>'
        '</subsection></quotedContent></content>'
        '</subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    assert len(report.instructions) == 1
    instr = report.instructions[0]
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "1501"),
            ("subsection", "a"),
        )
    )
    assert instr.target_address == expected
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.REPLACE
    assert instr.operation.target == expected
    assert RULE_EXPLICIT_SUBUNIT_SCOPE in instr.operation.provenance_tags


def test_explicit_subunit_scope_preserves_inherited_subsection_repeal() -> None:
    # A relative child repeal must refine the inherited section target.  The
    # source form ``Subsection (g) of such section is repealed`` is not an
    # amendment-to-read chapeau, but it still owns a typed subsection target;
    # inheriting only the section would let replay escalate the repeal and erase
    # every sibling in the section.
    body = (
        '<section identifier="/us/pl/114/900/dA/tXXVIII/stC/s2829E">'
        '<num value="2829E">SEC. 2829E. </num>'
        '<subsection identifier="/us/pl/114/900/dA/tXXVIII/stC/s2829E/a" '
        'role="instruction"><num value="a">(a) </num>'
        '<chapeau><ref href="/us/usc/t10/s2674">Section 2674 of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended'
        '</amendingAction>—</chapeau>'
        '<paragraph identifier="/us/pl/114/900/dA/tXXVIII/stC/s2829E/a/4">'
        '<num value="4">(4) </num><content>Subsection (g) of such section '
        '<amendingAction type="repeal">is repealed</amendingAction>.</content>'
        '</paragraph></subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instruction = next(
        item for item in report.instructions if item.instruction_id.endswith("/a/4")
    )
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2674"),
            ("subsection", "g"),
        )
    )
    assert instruction.target_address == expected
    assert instruction.operation is not None
    assert instruction.operation.action is StructuralAction.REPEAL
    assert instruction.operation.target == expected
    assert RULE_EXPLICIT_SUBUNIT_SCOPE in instruction.operation.provenance_tags


def test_sentence_parent_chapeau_refines_nested_text_patches_to_named_paragraph() -> None:
    """A sentence-qualified parent owns the typed paragraph, not its subsection."""
    body = (
        '<section identifier="/us/pl/116/900/dA/tV/stB/s512">'
        '<num value="512">SEC. 512. </num>'
        '<chapeau><ref href="/us/usc/t10/s14502/b">Section 14502(b) of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended'
        '</amendingAction>—</chapeau>'
        '<paragraph identifier="/us/pl/116/900/dA/tV/stB/s512/2">'
        '<num value="2">(2) </num><chapeau>in the first sentence of paragraph (3)—</chapeau>'
        '<subparagraph identifier="/us/pl/116/900/dA/tV/stB/s512/2/A">'
        '<num value="A">(A) </num><content>by '
        '<amendingAction type="delete">striking</amendingAction> “<quotedText>Such board</quotedText>” '
        'and <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>The special selection board</quotedText>”;</content></subparagraph>'
        '<subparagraph identifier="/us/pl/116/900/dA/tV/stB/s512/2/B">'
        '<num value="B">(B) </num><content>by '
        '<amendingAction type="delete">striking</amendingAction> “<quotedText>selection board</quotedText>” '
        'and <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>mandatory promotion board</quotedText>”.</content></subparagraph>'
        '</paragraph></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instructions = [
        item for item in report.instructions if "/s512/2/" in item.instruction_id
    ]
    assert len(instructions) == 2
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "14502"),
            ("subsection", "b"),
            ("paragraph", "3"),
        )
    )
    for instruction in instructions:
        assert instruction.target_address == expected
        assert instruction.operation is not None
        assert instruction.operation.target == expected
        assert RULE_SENTENCE_PARENT_SCOPE in instruction.operation.provenance_tags


def test_sentence_parent_scope_does_not_scan_quoted_operand_text() -> None:
    """A quoted phrase that mentions a sentence parent is not target authority."""
    body = (
        '<section identifier="/us/pl/116/900/dA/tV/stB/s512">'
        '<num value="512">SEC. 512. </num>'
        '<chapeau><ref href="/us/usc/t10/s14502/b">Section 14502(b) of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended'
        '</amendingAction>—</chapeau>'
        '<paragraph identifier="/us/pl/116/900/dA/tV/stB/s512/2">'
        '<num value="2">(2) </num><subparagraph identifier="/us/pl/116/900/dA/tV/stB/s512/2/A">'
        '<num value="A">(A) </num><content>by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>in the first sentence of paragraph (3)—</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>replacement</quotedText>”.</content></subparagraph>'
        '</paragraph></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instruction = report.instructions[0]
    assert instruction.target_address == LegalAddress(
        path=(("title", "10"), ("section", "14502"), ("subsection", "b"))
    )
    assert instruction.operation is not None
    assert RULE_SENTENCE_PARENT_SCOPE not in instruction.operation.provenance_tags


def test_flat_section_catchline_does_not_hide_explicit_subunit_scope() -> None:
    # Flat USLM sections carry ``SEC. N. heading.`` before the operative content.
    # The content still names a singular child, so target refinement must consume
    # that typed carrier rather than treating the whole section as the replacement
    # target (the real PL 113-291 §631 / 10 U.S.C. §2484 witness).
    body = (
        '<section identifier="/us/pl/113/900/dA/tVI/stD/s631">'
        '<num value="631">SEC. 631. </num>'
        '<heading>PROCUREMENT OF COMMERCIAL ITEMS.</heading>'
        '<content>Subsection (f) of section 2484 of title 10, United States Code, '
        '<amendingAction type="amend">is amended</amendingAction> to read as '
        'follows: <quotedContent>(f) Replacement procurement text.</quotedContent>'
        '</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    assert len(report.instructions) == 1
    instr = report.instructions[0]
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2484"),
            ("subsection", "f"),
        )
    )
    assert instr.target_address == expected
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.REPLACE
    assert instr.operation.target == expected
    assert RULE_EXPLICIT_SUBUNIT_SCOPE in instr.operation.provenance_tags


def test_nonpositive_href_preserves_direct_amending_subsection_scope() -> None:
    # Title 42 is a non-positive-law title, so direct USC targets first pass
    # through the Act-section resolver.  That resolver must not discard the
    # separately typed singular operand in ``by amending subsection (b)``.
    body = (
        '<section identifier="/us/pl/117/103/dW/tVI/s605/a/1">'
        '<num value="1">(1) </num>'
        '<content>in <ref href="/us/usc/t42/s11302">section 103 (42 U.S.C. 11302)</ref>, by '
        '<amendingAction type="amend">amending subsection (b) to read as follows</amendingAction>: '
        '<quotedContent><subsection><num value="b">“(b) </num>'
        '<content>Replacement subsection text.</content></subsection></quotedContent>'
        '</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42")
    instr = report.instructions[0]
    assert instr.target_address is None
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == (
        us_amendatory.NONPOSITIVE_CODE_PLACEMENT_NOT_WRITE_TARGET_RULE_ID
    )


def test_nonpositive_href_without_child_operand_stays_section_scoped() -> None:
    # Nearby whole-section amend-to-read prose has no singular child operand;
    # the non-positive resolver must leave its section target unchanged rather
    # than treating the payload's leading ``(b)`` as authorization to descend.
    body = (
        '<section identifier="/us/pl/117/103/dW/tVI/s605/a/1">'
        '<num value="1">(1) </num>'
        '<content><ref href="/us/usc/t42/s11302">Section 103 (42 U.S.C. 11302)</ref> '
        '<amendingAction type="amend">is amended</amendingAction> to read as follows: '
        '<quotedContent><subsection><num value="b">“(b) </num>'
        '<content>Replacement subsection text.</content></subsection></quotedContent>'
        '</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42")
    instr = report.instructions[0]
    assert instr.target_address is None
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == (
        us_amendatory.NONPOSITIVE_CODE_PLACEMENT_NOT_WRITE_TARGET_RULE_ID
    )


def test_explicit_scope_accepts_code_article_parenthetical() -> None:
    # A USC citation may carry an article parenthetical after ``United States
    # Code``.  It remains citation evidence, not an extra legal-address level;
    # the singular subsection scope must survive that bounded suffix.
    body = (
        '<section identifier="/us/pl/113/900/dA/tV/stD/s532">'
        '<num value="532">SEC. 532. </num>'
        '<heading>ORDERING OF DEPOSITIONS.</heading>'
        '<content>Subsection (a) of section 849 of title 10, United States Code '
        '(article 49 of the Uniform Code of Military Justice), '
        '<amendingAction type="amend">is amended</amendingAction> to read as '
        'follows: <quotedContent>(a)(1) Replacement deposition text.</quotedContent>'
        '</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = report.instructions[0]
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "849"),
            ("subsection", "a"),
        )
    )
    assert instr.target_address == expected
    assert instr.operation is not None
    assert instr.operation.target == expected
    assert RULE_EXPLICIT_SUBUNIT_SCOPE in instr.operation.provenance_tags


def test_explicit_singular_subunit_scope_accepts_compact_parent_chain() -> None:
    # PL 113-66 §503(a)(1) names ``Subparagraph (A) of section 638a(b)(2)``.
    # The compact parenthesized citation is a typed subsection/paragraph chain,
    # not a flat section label; preserve the final subparagraph target so the
    # bounded replacement cannot leave the old tail in its parent paragraph.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>(1) </num>'
        "<content>"
        'Subparagraph (A) of <ref href="/us/usc/t10/s638a">section 638a(b)(2) of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> by striking '
        '“<quotedText>would be subject to</quotedText>” and all that follows through '
        '“<quotedText>two or more times)</quotedText>” and inserting '
        '“<quotedText>have failed of selection for promotion at least one time</quotedText>”.'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    assert len(report.instructions) == 1
    instr = report.instructions[0]
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "638a"),
            ("subsection", "b"),
            ("paragraph", "2"),
            ("subparagraph", "a"),
        )
    )
    assert instr.target_address == expected
    assert instr.operation is not None
    assert instr.operation.target == expected
    assert RULE_EXPLICIT_SUBUNIT_SCOPE in instr.operation.provenance_tags


def test_explicit_singular_subunit_scope_accepts_compact_child_chain_of_such_section():
    # A sibling amendatory chapeau may say ``Subsection (e)(2) of such section``
    # rather than spelling the paragraph as a separate ``of`` phrase.  The
    # compact suffix is still a typed subsection/paragraph descent and must not
    # widen the nested strike/insert to the whole section.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/a" role="instruction">'
        '<num value="a">(a) </num><content>'
        '<ref href="/us/usc/t10/s407">Section 407 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction>—</content>'
        "</subsection>"
        '<subsection identifier="/us/pl/116/900/s1/b" role="instruction">'
        '<num value="b">(b) </num><chapeau>Subsection (e)(2) of such section '
        '<amendingAction type="amend">is amended</amendingAction>—</chapeau>'
        '<paragraph identifier="/us/pl/116/900/s1/b/1"><num value="1">(1) </num>'
        '<content>by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>and includes</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>small arms</quotedText>”.</content></paragraph>'
        "</subsection></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = next(item for item in report.instructions if item.instruction_id.endswith("/b/1"))
    assert instr.target_address == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "407"),
            ("subsection", "e"),
            ("paragraph", "2"),
        )
    )
    assert instr.operation is not None
    assert RULE_EXPLICIT_SUBUNIT_SCOPE in instr.operation.provenance_tags


def test_redesignated_such_section_scope_refines_inherited_target() -> None:
    # Real-corpus witness: PL 117-81 §351(c) says ``Subsection (e) of such
    # section, as redesignated by subsection (b)(2), is amended``.  The
    # converter exposes the enclosing section href on the parent instruction;
    # the lineage clause qualifies the parent but does not authorize a
    # whole-section replacement.  Preserve the singular subsection target.
    body = (
        '<section identifier="/us/pl/117/900/dA/tIII/stE/s351">'
        '<num value="351">SEC. 351. </num>'
        '<subsection identifier="/us/pl/117/900/dA/tIII/stE/s351/a" role="instruction">'
        '<num value="a">(a) </num>'
        '<chapeau><ref href="/us/usc/t10/s2926">Section 2926 of title 10, '
        'United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction>—</chapeau>'
        '<subsection identifier="/us/pl/117/900/dA/tIII/stE/s351/a/c" role="instruction">'
        '<num value="c">(c) </num>'
        '<heading>Modifications to Operational Energy Strategy.—</heading>'
        '<content>Subsection (e) of such section, as redesignated by subsection '
        '(b)(2), <amendingAction type="amend">is amended</amendingAction> to read '
        'as follows: <quotedContent><subsection><num value="e">“(e) </num>'
        '<content>New operational energy policy.</content></subsection>'
        '</quotedContent></content>'
        '</subsection></subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = report.instructions[0]

    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2926"),
            ("subsection", "e"),
        )
    )
    assert instr.target_address == expected
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.REPLACE
    assert instr.operation.target == expected
    assert RULE_EXPLICIT_SUBUNIT_SCOPE in instr.operation.provenance_tags


def test_explicit_scope_does_not_strip_unowned_amendment_lineage() -> None:
    # ``as amended by`` is not the narrow redesignation qualifier owned by this
    # scope parser.  Keep the phrase unresolved rather than treating arbitrary
    # historical prose as permission to refine a target.
    assert (
        us_amendatory._parse_explicit_subunit_scope(
            "Subsection (e) of such section, as amended by subsection (b), "
            "is amended"
        )
        is None
    )


def test_plural_subunit_operand_is_not_promoted_to_explicit_target_scope():
    # Negative control: plural operands belong to the redesignation/strike
    # recognizers.  They must not be collapsed to the first paragraph as a target
    # merely because the words resemble the singular scope family.
    inherited = LegalAddress(path=(("title", "10"), ("section", "7448")))
    address, status = _resolve_target(
        "",
        "",
        raw_text="(1) Paragraphs (2) and (3) are amended",
        inherited_address=inherited,
    )
    assert status == "inherited"
    assert address == inherited


def test_plaw_117_177_strike_insert_off_title_11_is_needs_review_with_finding():
    # Targets title 18, not 11: resolvable, but withheld from Title-11 scope.
    report = lower_plaw_amendatory(_read("PLAW-117publ177.xml"))
    instr = report.instructions[0]
    assert instr.action == "strike_insert"
    assert instr.instruction_status == "needs_review"
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.TEXT_PATCH
    assert instr.target_address is not None
    assert instr.target_address.path[0] == ("title", "18")
    assert instr.finding is not None
    assert instr.finding.rule_id == NON_TITLE_TARGET_RULE_ID


def test_proof_title_parameter_accepts_on_title_op_without_off_title_finding():
    # §1.1 audit: lower_plaw_amendatory previously hardcoded Title 11 in the
    # on-title-scope check, marking any op whose resolved address targeted a
    # different title as needs_review with NON_TITLE_TARGET_RULE_ID. With the
    # non-positive-law Title 42 ACA bench corpus that produced 1,258 spurious
    # finding-noise rows for ops that DO target the proof title.
    #
    # proof_title parameter threads the proof-scope through: a Title-42 target
    # under proof_title="42" is accepted (NO NON_TITLE_TARGET finding); under
    # the default proof_title="11" the same op is needs_review + finding.
    body = (
        '<section identifier="/us/pl/117/900/s1"><num value="1">SEC. 1. </num>'
        "<heading>Amendment.</heading>"
        '<content><ref href="/us/usc/t42/s10403">Section 10403 of title 42, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>”.</content></section>'
    )
    plaw = _synthetic_plaw_with_title(
        "To amend title 42, United States Code, ...", body
    )
    # Default proof_title="11": the on-title-42 op is mis-flagged as off-title.
    report_default = lower_plaw_amendatory(plaw)
    instr_default = report_default.instructions[0]
    assert instr_default.target_address == LegalAddress(
        path=(("title", "42"), ("section", "10403"))
    )
    assert instr_default.instruction_status == "needs_review"
    assert instr_default.finding is not None
    assert instr_default.finding.rule_id == NON_TITLE_TARGET_RULE_ID

    # proof_title="42": the SAME op is accepted on proof title, no finding.
    report_proof_42 = lower_plaw_amendatory(plaw, proof_title="42")
    instr_42 = report_proof_42.instructions[0]
    assert instr_42.target_address == instr_default.target_address
    assert instr_42.instruction_status == "accepted"
    assert instr_42.finding is None


# ---------------------------------------------------------------------------
# Lowering robustness fixes (F5 action/operand, F1/F4 significant edge chars)
# ---------------------------------------------------------------------------


def test_insert_after_classifies_and_assigns_operands_at_the_anchor():
    # "inserting 'X' after 'Y'" with NO striking is an insert-after, not a
    # strike_insert: the anchor "Y" drives the match, X is appended after it.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>, based on reasonable due diligence,</quotedText>” "
        "after “<quotedText>may</quotedText>”.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_AFTER
    op = instr.operation
    assert op is not None and op.text_patch is not None
    # anchor is the match; inserted clause is appended AFTER it (not inverted).
    assert op.text_patch.selector.match_text == "may"
    assert op.text_patch.replacement == "may, based on reasonable due diligence,"


def test_insert_after_following_order_keeps_anchor_before_inserted_quote():
    # PL 113-66 §1072(a)(1)(B): the after-anchor following form names the
    # anchor first. The typed patch must preserve that source order rather than
    # swapping the two quoted operands.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> after '
        '“<quotedText>Secretary of Defense</quotedText>” the following: '
        '“<quotedText>, in consultation with the Director of National Intelligence '
        'and the Secretary of Commerce,</quotedText>”.</content></section>'
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.witness_rule_id == RULE_INSERT_AFTER
    patch = _patch(instr)
    assert patch.selector.match_text == "Secretary of Defense"
    assert patch.replacement == (
        "Secretary of Defense, in consultation with the Director of National "
        "Intelligence and the Secretary of Commerce,"
    )


def test_insert_after_word_anchor_preserves_boundary_space():
    # 10:1161 (PL 114-328 §507): "inserting 'or the Secretary…,' after 'President'".
    # The OLRC body renders 'President or the Secretary…' — a single boundary space
    # joins the anchor word to the inserted phrase. Concatenating them naively
    # ('Presidentor the Secretary…') is the dominant US-frontend residual; the join
    # restores the genuine inter-word space the enacted result carries.
    body = (
        '<section identifier="/us/pl/114/328/s507"><num value="507">SEC. 507. </num>'
        '<content><ref href="/us/usc/t11/s1161/b">Section 1161(b) of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>or the Secretary of Defense,</quotedText>” after "
        "“<quotedText>President</quotedText>”.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    op = report.instructions[0].operation
    assert op is not None and op.text_patch is not None
    assert op.text_patch.selector.match_text == "President"
    assert op.text_patch.replacement == "President or the Secretary of Defense,"


def test_insert_after_word_anchor_space_for_air_force_space_force():
    # 10:9203-class: "inserting 'or the Space Force' after 'the Air Force'" → the
    # OLRC body reads 'the Air Force or the Space Force'.
    body = (
        '<section identifier="/us/pl/118/22/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s9203">Section 9203 of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>or the Space Force</quotedText>” after "
        "“<quotedText>the Air Force</quotedText>”.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    op = report.instructions[0].operation
    assert op is not None and op.text_patch is not None
    assert op.text_patch.replacement == "the Air Force or the Space Force"


def test_insert_after_does_not_invent_a_space_at_a_punctuation_junction():
    # When the inserted phrase OPENS with attaching punctuation (a comma), the OLRC
    # body binds it directly to the anchor word with NO separating space:
    # '…trade or business' + ', and' → '…trade or business, and' (never '… , and').
    # This guards the boundary-space fix from inventing spaces the enacted text does
    # not contain.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>, and</quotedText>” after "
        "“<quotedText>business</quotedText>”.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    op = report.instructions[0].operation
    assert op is not None and op.text_patch is not None
    assert op.text_patch.replacement == "business, and"


def test_join_insert_after_boundary_rule_is_data_backed():
    # Word↔word and word↔open-bracket junctions take a single space (a fresh token is
    # spliced into running prose). Attaching punctuation and pre-supplied edge
    # whitespace take NONE — the join never doubles or invents a separator.
    assert _join_insert_after("section 310", "or 351") == "section 310 or 351"
    assert _join_insert_after("opportunities", "(including X)") == "opportunities (including X)"
    assert _join_insert_after("business", ", and") == "business, and"  # punct → no space
    assert _join_insert_after("clause", " (i)") == "clause (i)"  # insert already spaced
    assert _join_insert_after("(", "subsection") == "(subsection"  # anchor opens bracket → no space
    assert _join_insert_after("word", "") == "word"
    # Terminal punctuation on the anchor side ends a token; the next clause still
    # needs a separating space (38:4303: "Public Health Service," + "System members").
    assert _join_insert_after("Public Health Service,", "System members") == "Public Health Service, System members"
    assert _join_insert_after("Service;", "and a period") == "Service; and a period"
    assert _join_insert_after("Service.", "And next") == "Service. And next"

def test_quoted_text_prunes_inline_page_stamps():
    # govinfo injects <page> stamps inside <quotedText>; the page number is editorial
    # pagination, not enacted text, and must not leak into the materialized clause.
    body = (
        '<section identifier="/us/pl/114/326/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t38/s4303">Section 4303</ref> is amended by '
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText><page identifier=\"/us/stat/130/1973\">130 STAT. 1973</page>"
        "inserted clause.</quotedText>” after “<quotedText>anchor</quotedText>”.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    op = report.instructions[0].operation
    assert op is not None and op.text_patch is not None
    assert "130 STAT" not in (op.text_patch.replacement or "")
    assert "inserted clause" in (op.text_patch.replacement or "")

def test_insert_before_word_anchor_places_payload_before_anchor():
    # 38:7309 (PL 114-58 §601(22)): "inserting 'the' before 'Veterans Health
    # Administration'" must yield "the Veterans Health Administration", not the
    # after-anchor order "Veterans Health Administration the".
    body = (
        '<section identifier="/us/pl/114/58/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t38/s7309/c/1">Section 7309(c)(1) of title 38, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>the</quotedText>” before "
        "“<quotedText>Veterans Health Administration</quotedText>”.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_BEFORE
    op = instr.operation
    assert op is not None and op.text_patch is not None
    assert op.text_patch.selector.match_text == "Veterans Health Administration"
    assert op.text_patch.replacement == "the Veterans Health Administration"


def test_insert_before_word_anchor_without_markup_space_still_uses_phrase_patch():
    # USLM's inline quotedText serialization can place the direction immediately
    # after the closing quote (``</quotedText>\u201dbefore\u201c``).  That spacing is
    # editorial XML surface, not a different legal construction: the typed
    # insertion must still preserve the anchor and lower to a phrase patch.
    body = (
        '<section identifier="/us/pl/113/66/dA/tXVII/stA/s1704/1">'
        '<num value="1">(1) </num><content>'
        'Section 846 of title 10, United States Code is amended by '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>(a) Opportunity To Obtain Witnesses and Other Evidence.—'
        '</quotedText>”before “<quotedText>The trial counsel</quotedText>”.'
        '</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = report.instructions[0]
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_BEFORE
    assert instr.finding is None
    op = instr.operation
    assert op is not None and op.text_patch is not None
    assert op.text_patch.selector.match_text == "The trial counsel"
    assert op.text_patch.replacement == (
        "(a) Opportunity To Obtain Witnesses and Other Evidence.—The trial counsel"
    )


def test_join_insert_before_uses_insert_lead_boundary():
    # The boundary rule applies to (inserted text) + (anchor text), so attaching
    # punctuation on the inserted side stays attached and wordword still gets one
    # separating space.
    assert _join_insert_before("the Secretary", ", and") == ", and the Secretary"
    assert _join_insert_before("the Secretary", "or") == "or the Secretary"
    assert _join_insert_before("subsection", "(i)") == "(i) subsection"


def test_sidenote_ref_is_not_treated_as_amendatory_target():
    # 38:117 (PL 114-315 §601(a)): the target is named in the prose as
    # "Section 117(c)" without "of title N"; the title comes from the publisher
    # sidenote ref. The sidenote ref must NOT hijack the target onto the bare
    # section (it would drop the "(c)" scope and insert the new paragraph at
    # section level). The operation must target subsection (c), and section
    # classification must be recorded in provenance.
    body = (
        '<section identifier="/us/pl/114/315/s601"><num value="601">SEC. 601. </num>'
        '<sidenote><p><ref href="/us/usc/t38/s117">38 USC 117</ref>.</p></sidenote>'
        '<subsection identifier="/us/pl/114/315/s601/a"><num value="a">(a) </num>'
        '<heading>In General.</heading>'
        '<content>Section 117(c) <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="add">adding</amendingAction> at the end the following new paragraph:'
        '<quotedContent><paragraph><num value="7">“(7) </num>'
        '<content>Veterans Health Administration, Medical Community Care.</content></paragraph>'
        '</quotedContent>.</content></subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "add_at_end"
    assert instr.witness_rule_id == RULE_ADD_AT_END
    op = instr.operation
    assert op is not None
    assert op.target.path == (("title", "38"), ("section", "117"), ("subsection", "c"))
    assert op.payload is not None
    assert "(7) Veterans Health Administration, Medical Community Care" in (op.payload.text or "")
    assert TARGET_TITLE_FROM_SECTION_CLASSIFICATION in op.provenance_tags


def test_insert_before_parsing_does_not_disturb_after_direction():
    # Ensure the parser still detects "after" direction and emits the existing rule id.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>, based on reasonable due diligence,</quotedText>” "
        "after “<quotedText>may</quotedText>”.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_INSERT_AFTER
    op = instr.operation
    assert op is not None and op.text_patch is not None
    assert op.text_patch.replacement == "may, based on reasonable due diligence,"



def test_compound_strike_insert_with_block_node_is_held_out_not_corrupted():
    # 26:6050I (PL 117-58 §80603(b)(3)): a positional compound — strike 'and' at the
    # end of paragraph (1), strike the period at the end of paragraph (2) and insert
    # ', and', AND insert after paragraph (2) a whole new paragraph block. The naive
    # 2-operand text_replace grabs strike 'and' / insert ', and' and applies ', and'
    # after an existing comma ('business,, and') while dropping the block. We refuse
    # it as a typed residual rather than emit a corrupt patch.
    body = (
        '<section identifier="/us/pl/117/58/s80603"><num value="80603">SEC. 80603. </num>'
        '<content><ref href="/us/usc/t11/s6050I">Section 6050I(d) of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>and</quotedText>” at the end of paragraph (1), by "
        '<amendingAction type="delete">striking</amendingAction> the period at the end '
        'of paragraph (2) and <amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>, and</quotedText>”, and by "
        '<amendingAction type="insert">inserting</amendingAction> after paragraph (2) '
        'the following new paragraph:<quotedContent><paragraph><num value="3">“(3) </num>'
        "<content>any digital asset.”</content></paragraph></quotedContent>.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "strike_insert"
    assert instr.operation is None  # no corrupt phrase swap emitted
    assert instr.finding is not None
    assert instr.finding.rule_id == COMPOUND_STRIKE_INSERT_FINDING_RULE_ID


def test_structural_compound_subparagraph_strike_and_insert_is_atomic():
    # PL 116-25 §1205(a) is the narrow positive family: a quoted child-level
    # strike, followed by a typed sibling splice.  The enclosing paragraph must
    # remain the host; only subparagraph (C) is patched and the new (E)/(F)
    # payload is inserted after (D), all under one atomic group.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t26/s6306/d/3">Section 6306(d)(3) of title 26, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>or</quotedText>” at the end of subparagraph (C) and by '
        '<amendingAction type="insert">inserting</amendingAction> after subparagraph (D) '
        'the following new subparagraphs:<quotedContent>'
        '<subparagraph><num value="E">“(E) </num><content>New E.</content></subparagraph>'
        '<subparagraph><num value="F">“(F) </num><content>New F.</content></subparagraph>'
        '</quotedContent>.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="26")
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_STRUCTURAL_COMPOUND
    assert instr.finding is None
    ops = tuple(op for op in (instr.operation, *instr.extra_operations) if op is not None)
    assert [op.action for op in ops] == [StructuralAction.TEXT_PATCH, StructuralAction.INSERT]
    assert ops[0].target == LegalAddress(
        path=(
            ("title", "26"),
            ("section", "6306"),
            ("subsection", "d"),
            ("paragraph", "3"),
            ("subparagraph", "C"),
        )
    )
    assert ops[0].text_patch is not None
    assert ops[0].text_patch.selector.match_text == "or"
    assert ops[1].target.path[-1] == ("subparagraph", "E")
    assert ops[1].anchor is not None
    assert ops[1].anchor.path[-1] == ("subparagraph", "D")
    assert ops[0].group_id == ops[1].group_id
    assert ops[1].payload is not None
    assert [child.label for child in ops[1].payload.children] == ["E", "F"]


def test_structural_compound_nested_subclause_period_and_insert_is_atomic():
    # The nested labels in PL 116-94 §103 arrive as ``clause (ii)(I)`` with no
    # space before the child label.  The typed recognizer must retain both
    # subclause targets, replace only the terminal period, and insert (III);
    # paragraph-level compounds remain on the residual lane above.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t30/s1232/h/2/C">Section 1232(h)(2)(C) of title 30, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>and</quotedText>” at the end of clause (ii)(I), by '
        '<amendingAction type="delete">striking</amendingAction> the period at the end of '
        'clause (ii)(II) and <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>; and</quotedText>”, and by '
        '<amendingAction type="insert">inserting</amendingAction> after clause (ii)(II) '
        'the following new subclause:<quotedContent><subclause>'
        '<num value="III">“(III) </num><content>New III.</content></subclause>'
        '</quotedContent>.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="30")
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_STRUCTURAL_COMPOUND
    assert instr.finding is None
    ops = tuple(op for op in (instr.operation, *instr.extra_operations) if op is not None)
    assert [op.action for op in ops] == [
        StructuralAction.TEXT_PATCH,
        StructuralAction.TEXT_PATCH,
        StructuralAction.INSERT,
    ]
    assert ops[0].target.path[-1] == ("subclause", "I")
    assert ops[1].target.path[-1] == ("subclause", "II")
    assert ops[1].text_patch is not None
    assert ops[1].text_patch.selector.occurrence_mode == "Last"
    assert ops[1].text_patch.replacement == "; and"
    assert ops[2].target.path[-1] == ("subclause", "III")
    assert ops[2].anchor is not None
    assert ops[2].anchor.path[-1] == ("subclause", "II")
    assert len({op.group_id for op in ops}) == 1


def test_structural_compound_subclause_redesignation_is_grouped_in_source_order():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t26/s7803/c/2/B/ii">Section 7803(c)(2)(B)(ii) '
        'of title 26, United States Code</ref>, <amendingAction type="amend">is '
        'amended</amendingAction> by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>and</quotedText>” at the end of subclause (XI), by '
        '<amendingAction type="redesignate">redesignating</amendingAction> subclause '
        '(XII) as subclause (XIII), and by <amendingAction type="insert">inserting'
        '</amendingAction> after subclause (XI) the following new subclause:'
        '<quotedContent><subclause><num value="XII">“(XII) </num>'
        '<content>New XII.</content></subclause></quotedContent>.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="26")
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_STRUCTURAL_COMPOUND
    assert instr.finding is None
    ops = tuple(op for op in (instr.operation, *instr.extra_operations) if op is not None)
    assert [op.action for op in ops] == [
        StructuralAction.TEXT_PATCH,
        StructuralAction.RENUMBER,
        StructuralAction.INSERT,
    ]
    assert ops[0].target.path[-1] == ("subclause", "XI")
    assert ops[1].target.path[-1] == ("subclause", "XII")
    assert ops[1].destination is not None
    assert ops[1].destination.path[-1] == ("subclause", "XIII")
    assert ops[2].target.path[-1] == ("subclause", "XII")
    assert len({op.group_id for op in ops}) == 1


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_structural_compound_witnesses_lower_as_typed_atomic_groups():
    # Canonical witnesses: PL 116-25 §§1205(a) and 1301(b)(3)(B) exercise the
    # subparagraph/subclause quoted-child and redesignation variants; PL 116-94
    # §103/3 exercises the no-space nested labels plus terminal-period patch.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        pl25 = read_plaw(archive, 116, 25)
        pl94 = read_plaw(archive, 116, 94)
    finally:
        archive.close()
    assert pl25 is not None and pl94 is not None
    report25 = lower_plaw_amendatory(pl25, statute_id="PL 116-25", proof_title="26")
    report94 = lower_plaw_amendatory(pl94, statute_id="PL 116-94", proof_title="30")

    first = next(item for item in report25.instructions if item.instruction_id.endswith("/s1205/a"))
    first_ops = tuple(op for op in (first.operation, *first.extra_operations) if op is not None)
    assert first.witness_rule_id == RULE_STRIKE_INSERT_STRUCTURAL_COMPOUND
    assert first.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert first.finding is not None
    assert first.finding.rule_id == APPLICABILITY_AT_ENACTMENT_RULE_ID
    assert [op.action for op in first_ops] == [StructuralAction.TEXT_PATCH, StructuralAction.INSERT]
    assert first_ops[0].target.path[-1] == ("subparagraph", "C")
    assert first_ops[1].target.path[-1] == ("subparagraph", "E")
    assert first_ops[1].payload is not None
    assert [child.label for child in first_ops[1].payload.children] == ["E", "F"]

    redesignated = next(
        item for item in report25.instructions if item.instruction_id.endswith("/s1301/b/3/B")
    )
    redesignated_ops = tuple(
        op for op in (redesignated.operation, *redesignated.extra_operations) if op is not None
    )
    assert redesignated.witness_rule_id == RULE_STRIKE_INSERT_STRUCTURAL_COMPOUND
    assert redesignated.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert [op.action for op in redesignated_ops] == [
        StructuralAction.TEXT_PATCH,
        StructuralAction.RENUMBER,
        StructuralAction.INSERT,
    ]
    assert redesignated_ops[0].target.path[-1] == ("subclause", "XI")
    assert redesignated_ops[1].target.path[-1] == ("subclause", "XII")
    assert redesignated_ops[1].destination is not None
    assert redesignated_ops[1].destination.path[-1] == ("subclause", "XIII")
    assert redesignated_ops[2].target.path[-1] == ("subclause", "XII")
    assert len({op.group_id for op in redesignated_ops}) == 1

    nested = next(item for item in report94.instructions if item.instruction_id.endswith("/s103/3"))
    nested_ops = tuple(op for op in (nested.operation, *nested.extra_operations) if op is not None)
    assert nested.witness_rule_id == RULE_STRIKE_INSERT_STRUCTURAL_COMPOUND
    assert nested.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert nested.finding is None
    assert [op.action for op in nested_ops] == [
        StructuralAction.TEXT_PATCH,
        StructuralAction.TEXT_PATCH,
        StructuralAction.INSERT,
    ]
    assert [op.target.path[-1] for op in nested_ops] == [
        ("subclause", "I"),
        ("subclause", "II"),
        ("subclause", "III"),
    ]
    assert nested_ops[1].text_patch is not None
    assert nested_ops[1].text_patch.replacement == "; and"
    assert len({op.group_id for op in nested_ops}) == 1


def _patch(instr):
    op = instr.operation
    assert op is not None and op.text_patch is not None
    return op.text_patch


def test_sibling_subsections_split_so_striking_does_not_bleed_into_insert_after():
    # SEC. 3 carries TWO subsection instructions: (a) is an insert-after, (b) is a
    # strike-and-insert. They must NOT be merged into one unit (else (b)'s
    # "striking" mis-classifies (a) as strike_insert with inverted operands — F5).
    body = (
        '<section identifier="/us/pl/116/900/s3"><num value="3">SEC. 3. </num>'
        '<subsection identifier="/us/pl/116/900/s3/a" role="instruction">'
        '<num value="a">(a) </num><content>'
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>, due diligence,</quotedText>” after "
        "“<quotedText>may</quotedText>”.</content></subsection>"
        '<subsection identifier="/us/pl/116/900/s3/b" role="instruction">'
        '<num value="b">(b) </num><content>'
        '<ref href="/us/usc/t11/s101/18">Section 101(18) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>$10,000</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>$25,000</quotedText>”.</content></subsection>"
        "</section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    by_target = {i.target_phrase.split(" of ")[0]: i for i in report.instructions}
    a = by_target["Section 547(b)"]
    assert a.action == "insert_after"
    assert _patch(a).selector.match_text == "may"
    b = by_target["Section 101(18)"]
    assert b.action == "strike_insert"
    # strike_insert operand order: struck text matches, inserted text replaces.
    assert _patch(b).selector.match_text == "$10,000"
    assert _patch(b).replacement == "$25,000"


def test_strike_insert_operand_order_struck_matches_inserted_replaces():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101/18">Section 101(18) of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>$3,237,000</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>$10,000,000</quotedText>”.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_INSERT
    assert _patch(instr).selector.match_text == "$3,237,000"
    assert _patch(instr).replacement == "$10,000,000"


# ---------------------------------------------------------------------------
# Target operand mis-extraction: a <ref> / prose target buried INSIDE a quoted
# operand (the struck/inserted literal) must NOT hijack the amendment target.
# ---------------------------------------------------------------------------


def _ref_unit(xml_fragment: str) -> ET.Element:
    """Parse a standalone USLM unit fragment (namespaced) for ref-scan unit tests."""
    return ET.fromstring(f'<content xmlns="{_USLM_NS}">{xml_fragment}</content>')


def test_first_usc_ref_skips_a_ref_inside_a_quoted_operand():
    # The ONLY usc ref lives inside <quotedText> (it is the inserted literal's own
    # cross-citation, not the amendment target). _first_usc_ref must return nothing.
    unit = _ref_unit(
        'by <amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>subparagraphs (A), (B), and (C) of "
        '<ref href="/us/usc/t10/s2313/a/2">section 2313(a)(2) of title 10, '
        "United States Code</ref>, and</quotedText>” before "
        "“<quotedText>subsection (b) of section 2313</quotedText>”"
    )
    assert _first_usc_ref(unit) == ("", "")


def test_first_usc_ref_prefers_the_unquoted_target_over_a_quoted_cross_ref():
    # A genuine target ref (outside quotes) is still returned, even when a later
    # quoted operand carries its own usc cross-ref.
    unit = _ref_unit(
        '<ref href="/us/usc/t11/s507/d">Section 507(d) of title 11, United States '
        'Code</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText><ref href="/us/usc/t10/s7222">section 7222 of title 10, '
        "United States Code</ref></quotedText>”."
    )
    phrase, href = _first_usc_ref(unit)
    assert href == "/us/usc/t11/s507/d"
    assert phrase.startswith("Section 507(d)")


def test_quoted_cross_ref_does_not_hijack_target_onto_operands_cited_section():
    # PL 114-328 §896(2)(A) form: "inserting '...section 2313(a)(2) of title 10...'
    # before '...'" amends a free-standing Act note; the title-10 ref is INSIDE the
    # inserted literal. The old lowering hijacked the target onto title-10 §2313;
    # the corrected lowering resolves NO target → typed residual (no false title-10
    # op materialized against §2313). Prime Directive: a target we cannot extract
    # stays a visible residual, never guessed.
    body = (
        '<section identifier="/us/pl/114/328/s896"><num value="896">SEC. 896. </num>'
        '<subparagraph identifier="/us/pl/114/328/s896/2/A" role="instruction">'
        '<num value="A">(A) </num><content>by '
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>subparagraphs (A), (B), and (C) of "
        '<ref href="/us/usc/t10/s2313/a/2">section 2313(a)(2) of title 10, '
        "United States Code</ref>, and</quotedText>” before "
        "“<quotedText>subsection (b) of section 2313</quotedText>”; and"
        "</content></subparagraph></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.target_address is None
    assert instr.operation is None
    assert instr.instruction_status == "unsupported"
    assert instr.finding is not None
    assert instr.finding.rule_id == TARGET_UNRESOLVED_FINDING_RULE_ID


def test_quoted_strike_operand_cross_ref_does_not_hijack_off_a_named_act_parent():
    # PL 115-232 §809(h)(2) form: parent amends "Section 2055(g) of the Internal
    # Revenue Code of 1986"; the leaf strikes a quoted "section 7222 of title 10"
    # literal. The title-10 ref is the STRUCK literal, not the target. The IRC
    # parent prose carries no "of title N" form, so the corrected lowering leaves
    # the unit unresolved (a typed residual), never a title-10 §7222 op.
    body = (
        '<section identifier="/us/pl/115/232/s809"><num value="809">SEC. 809. </num>'
        '<paragraph identifier="/us/pl/115/232/s809/h/2" role="instruction">'
        '<num value="2">(2) </num>'
        "<chapeau>Section 2055(g) of the Internal Revenue Code of 1986 "
        '<amendingAction type="amend">is amended</amendingAction>—</chapeau>'
        '<subparagraph identifier="/us/pl/115/232/s809/h/2/A" role="instruction">'
        '<num value="A">(A) </num><content>in paragraph (4), by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText><ref href="/us/usc/t10/s7222">section 7222 of title 10, '
        "United States Code</ref></quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText><ref href="/us/usc/t10/s8622">section 8622 of title 10, '
        "United States Code</ref></quotedText>”;</content></subparagraph>"
        "</paragraph></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    leaf = next(i for i in report.instructions if i.instruction_id.endswith("/s809/h/2/A"))
    assert leaf.target_address is None
    assert leaf.finding is not None
    assert leaf.finding.rule_id == TARGET_UNRESOLVED_FINDING_RULE_ID


def test_add_at_end_quoted_block_sidenote_ref_does_not_become_the_target():
    # An add-at-end whose quoted new-section block carries a marginal <sidenote>
    # pin-cite ("38 USC 7413") INSIDE the <quotedContent>: that ref is in the
    # inserted payload, never the amendment target. The unit's own target is the
    # chapeau "Subchapter I of chapter 74" (no pinnable USC section) → the ref must
    # not hijack the target onto §7413; the unit stays a typed residual.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>Subchapter I of chapter 74 "
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="add">adding</amendingAction> at the end the '
        'following new section:<quotedContent><section><num value="7413">'
        '“§ 7413.</num><heading><sidenote><p class="fontsize8">'
        '<ref href="/us/usc/t38/s7413">38 USC 7413</ref>.</p></sidenote> '
        "Treatment of podiatrists</heading></section></quotedContent>"
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.target_address is None
    assert instr.finding is not None
    assert instr.finding.rule_id == TARGET_UNRESOLVED_FINDING_RULE_ID


def test_genuinely_absent_operand_stays_a_typed_residual_not_guessed():
    # A real, unquoted title-11 strike whose anchor is correctly extracted. The
    # operand IS the genuine quoted literal; the dry-run (not lowering) decides
    # presence. Lowering must produce the op with the EXACT quoted operand, never a
    # substitute — proving the fix does not strip a legitimate quoted strike.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101/18">Section 101(18) of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>a phrase that does not occur</quotedText>”.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "strike"
    assert instr.operation is not None
    assert _patch(instr).selector.match_text == "a phrase that does not occur"
    assert instr.target_address is not None
    assert instr.target_address.path[0] == ("title", "11")


def test_quoted_text_preserves_significant_leading_space():
    # A genuine leading space INSIDE the quotedText literal must survive lowering
    # (F1 case i). Only internal formatting whitespace is collapsed.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s507/d">Section 507(d) of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText> excluding subparagraph (F)</quotedText>” after "
        "“<quotedText>(a)(8)</quotedText>”.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    patch = _patch(report.instructions[0])
    # match = anchor "(a)(8)"; replacement keeps the literal's leading space.
    assert patch.selector.match_text == "(a)(8)"
    assert patch.replacement == "(a)(8) excluding subparagraph (F)"


def test_add_at_end_payload_preserves_terminal_period_inside_quoted_block():
    # The terminal period lives INSIDE the quoted block; the enclosing curly quotes
    # are peeled but the period survives (F4). Leading "(d)" is kept; no leading quote.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s366">Section 366 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="add">adding</amendingAction> at the end the '
        'following:<quotedContent><subsection><num value="d">“(d) </num>'
        "<content>a payment becomes due.”</content></subsection>"
        "</quotedContent>.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "add_at_end"
    assert instr.witness_rule_id == RULE_ADD_AT_END
    assert instr.operation is not None
    payload = instr.operation.payload
    assert payload is not None
    assert payload.text.startswith("(d) ")
    assert payload.text.endswith("a payment becomes due.")
    assert "“" not in payload.text and "”" not in payload.text


def test_add_at_end_payload_prunes_editorial_sidenotes_and_page_stamps():
    # govinfo interleaves the legislative-counsel marginal sidenotes ("Time
    # period.", "Definitions.") as small-font <p class="...fontsize8"> elements and
    # the Statutes-at-Large page stamps as <page> elements INSIDE the quotedContent.
    # These are editorial, never enacted statutory text — the materialized payload
    # must NOT contain them (the OLRC consolidated Code does not render them).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s1329">Section 1329 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="add">adding</amendingAction> at the end the '
        'following:<quotedContent><subsection><num value="d">“(d) </num>'
        '<paragraph><num value="2">(2) </num>'
        '<p class="leftAlign firstIndent0 fontsize8">Time period.</p>'
        "<content>A plan modified under paragraph (1)"
        '<page identifier="/us/stat/134/3219">134 STAT. 3219</page>'
        " may not provide for payments.</content></paragraph>"
        "</subsection></quotedContent>.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.operation is not None
    payload = instr.operation.payload
    assert payload is not None
    # The marginal sidenote and the page stamp are pruned; the statutory body
    # survives verbatim (including the paragraph enumerator and its content).
    assert "Time period." not in payload.text
    assert "134 STAT." not in payload.text
    assert "(2) A plan modified under paragraph (1) may not provide for payments." in payload.text


def test_add_at_end_payload_prunes_unclassified_sidenote_container():
    """The typed ``sidenote`` container is editorial even without a CSS class."""
    body = (
        '<section identifier="/us/pl/118/78/s2/b/1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t18/s1352">Chapter 63 of title 18, United '
        'States Code</ref> <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="add">adding</amendingAction> at the end the following:'
        '<quotedContent><section><num value="1352">“§ 1352. </num>'
        '<heading>Demands by foreign officials for bribes</heading>'
        '<content><subsection><num value="a">“(a) </num>'
        '<content>Definitions.—In this section:'
        '<sidenote><p>Evaluation.</p></sidenote></content>'
        '<paragraph><num value="1">“(1) </num>'
        '<content>Foreign official.—The term “foreign official” means—</content>'
        '</paragraph></subsection></content></section></quotedContent>.</content>'
        '</section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="18")
    instr = report.instructions[0]
    assert instr.operation is not None
    payload = instr.operation.payload
    assert payload is not None
    assert "Evaluation." not in payload.text
    assert "Definitions.—In this section:" in payload.text


def test_add_at_end_payload_keeps_nonterminal_unclassified_sidenote_witness():
    """A nonterminal unclassified sidenote is not silently reclassified."""
    body = (
        '<section identifier="/us/pl/118/78/s2/b/1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t18/s1352">Chapter 63 of title 18, United '
        'States Code</ref> <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="add">adding</amendingAction> at the end the following:'
        '<quotedContent><section><num value="1352">“§ 1352. </num>'
        '<heading>Demands by foreign officials for bribes</heading>'
        '<content><subsection><num value="a">“(a) </num>'
        '<content>Definitions.—In this section:'
        '<sidenote><p>Evaluation.</p></sidenote>Tail text.</content>'
        '</subsection></content></section></quotedContent>.</content>'
        '</section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="18")
    instr = report.instructions[0]
    assert instr.operation is not None
    payload = instr.operation.payload
    assert payload is not None
    assert "Evaluation." in payload.text
    assert "Tail text." in payload.text


def test_quoted_subsection_payload_preserves_typed_descendant_paragraphs() -> None:
    # The flattened quoted text remains the section-text witness, but the USLM
    # paragraph children are the authoritative payload structure for follow-on
    # edits.  Keeping them typed prevents a prose cross-reference ``paragraph
    # (1)`` from being mistaken for the real paragraph node during dry-run.
    body = (
        '<section identifier="/us/pl/113/900/dA/tIII/stC/s321">'
        '<num value="321">SEC. 321. </num>'
        '<content><ref href="/us/usc/t10/s2229">Section 2229 of title 10, United '
        'States Code</ref> <amendingAction type="amend">is amended</amendingAction> '
        'to read as follows: '
        '<quotedContent><subsection><num value="a">“(a) </num>'
        '<content>Policy Required.—</content>'
        '<paragraph><num value="1">“(1) </num><content>First paragraph text.</content>'
        '</paragraph><paragraph><num value="2">“(2) </num><content>Second paragraph '
        'references paragraph (1).</content></paragraph></subsection></quotedContent>.'
        '</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    assert len(report.instructions) == 1
    operation = report.instructions[0].operation
    assert operation is not None
    payload = operation.payload
    assert payload is not None
    assert payload.children
    subsection = payload.children[0]
    assert subsection.kind is IRNodeKind.SUBSECTION
    assert subsection.label == "a"
    assert [child.label for child in subsection.children] == ["1", "2"]
    assert all(child.kind is IRNodeKind.PARAGRAPH for child in subsection.children)
    assert "references paragraph (1)" in subsection.children[1].text


# ---------------------------------------------------------------------------
# Relative target threading (nested instruction lists; "of such title")
# ---------------------------------------------------------------------------


def test_relative_prose_target_threads_inherited_title():
    # "Section 3675(b)(3) of such title" inherits the title from the enclosing
    # instruction; the section + segments come from the leaf's own prose.
    addr = parse_relative_usc_target("(B) in section 3675(b)(3), by striking", inherited_title="38")
    assert addr == LegalAddress(path=(("title", "38"), ("section", "3675"), ("subsection", "b"), ("paragraph", "3")))


def test_relative_prose_plural_section_target_is_typed_and_scoped():
    # PL 113-291 §901(g)(2) uses the historical one-operand plural form
    # ``Sections 138c of such title is repealed``.  It must enter the same
    # relative-target grammar without widening into a multi-section list.
    addr = parse_relative_usc_target(
        "(2) Sections 138c of such title is repealed", inherited_title="10"
    )
    assert addr == LegalAddress(path=(("title", "10"), ("section", "138c")))

    body = (
        '<section identifier="/us/pl/116/900/s2"><num value="2">SEC. 2. </num>'
        '<subsection identifier="/us/pl/116/900/s2/a" role="instruction">'
        '<num value="a">(a) </num><content>'
        '<ref href="/us/usc/t10/s901">Section 901 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction>—</content>'
        '<paragraph identifier="/us/pl/116/900/s2/a/2"><num value="2">(2) </num>'
        '<content><amendingAction type="repeal">repeal</amendingAction> '
        'Sections 138c of such title is repealed.</content></paragraph>'
        '</subsection>'
        '<subsection identifier="/us/pl/116/900/s2/b" role="instruction">'
        '<num value="b">(b) </num><content>Chapter 173 of such title '
        '<amendingAction type="amend">is amended</amendingAction>—</content>'
        '<paragraph identifier="/us/pl/116/900/s2/b/2"><num value="2">(2) </num>'
        '<content><amendingAction type="repeal">repeal</amendingAction> '
        'Sections 138c of such title is repealed.</content></paragraph>'
        '</subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = next(
        instruction
        for instruction in report.instructions
        if instruction.raw_text.endswith("Sections 138c of such title is repealed.")
        and "s2/b/2" in instruction.instruction_id
    )
    assert instr.instruction_status.value == "accepted"
    assert instr.target_address == LegalAddress(
        path=(("title", "10"), ("section", "138c"))
    )
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.REPEAL
    assert instr.operation.target == instr.target_address
    assert RULE_RELATIVE_PLURAL_SECTION_TARGET in instr.operation.provenance_tags


def test_relative_prose_requires_an_inherited_title_never_invents_one():
    # No inherited title -> unresolved (never guess a title for a bare section ref).
    assert parse_relative_usc_target("in section 3675(b)(3), by striking", inherited_title="") is None


def test_relative_prose_ignores_cross_reference_with_explicit_title():
    # "section 116 of title 18" inside inserted text is a cross-reference, not the
    # amendment's own relative target — it carries "of title N", not "of such title".
    assert (
        parse_relative_usc_target(
            "the meaning given such term in section 116 of title 18, United States Code",
            inherited_title="38",
        )
        is None
    )


def test_nested_instruction_list_threads_section_and_subsection_targets():
    # A parent instruction "Section 104 ... is amended—" with leaf children
    # "(1) in subsection (a), by inserting ..." / "(2) in subsection (b), ...".
    # The leaves carry no ref; they inherit the section and refine it with their
    # own "in subsection (X)" anchor (so the two ops do NOT collapse to one address
    # and double-apply at the section surface).
    body = (
        '<section identifier="/us/pl/116/900/s2"><num value="2">SEC. 2. </num>'
        '<subsection identifier="/us/pl/116/900/s2/a" role="instruction">'
        '<num value="a">(a) </num><content>'
        '<ref href="/us/usc/t11/s104">Section 104 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction>—</content>'
        '<paragraph identifier="/us/pl/116/900/s2/a/1"><num value="1">(1) </num>'
        "<content>in subsection (a), by "
        '<amendingAction type="insert">inserting</amendingAction> '
        '"<quotedText>1182(1),</quotedText>" after "<quotedText>707(b),</quotedText>"; and</content>'
        "</paragraph>"
        '<paragraph identifier="/us/pl/116/900/s2/a/2"><num value="2">(2) </num>'
        "<content>in subsection (b), by "
        '<amendingAction type="insert">inserting</amendingAction> '
        '"<quotedText>1182(1),</quotedText>" after "<quotedText>707(b),</quotedText>".</content>'
        "</paragraph></subsection></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    addrs = sorted(str(i.target_address) for i in report.instructions if i.target_address)
    assert addrs == [
        "title:11/section:104/subsection:a",
        "title:11/section:104/subsection:b",
    ]


def test_shallow_text_prunes_quoted_operands_and_collapses_whitespace():
    elem = ET.fromstring(
        '<paragraph xmlns="http://xml.house.gov/schemas/uslm/1.0">'
        '<num value="1">(1) </num>'
        '<content>\n  in section 104, by '
        '<amendingAction type="insert">inserting</amendingAction> '
        '"<quotedText>section 7222 of title 10, United States Code</quotedText>" '
        'after "<quotedText>target phrase</quotedText>"; and\n</content>'
        "</paragraph>"
    )

    assert _shallow_text(elem) == '(1) in section 104, by inserting "" after ""; and'


def test_text_of_cache_is_live_through_plaw_lowering(monkeypatch: pytest.MonkeyPatch) -> None:
    calls_by_text: Counter[str] = Counter()
    original = us_amendatory._itertext_excluding_sidenotes

    def counted_itertext(elem: ET.Element) -> str:
        text = original(elem)
        calls_by_text[" ".join(text.split())] += 1
        return text

    monkeypatch.setattr(us_amendatory, "_itertext_excluding_sidenotes", counted_itertext)
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<paragraph identifier="/us/pl/116/900/s1/1"><num value="1">(1) </num>'
        "<content>Section 104 of title 11, United States Code, "
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> subsection (a).'
        "</content></paragraph></section>"
    )

    report = lower_plaw_amendatory(_synthetic_plaw(body))

    assert report.instructions
    repeated_unit_text = next(
        text
        for text in calls_by_text
        if text.startswith("(1) Section 104 of title 11, United States Code")
    )
    assert calls_by_text[repeated_unit_text] == 1


# ---------------------------------------------------------------------------
# Structural lowering: strike-subsection, range redesignation, insert-node-after
# ---------------------------------------------------------------------------


def test_strike_structural_unit_lowers_to_a_subsection_repeal():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s364">Section 364 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> subsection (g).'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_UNIT
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.REPEAL
    assert instr.operation.target == LegalAddress(path=(("title", "11"), ("section", "364"), ("subsection", "g")))


def test_ordinal_prefixed_structural_strike_lowers_with_position_finding():
    # PL 116-283 §1081(a)(11): ``Section 192(c) ... by striking the first
    # paragraph (1).`` The label is executable, while the ordinal occurrence is
    # not representable in LegalAddress. Keep the REPEAL candidate but emit the
    # strict-rejectable ordinal witness and carry it on the operation.
    body = (
        '<section identifier="/us/pl/116/283/dA/tX/stG/s1081">'
        '<num value="1081">SEC. 1081. </num>'
        '<subsection identifier="/us/pl/116/283/dA/tX/stG/s1081/a">'
        '<num value="a">(a)</num><heading>Title 10.</heading>'
        '<content>Title 10, United States Code, is amended as follows:</content>'
        '<paragraph identifier="/us/pl/116/283/dA/tX/stG/s1081/a/11">'
        '<num value="11">(11) </num><content>Section 192(c) '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the first '
        'paragraph (1).</content></paragraph></subsection></section>'
    )
    instr = lower_plaw_amendatory(
        _synthetic_plaw(body), proof_title="10"
    ).instructions[0]
    assert instr.action == "strike"
    assert instr.target_address == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "192"),
            ("subsection", "c"),
            ("paragraph", "1"),
        )
    )
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.REPEAL
    assert instr.operation.target == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "192"),
            ("subsection", "c"),
            ("paragraph", "1"),
        )
    )
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_STRIKE_UNIT_ORDINAL_DROPPED
    assert RULE_STRIKE_UNIT_ORDINAL_DROPPED in instr.operation.provenance_tags
    section = synthetic_usc_section(
        title=10,
        section="192",
        text="(a) A. (c) Periodic Review.—(1) Old review text. (2) Keep text.",
    )
    outcome = _materialize_one(
        instr.operation,
        section.statutory_text,
        before_section=section,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert (signal_rule_id, disposition) == ("", "")
    assert materialized == "(a) A. (2) Keep text."


def test_unqualified_structural_strike_has_no_ordinal_position_finding():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s364">Section 364 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> paragraph (1).'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_UNIT
    assert instr.finding is None
    assert instr.operation is not None
    assert RULE_STRIKE_UNIT_ORDINAL_DROPPED not in instr.operation.provenance_tags


def test_ordinal_word_before_heading_is_not_structural_unit_strike():
    # Nearby source shape from PL 116-283 §1822(k): ``striking the first word of
    # the subsection heading`` is a positional word residual, not paragraph (1).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> the first word '
        'of the subsection heading.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == POSITIONAL_WORD_STRIKE_FINDING_RULE_ID
    assert instr.finding.rule_id != RULE_STRIKE_UNIT_ORDINAL_DROPPED


def test_real_pl116_283_excerpt_lowers_ordinal_structural_strike():
    # Exact USLM excerpt from PL 116-283 §1081(a)(11), retained as a small fixture
    # so this regression exercises the publisher's nested title chapeau and source
    # action markup rather than only the synthetic family shape above.
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s1081a11.xml"),
        proof_title="10",
    )
    instr = next(
        i for i in report.instructions if i.instruction_id.endswith("/s1081/a/11")
    )
    assert instr.instruction_status == "accepted"
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.REPEAL
    assert str(instr.operation.target) == (
        "title:10/section:192/subsection:c/paragraph:1"
    )
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_STRIKE_UNIT_ORDINAL_DROPPED


def test_strike_structural_unit_with_future_effective_language_is_not_an_immediate_repeal():
    # A deferred/sunset strike ("Effective on the date that is 1 year after ...,
    # ... is amended by striking subsection (d)") is owned by the temporal layer;
    # lowering it to an immediate REPEAL would delete an in-force node. Refused.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>Effective on the date that is 1 year after the date of enactment "
        'of this Act, <ref href="/us/usc/t11/s525">Section 525 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> subsection (d).'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    # Future-effective strike is owned by the temporal layer; the FUTURE_EFFECTIVE
    # guard at the top of the strike family emits DEFERRED_AMEND_TO_READ before
    # any structural-unit / through-tail / tail processing.
    assert instr.finding.rule_id == DEFERRED_AMEND_TO_READ_FINDING_RULE_ID


def test_amend_to_read_with_sunset_language_is_not_an_immediate_replace():
    # A deferred/sunset amend-to-read ("On the date that is 1 year after ..., section
    # 1182(1) is amended to read as follows:") reverts text at a future date. The
    # temporal layer owns it; lowering it as an immediate REPLACE would corrupt the
    # in-force version used by an edition before the sunset date.
    body = (
        '<section identifier="/us/pl/116/136/dA/tI/s1113/a/5"><num value="5">(5) '
        '</num><heading>Sunset</heading>'
        "<content>On the date that is 1 year after the date of enactment of this Act, "
        '<ref href="/us/usc/t11/s1182/1">section 1182(1) of title 11, United States '
        'Code</ref>, <amendingAction type="amend">is amended</amendingAction> to read '
        "as follows:<quotedContent><paragraph><num value=\"1\">\"(1) </num><heading>"
        "Debtor</heading><content>The term ‘debtor’ means a small business debtor.\""
        "</content></paragraph></quotedContent>.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == DEFERRED_AMEND_TO_READ_FINDING_RULE_ID


def test_amend_to_read_without_sunset_language_lowers_immediately():
    # Exact same payload shape as above, but without the future-effective sunset
    # prose, must still lower to an ordinary REPLACE.
    body = (
        '<section identifier="/us/pl/116/136/dA/tI/s1113/a/1"><num value="1">(1) '
        '</num>'
        '<content><ref href="/us/usc/t11/s1182/1">Section 1182(1) of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> to read '
        "as follows:<quotedContent><paragraph><num value=\"1\">\"(1) </num><heading>"
        "Debtor</heading><content>The term ‘debtor’ means a person.\""
        "</content></paragraph></quotedContent>.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.REPLACE


def test_flat_section_plural_amend_to_read_fans_out_typed_paragraphs():
    # Some USLM sections carry no ``amendingAction`` marker on the section
    # itself: the direct chapeau names paragraphs, while quotedContent owns the
    # two replacement paragraph nodes.  The section introduction is outside the
    # mutation boundary and must survive as the paragraph replacements land.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>Paragraphs (1) and (2) of "
        '<ref href="/us/usc/t42/s285t">section 285t of title 42, United States '
        "Code</ref>, are amended to read as follows:"
        '<quotedContent><paragraph><num value="1">“(1) </num>'
        "<content>First replacement.</content></paragraph>"
        '<paragraph><num value="2">“(2) </num>'
        "<content>Second replacement.</content></paragraph></quotedContent>.</content>"
        "</section>"
    )
    instruction = lower_plaw_amendatory(
        _synthetic_plaw(body), proof_title="42"
    ).instructions[0]
    operations = tuple(
        operation
        for operation in (instruction.operation, *instruction.extra_operations)
        if operation is not None
    )

    assert instruction.action == "amend_to_read"
    assert instruction.witness_rule_id == RULE_FLAT_SECTION_PARAGRAPH_AMEND_TO_READ
    assert instruction.finding is not None
    assert instruction.finding.rule_id == RULE_FLAT_SECTION_PARAGRAPH_AMEND_TO_READ
    assert len(operations) == 2
    assert [operation.target for operation in operations] == [
        LegalAddress(
            path=(
                ("title", "42"),
                ("section", "285t"),
                ("paragraph", "1"),
            )
        ),
        LegalAddress(
            path=(
                ("title", "42"),
                ("section", "285t"),
                ("paragraph", "2"),
            )
        ),
    ]
    assert all(operation.action is StructuralAction.REPLACE for operation in operations)
    assert all(
        operation.witness_rule_id == RULE_FLAT_SECTION_PARAGRAPH_AMEND_TO_READ
        for operation in operations
    )
    assert all(
        RULE_FLAT_SECTION_PARAGRAPH_AMEND_TO_READ in operation.provenance_tags
        for operation in operations
    )
    assert {operation.group_id for operation in operations} == {
        f"us_compound_{instruction.instruction_id}"
    }


def test_flat_section_plural_amend_to_read_requires_all_typed_children():
    # NEGATIVE: the plural chapeau alone cannot authorize a section replacement;
    # an incomplete quotedContent block remains unlowered and visible as no
    # candidate operation.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>Paragraphs (1) and (2) of "
        '<ref href="/us/usc/t42/s285t">section 285t of title 42</ref>, are '
        'amended to read as follows:<quotedContent><paragraph><num value="1">'
        '“(1) Only one replacement.</num></paragraph></quotedContent>.</content>'
        "</section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42")
    assert report.operations() == ()


def test_amend_to_read_refines_typed_child_scope_when_href_stops_at_subsection():
    # PL 117-104 §2 names paragraph (1) in the chapeau while its USC ref stops at
    # subsection (h).  The typed quotedContent paragraph is the second witness;
    # the surface phrase alone must not deepen the target.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t11/s285t/h">Paragraph (1) of section 285t(h) '
        '(11 U.S.C. 285t(h))</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> to read as follows:'
        '<quotedContent><paragraph><num value="1">“(1) </num>'
        '<content>New paragraph text.</content></paragraph></quotedContent>.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.operation is not None
    assert instr.action == "amend_to_read"
    assert instr.operation.action is StructuralAction.REPLACE
    assert instr.operation.target == LegalAddress(
        path=(
            ("title", "11"),
            ("section", "285t"),
            ("subsection", "h"),
            ("paragraph", "1"),
        )
    )
    assert instr.witness_rule_id == RULE_AMEND_TO_READ
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_AMEND_TO_READ_TYPED_CHILD_SCOPE
    assert RULE_AMEND_TO_READ_TYPED_CHILD_SCOPE in instr.operation.provenance_tags


def test_amend_to_read_does_not_refine_surface_child_without_typed_payload():
    # NEGATIVE: an unquoted paragraph mention with a flat/absent payload child is
    # not enough authority to mutate a paragraph target.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t11/s285t/h">Paragraph (1) of section 285t(h) '
        '(11 U.S.C. 285t(h))</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> to read as follows:'
        '<quotedContent>“(1) New paragraph text.”</quotedContent>.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.operation is not None
    assert instr.operation.target == LegalAddress(
        path=(("title", "11"), ("section", "285t"), ("subsection", "h"))
    )
    assert RULE_AMEND_TO_READ_TYPED_CHILD_SCOPE not in instr.operation.provenance_tags


def test_amend_to_read_recovers_chapeau_after_quoted_act_title():
    # A quoted Act title before the typed action used to truncate the classifier's
    # action prefix at the title quote, leaving this otherwise ordinary
    # amend-to-read as ``unrecognized_form``.  The parsed source boundary now
    # drops only quoted operands before re-running the family recognizer.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t11/s1802">The first section of the Act entitled '
        '“An Act to fix the annual rates of pay” (11 U.S.C. 1802)</ref> '
        '<amendingAction type="amend">is amended</amendingAction> '
        'to read as follows:<quotedContent>SECTION 1. COMPENSATION. '
        '“The compensation is fixed by this Act.”</quotedContent>.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.action == "amend_to_read"
    assert instr.witness_rule_id == RULE_AMEND_TO_READ
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.operation.payload is not None
    assert RULE_AMEND_TO_READ_QUOTED_TARGET_PREFIX in instr.operation.provenance_tags


def test_amend_to_read_classifier_does_not_scan_quoted_payload():
    # NEGATIVE: payload prose may mention ``amended to read`` without owning the
    # source chapeau.  The typed quoted-content boundary must keep this unit on
    # the visible unrecognized residual rather than minting a replacement.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t2/s1802">Section 1802 of title 2</ref> is amended '
        '<amendingAction type="amend">is amended</amendingAction> with the '
        'following note:<quotedContent>The phrase “amended to read as '
        'follows” is not an operative instruction.</quotedContent>.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="2").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == UNRECOGNIZED_AMENDATORY_FORM_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_94_quoted_act_title_amend_to_read_lowers():
    # Canonical witness: PL 116-94 §212(a)(3)(D) places the Act title in quoted
    # prose before ``is amended to read as follows``.  Its typed quotedContent
    # payload and explicit 2 U.S.C. target provide the execution proof; the
    # pending effective-condition status is handled later by the temporal lane.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 94)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-94",
        enacted="2019-12-20",
        proof_title="2",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s212/a/3/D")
    )
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.witness_rule_id == RULE_AMEND_TO_READ
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.operation.target == LegalAddress(
        path=(("title", "2"), ("section", "1802"))
    )
    assert RULE_AMEND_TO_READ_QUOTED_TARGET_PREFIX in instr.operation.provenance_tags


def test_amend_as_follows_single_matching_payload_lowers_to_replace():
    # ``is amended as follows`` is a whole-node replacement when the source
    # carries one typed quotedContent child matching the resolved subsection.
    # The payload/target agreement, rather than the surface phrase alone, is the
    # execution witness (source family: PL 114-329 §315(a)).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t11/s1862o–12/a">Section 7033(a) of the America COMPETES Act</ref> '
        '<amendingAction type="amend">is amended</amendingAction> as follows:'
        '<quotedContent><subsection><num value="a">“(a) </num>'
        '<heading>In General.—</heading><content>The Director shall award grants.”'
        '</content></subsection></quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.action == "amend_as_follows"
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.target_address == LegalAddress(
        path=(
            ("title", "11"),
            ("section", "1862o–12"),
            ("subsection", "a"),
        )
    )
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.REPLACE
    assert instr.operation.witness_rule_id == RULE_AMEND_AS_FOLLOWS
    assert instr.finding is None


def test_amend_as_follows_mismatched_payload_stays_unrecognized():
    # NEGATIVE: a typed payload for a different subsection cannot authorize a
    # replacement of the cited target.  The source remains a visible generic
    # residual instead of widening/rekeying the operation to the payload label.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t11/s1862o–12/a">Section 7033(a) of the America COMPETES Act</ref> '
        '<amendingAction type="amend">is amended</amendingAction> as follows:'
        '<quotedContent><subsection><num value="b">“(b) </num>'
        '<heading>Wrong target.—</heading><content>The Director shall award grants.”'
        '</content></subsection></quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.action == "unknown"
    assert instr.operation is None
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.finding is not None
    assert instr.finding.rule_id == UNRECOGNIZED_AMENDATORY_FORM_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_329_s315_as_follows_subsection_replacement_lowers():
    # Canonical witness: PL 114-329 §315(a) uses ``is amended as follows`` and
    # supplies one quotedContent subsection whose label matches 42 U.S.C.
    # §1862o–12(a).  The replacement must remain bounded to that subsection.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 329)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="42")
    instr = next(item for item in report.instructions if item.instruction_id.endswith("/s315/a"))
    assert instr.action == "amend_as_follows"
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.REPLACE
    assert instr.operation.target == LegalAddress(
        path=(
            ("title", "42"),
            ("section", "1862o–12"),
            ("subsection", "a"),
        )
    )
    assert instr.operation.witness_rule_id == RULE_AMEND_AS_FOLLOWS
    assert instr.finding is None


def test_amend_to_read_action_wins_over_redesignate_word_in_payload():
    # PL 114-94 §1116(a) replaces 23 U.S.C. §167 with a payload that discusses
    # how the Administrator may ``redesignate`` the freight system.  Payload
    # prose is not an action-family witness; the typed ``amend`` chapeau and its
    # ``to read as follows`` prefix must own the REPLACE lowering.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t23/s167">Section 167 of title 23, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' to read as follows:<quotedContent><section><num value="167">“§ 167.</num>'
        '<heading>National highway freight program</heading><content>The '
        'Administrator may redesignate the primary highway freight system.</content>'
        '</section></quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23").instructions[0]
    assert instr.action == "amend_to_read"
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.witness_rule_id == us_amendatory.RULE_AMEND_TO_READ
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.REPLACE
    assert instr.operation.target == LegalAddress(
        path=(("title", "23"), ("section", "167"))
    )
    assert instr.operation.payload is not None
    assert "redesignate" in instr.operation.payload.text


def test_amend_to_read_projects_matching_statutes_at_large_catchline():
    # Public Law USLM may carry ``SEC. 15.`` (the slip-law catchline) before the
    # opening quote of the body that replaces ``Section 15 of such Act``.  The
    # source chapeau + typed payload number are the proof for this projection;
    # the catchline must not cross the legal-operation waist as USC body text.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>Section 15 of such Act ("
        '<ref href="/us/usc/t11/s98h-6">11 U.S.C. 98h–6</ref>) '
        '<amendingAction type="amend">is amended</amendingAction> to read as follows:'
        '<quotedContent>SEC. 15. DEVELOPMENT AND CONSERVATION OF RELIABLE '
        'SOURCES.“(a) Duties.—The Manager shall act.”</quotedContent>.</content>'
        "</section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.instruction_status == "accepted"
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.REPLACE
    assert instr.operation.payload is not None
    assert instr.operation.payload.text.startswith("“(a) Duties.—")
    assert "SEC. 15. DEVELOPMENT" not in instr.operation.payload.text
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_AMEND_TO_READ_SOURCE_CATCHLINE
    assert RULE_AMEND_TO_READ_SOURCE_CATCHLINE in instr.operation.provenance_tags


def test_amend_to_read_normalizes_typed_structural_marker_wrappers():
    # Positive/source-owned witness: a whole-node replacement carries a typed
    # subsection/paragraph tree whose USLM transport layer repeats an opening
    # smart quote before every structural marker.  The normalization is admitted
    # only after the child labels prove those markers are structural; an ordinary
    # quoted defined term remains untouched.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t50/s98h">Section 98h of title 50, United '
        'States Code</ref> <amendingAction type="amend">is amended</amendingAction>'
        ' to read as follows:<quotedContent>'
        '<subsection><num value="a">“(a) </num><content>The Manager shall '
        'consider the “bankable feasibility study” before acting—'
        '<paragraph><num value="1">“(1) </num><content>The study must be '
        'complete.</content></paragraph>'
        '</content></subsection></quotedContent>.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="50")
    instr = report.instructions[0]
    assert instr.operation is not None
    payload = instr.operation.payload
    assert payload is not None
    assert payload.text.startswith("(a) The Manager")
    assert "“(a)" not in payload.text
    assert "“(1)" not in payload.text
    assert '“bankable feasibility study”' in payload.text
    assert us_amendatory.RULE_NORMALIZE_STRUCTURAL_QUOTE_MARKERS in (
        instr.operation.provenance_tags
    )
    assert any(
        finding.rule_id
        == us_amendatory.STRUCTURAL_QUOTE_MARKER_NORMALIZATION_FINDING_RULE_ID
        and finding.instruction_id == instr.instruction_id
        for finding in report.findings
    )


def test_amend_to_read_catchline_projection_requires_matching_source_section():
    # Negative witness: a ``SEC. 15.`` payload is retained when the operative
    # chapeau names Section 16.  A payload-only surface match cannot authorize
    # a projection or silently rewrite the candidate operation.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>Section 16 of such Act ("
        '<ref href="/us/usc/t11/s98h-6">11 U.S.C. 98h–6</ref>) '
        '<amendingAction type="amend">is amended</amendingAction> to read as follows:'
        '<quotedContent>SEC. 15. DEVELOPMENT AND CONSERVATION OF RELIABLE '
        'SOURCES.“(a) Duties.—The Manager shall act.”</quotedContent>.</content>'
        "</section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.operation is not None
    assert instr.operation.payload is not None
    assert instr.operation.payload.text.startswith("SEC. 15. DEVELOPMENT")
    assert instr.finding is None
    assert RULE_AMEND_TO_READ_SOURCE_CATCHLINE not in instr.operation.provenance_tags
    # NEGATIVE: a flat quotedContent string has no typed structural children, so
    # the source-owned marker normalizer must not strip a quote merely because a
    # raw ``“(a)`` surface token is present.
    assert instr.operation.payload is not None
    assert "“(a)" in instr.operation.payload.text
    assert us_amendatory.RULE_NORMALIZE_STRUCTURAL_QUOTE_MARKERS not in (
        instr.operation.provenance_tags
    )


def test_act_section_reference_mapping_comes_from_parent_chapeau_and_ref():
    # The child operation's raw clause does not repeat the parent chapeau.  The
    # mapping therefore has to be emitted from the typed parent unit and its own
    # USC ref, not recovered by a later leaf-text scan.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/b"><num value="b">(b) </num>'
        '<heading>Stockpile Management.—</heading><chapeau>Section 6 of such Act '
        '(<ref href="/us/usc/t50/s98e">50 U.S.C. 98e</ref>) is amended—</chapeau>'
        '<paragraph identifier="/us/pl/116/900/s1/b/1"><num value="1">(1) </num>'
        '<content><amendingAction type="delete">striking</amendingAction> '
        '<quotedText>old</quotedText> and <amendingAction type="insert">inserting'
        '</amendingAction> <quotedText>new</quotedText>.</content></paragraph>'
        '</subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="50")
    assert len(report.reference_mappings) == 1
    mapping = report.reference_mappings[0]
    assert mapping.rule_id == RULE_ACT_SECTION_REFERENCE_MAPPING
    assert mapping.source_instruction_id.endswith("/b")
    assert mapping.source_text == (
        "(b) Stockpile Management.—Section 6 of such Act "
        "(50 U.S.C. 98e) is amended—"
    )
    assert mapping.act_section == "6"
    assert mapping.target == LegalAddress(
        path=(("title", "50"), ("section", "98e"))
    )
    # The parent chapeau owns the mapping while the child paragraph owns the
    # operation; no operation edge is invented across that source boundary.
    assert mapping.operation_ids == ()
    assert report.coverage()["reference_mappings_total"] == 1
    assert report.to_jsonable()["reference_mappings"] == [mapping.to_jsonable()]


def test_act_section_reference_mapping_requires_typed_usc_ref():
    # A prose-only ``Section 6 of such Act`` head is not enough: without the
    # same-unit structural ref the codified destination remains unresolved.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/b"><num value="b">(b) </num>'
        '<chapeau>Section 6 of such Act is amended—</chapeau>'
        '<paragraph identifier="/us/pl/116/900/s1/b/1"><num value="1">(1) </num>'
        '<content><amendingAction type="delete">striking</amendingAction> '
        '<quotedText>old</quotedText> and <amendingAction type="insert">inserting'
        '</amendingAction> <quotedText>new</quotedText>.</content></paragraph>'
        '</subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="50")
    assert report.reference_mappings == ()


def test_act_section_reference_mapping_accepts_named_act_and_citation_suffix():
    # A same-unit citation may name the Act rather than saying ``such Act`` and
    # may cite a subsection/paragraph.  The carrier owns only the base section
    # identity; the typed USC ref proves 103K -> 3034b.
    body = (
        '<section identifier="/us/pl/116/901/s1"><num value="1">SEC. 1. </num>'
        '<paragraph identifier="/us/pl/116/901/s1/1"><num value="1">(1) </num>'
        '<content>Section 103K(c)(4) of the National Security Act of 1947 '
        '(<ref href="/us/usc/t50/s3034b/c/4">50 U.S.C. 3034b(c)(4)</ref>) '
        '<amendingAction type="amend">is amended</amendingAction>.</content>'
        '</paragraph></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="50")
    assert len(report.reference_mappings) == 1
    mapping = report.reference_mappings[0]
    assert mapping.act_section == "103K"
    assert mapping.target == LegalAddress(
        path=(("title", "50"), ("section", "3034b"))
    )
    assert mapping.source_instruction_id.endswith("/1")


def test_act_section_reference_mapping_does_not_pair_a_prior_citation():
    # ``section 531`` is an incidental historical citation after the unit's own
    # 10 U.S.C. target ref.  Pairing the first ref with that later Act phrase
    # would invent a mapping; the source-order proof must reject it.
    body = (
        '<section identifier="/us/pl/116/902/s1"><num value="1">SEC. 1. </num>'
        '<paragraph identifier="/us/pl/116/902/s1/1"><num value="1">(1) </num>'
        '<content>Section 824a of title 10, United States Code '
        '(<ref href="/us/usc/t10/s824a">10 U.S.C. 824a</ref>), as added by '
        'section 531 of the National Defense Authorization Act for Fiscal Year '
        '2022, is amended by striking <quotedText>old</quotedText>. '
        '<amendingAction type="amend">is amended</amendingAction>.</content>'
        '</paragraph></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    assert report.reference_mappings == ()


def test_cross_act_effective_date_requires_and_records_a_cited_title_witness():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content>This section shall take effect immediately after the effective date '
        'of the amendments made by title XVIII of Public Law 116-283. '
        '<ref href="/us/usc/t10/s4121">Section 4121 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '<quotedText>old</quotedText> and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '<quotedText>new</quotedText>.</content></section>'
    )
    source_text = (
        "This section shall take effect immediately after the effective date of the "
        "amendments made by title XVIII of Public Law 116-283."
    )
    assert cross_act_effective_date_references(source_text) == (
        ("PL 116-283", "XVIII"),
    )

    unresolved = lower_plaw_amendatory(
        _synthetic_plaw(body),
        proof_title="10",
    ).instructions[0]
    assert unresolved.operation is not None
    assert unresolved.operation.source is not None
    assert unresolved.operation.source.effective == ""
    assert unresolved.operation.source.legal_status == PENDING_CONDITION_STATUS
    assert unresolved.finding is None

    resolved = lower_plaw_amendatory(
        _synthetic_plaw(body),
        proof_title="10",
        cross_act_effective_dates={("PL 116-283", "XVIII"): "2022-01-01"},
    ).instructions[0]
    assert resolved.operation is not None
    assert resolved.operation.source is not None
    assert resolved.operation.source.effective == "2022-01-01"
    assert resolved.operation.source.legal_status != PENDING_CONDITION_STATUS
    assert RULE_CROSS_ACT_EFFECTIVE_DATE_RESOLVED in resolved.operation.provenance_tags
    assert resolved.finding is not None
    assert resolved.finding.rule_id == CROSS_ACT_EFFECTIVE_DATE_RESOLUTION_FINDING_RULE_ID


def test_range_redesignation_lowers_to_one_renumber_per_member_high_end_first():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        "paragraphs (43) through (45) as paragraphs (50) through (52), respectively."
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_REDESIGNATE_RANGE
    ops = report.operations()
    # Three RENUMBER ops, one per member, high-end first (45->52, 44->51, 43->50).
    for o in ops:
        assert o.action is StructuralAction.RENUMBER
        assert o.destination is not None
    renumbers = [(o.target.leaf_label(), o.destination.leaf_label()) for o in ops if o.destination is not None]
    assert renumbers == [("45", "52"), ("44", "51"), ("43", "50")]


def test_range_redesignation_with_list_conjunction():
    # Range redesignation is often the last item in a nested list: "; and".
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        "paragraphs (8) through (10) as paragraphs (9) through (11), respectively; and"
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_REDESIGNATE_RANGE
    ops = report.operations()
    renumbers: list[tuple[str, str]] = []
    for o in ops:
        assert o.action is StructuralAction.RENUMBER
        assert o.destination is not None
        renumbers.append((o.target.leaf_label(), o.destination.leaf_label()))
    assert sorted(renumbers) == [("10", "11"), ("8", "9"), ("9", "10")]


def test_container_target_resolves_for_chapter_subchapter_part():
    from lawvm.us_federal.amendatory import parse_usc_container_target

    assert parse_usc_container_target("Chapter 6 of title 11, United States Code") == LegalAddress(
        path=(("title", "11"), ("chapter", "6"))
    )
    assert parse_usc_container_target("Subchapter I of chapter 74 of title 38, United States Code") == LegalAddress(
        path=(("title", "38"), ("subchapter", "I"))
    )
    assert parse_usc_container_target("Part I of title 18, United States Code") == LegalAddress(
        path=(("title", "18"), ("part", "I"))
    )
    assert parse_usc_container_target("", "/us/usc/t11/c6") == LegalAddress(path=(("title", "11"), ("chapter", "6")))
    assert parse_usc_container_target("", "/us/usc/t11/c6/schI") == LegalAddress(
        path=(("title", "11"), ("chapter", "6"), ("subchapter", "I"))
    )


def test_insert_node_after_a_section_lowers_to_an_anchored_insert():
    # Container target (chapter), anchor is a predecessor section; payload is a
    # whole new section.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/c6">Chapter 6 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="insert">inserting</amendingAction> after section '
        '110 the following new section:<quotedContent><section><num value="111">'
        "“§ 111.</num><heading>New section</heading><content>Text.”</content>"
        "</section></quotedContent>.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_INSERT_NODE_AFTER
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.INSERT
    assert op.anchor == LegalAddress(path=(("title", "11"), ("chapter", "6"), ("section", "110")))
    assert op.target == LegalAddress(path=(("title", "11"), ("section", "111")))
    assert op.payload is not None
    assert op.payload.text.startswith("§ 111.")


def test_insert_node_after_section_from_whole_title_scope_lowers_to_new_section():
    # PL 114-94 §1105(a) says ``Title 23 ... is amended by inserting after
    # section 116 the following``.  The title-only chapeau is placement scope;
    # the typed predecessor and payload catchline prove the concrete new section
    # without mutating a title root.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t23">Title 23, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after section '
        '116 the following new section:<quotedContent><section><num value="117">'
        '“§ 117.</num><heading>National freight projects</heading><content>'
        'The Administrator may redesignate a project.</content></section>'
        '</quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23").instructions[0]
    assert instr.instruction_status == us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_INSERT_NODE_AFTER
    assert instr.target_address == LegalAddress(path=(("title", "23"),))
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.INSERT
    assert op.anchor == LegalAddress(
        path=(("title", "23"), ("section", "116"))
    )
    assert op.target == LegalAddress(
        path=(("title", "23"), ("section", "117"))
    )
    assert f"target_resolution:{RULE_TARGET_TITLE_SCOPE_INSERT_NODE_AFTER}" in (
        op.provenance_tags
    )
    assert op.payload is not None
    assert op.payload.text.lstrip("“").startswith("§ 117.")


def test_whole_title_scope_without_structural_predecessor_stays_unresolved():
    # A title-only scope must not become a title-root add-at-end operation merely
    # because the payload contains a new subsection.  Without a typed predecessor
    # anchor the candidate remains an auditable unresolved finding.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t23">Title 23, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="add">adding</amendingAction> at the end the following:'
        '<quotedContent><subsection><num value="a">“(a) </num><content>New.</content>'
        '</subsection></quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23").instructions[0]
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.operation is None
    assert instr.target_address is None
    assert instr.finding is not None


def test_title_only_ref_narrows_to_source_owned_relative_section_target():
    # Some USLM records retain only a title-level href on the instruction while
    # the operative chapeau names the concrete target as ``Section 2481(a) of
    # such title``.  The title href is scope; the relative prose owns the
    # section/child address.  This drives the full lowerer path, not just the
    # standalone recognizer, so a title-root fallback cannot hide in production.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/e"><num value="e">(e) </num>'
        '<content><ref href="/us/usc/t10/s2483">Section 2483 of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended'
        '</amendingAction> by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old phrase</quotedText>”.</content></subsection>'
        '<subsection identifier="/us/pl/116/900/s1/f"><num value="f">(f) </num>'
        '<sidenote><p><ref href="/us/usc/t10">title 10, United States Code</ref>'
        '</p></sidenote><heading>Clarification.</heading><content>'
        'Section 2481(a) of such title <amendingAction type="amend">is amended'
        '</amendingAction> by <amendingAction type="add">adding</amendingAction> '
        'at the end the following new sentence: '
        '“<quotedText>Any reference in this chapter shall be treated as referring '
        'to each separate administrative entity.</quotedText>”.</content>'
        '</subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = next(i for i in report.instructions if i.instruction_id.endswith("/s1/f"))
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.target_address == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2481"),
            ("subsection", "a"),
        )
    )
    assert instr.operation is not None
    assert RULE_RELATIVE_CONTAINER_TITLE_SCOPE in instr.operation.provenance_tags
    assert "target_resolution:container_relative_prose" in instr.operation.provenance_tags

    # Nearby valid title-only scope remains a container target when no relative
    # section head is present; the new narrowing lane must not turn it into a
    # guessed section.
    title_only = (
        '<section identifier="/us/pl/116/900/s2"><num value="2">SEC. 2. </num>'
        '<content><ref href="/us/usc/t10">Title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old phrase</quotedText>”.</content></section>'
    )
    negative = lower_plaw_amendatory(_synthetic_plaw(title_only), proof_title="10")
    negative_instr = negative.instructions[0]
    assert negative_instr.target_address == LegalAddress(path=(("title", "10"),))
    assert negative_instr.operation is not None
    assert RULE_RELATIVE_CONTAINER_TITLE_SCOPE not in negative_instr.operation.provenance_tags


def test_insert_node_after_a_paragraph_lowers_to_an_anchored_insert():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="insert">inserting</amendingAction> after paragraph '
        '(10) the following:<quotedContent><paragraph><num value="11">“(11) </num>'
        "<content>a new definition.”</content></paragraph></quotedContent>."
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_INSERT_NODE_AFTER
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.INSERT
    # The anchor names the paragraph to insert AFTER; the payload is the new node.
    assert op.anchor == LegalAddress(path=(("title", "11"), ("section", "101"), ("paragraph", "10")))
    assert op.target == LegalAddress(
        path=(("title", "11"), ("section", "101"), ("paragraph", "11"))
    )
    assert RULE_INSERT_NODE_EXPLICIT_SUBUNIT_SCOPE in op.provenance_tags
    assert op.payload is not None
    assert op.payload.text.startswith("(11) ")


def test_insert_node_after_paragraph_direct_quote_payload_lowers():
    # Some USLM records omit ``the following`` when the structural payload is
    # the next quotedContent child: ``after paragraph (8) (as so redesignated)—
    # “(9) ...”``.  The typed payload's leading label supplies the new sibling
    # identity; the em-dash surface form alone is not authority.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content><ref href=\"/us/usc/t11/s101\">Section 101 of title 11, United "
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="insert">inserting</amendingAction> after paragraph '
        '(8) (as so redesignated)—<quotedContent><paragraph><num value="9">“(9) </num>'
        '<content>New sibling.”</content></paragraph></quotedContent>.</content></section>'
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.witness_rule_id == RULE_INSERT_NODE_AFTER
    assert instr.finding is None
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.INSERT
    assert op.anchor == LegalAddress(
        path=(
            ("title", "11"),
            ("section", "101"),
            ("paragraph", "8"),
        )
    )
    assert op.target == LegalAddress(
        path=(
            ("title", "11"),
            ("section", "101"),
            ("paragraph", "9"),
        )
    )
    assert op.payload is not None
    assert op.payload.text.startswith("(9) New sibling.")


def test_insert_node_after_direct_quote_without_label_stays_residual():
    # NEGATIVE: the same direct-quote placement without a typed leading label
    # cannot prove a new paragraph identity and must not become an unlabeled
    # sibling insert.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content><ref href=\"/us/usc/t11/s101\">Section 101 of title 11, United "
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="insert">inserting</amendingAction> after paragraph '
        '(8)—<quotedContent>New sibling without a label.</quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_adding_after_a_subsection_lowers_to_an_anchored_insert():
    # PL 117-103 §1202(c)(1)(C) uses the source verb ``adding`` rather than
    # ``inserting``: ``adding after subsection (b) the following``.  The typed
    # structural anchor, not the generic add-at-end family, owns that placement.
    body = (
        '<section identifier="/us/pl/117/103/dW/tXII/s1202/c/1/C"><num value="C">'
        '(C) </num><content><ref href="/us/usc/t18/s2243">Section 2243 of title 18, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="add">adding</amendingAction> after subsection (b) '
        'the following new subsection:<quotedContent><subsection><num value="c">'
        '“(c) Of an Individual in Federal Custody.—</num><content>An individual in '
        'Federal custody may assert the defense.</content></subsection></quotedContent>.'
        '</content></section>'
    )
    report = lower_plaw_amendatory(
        _synthetic_plaw_with_title(
            "To amend title 18, United States Code, and for other purposes.", body
        ),
        proof_title="18",
    )
    instr = _accepted_instr(report)
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_NODE_AFTER
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.INSERT
    assert op.anchor == LegalAddress(
        path=(
            ("title", "18"),
            ("section", "2243"),
            ("subsection", "b"),
        )
    )
    assert op.target == LegalAddress(
        path=(
            ("title", "18"),
            ("section", "2243"),
            ("subsection", "c"),
        )
    )
    assert RULE_INSERT_NODE_EXPLICIT_SUBUNIT_SCOPE in op.provenance_tags
    assert op.payload is not None
    assert "(c) Of an Individual in Federal Custody." in op.payload.text
    at_end = lower_plaw_amendatory(
        _synthetic_plaw_with_title(
            "To amend title 18, United States Code, and for other purposes.",
            body.replace("adding</amendingAction> after subsection (b)", "adding</amendingAction> at the end of subsection (b)"),
        ),
        proof_title="18",
    ).instructions[0]
    assert at_end.action == "add_at_end"
    assert at_end.witness_rule_id == RULE_ADD_AT_END


# ---------------------------------------------------------------------------
# Typed finding for an unsupported / unresolvable instruction (no silent skip)
# ---------------------------------------------------------------------------


def test_named_act_target_yields_unresolved_finding_not_silent_skip():
    # PL 118-24 amends "Section 4(b) of the National Guard ... Act of 2008".
    report = lower_plaw_amendatory(_read("PLAW-118publ24.xml"))
    assert len(report.instructions) == 1
    instr = report.instructions[0]
    assert instr.instruction_status == "unsupported"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == NAMED_ACT_TARGET_UNRESOLVED_FINDING_RULE_ID
    # The unparsed instruction is recorded, never silently dropped.
    assert instr.raw_text
    from lawvm.us_federal.nonpositive import parse_named_act_citation

    cite = parse_named_act_citation(instr.raw_text)
    assert cite is not None
    assert cite.origin_act_key == "110-438"


def test_named_act_note_target_blocks_amending_pl_classification_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Section 586 of the FY2012 NDAA is cited as ``10 U.S.C. 1561 note``.  A
    # classification row for the *amending* PL section must not hijack this
    # uncodified Act-note target and turn it into a body edit at 10:854.
    from lawvm.us_federal.classification_tables import (
        ClassificationEntry,
        ClassificationIndex,
    )

    monkeypatch.setattr(
        "lawvm.us_federal.table3.load_default_table3_resolver",
        lambda: None,
    )
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>Section 586 of the National Defense Authorization Act for "
        "Fiscal Year 2012 (Public Law 112–81; 125 Stat. 1434; 10 U.S.C. 1561 "
        'note) is amended by <amendingAction type="insert">adding</amendingAction> '
        '“<quotedText>new note text</quotedText>”.</content></section>'
    )
    classification = ClassificationIndex(
        [ClassificationEntry(116, 900, "1", 10, "854")]
    )
    report = lower_plaw_amendatory(
        _synthetic_plaw(body),
        statute_id="PL 116-900",
        proof_title="10",
        classification_index=classification,
    )
    instr = report.instructions[0]
    assert instr.target_address is None
    assert instr.operation is None
    assert instr.instruction_status == us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.finding is not None
    assert instr.finding.rule_id == NAMED_ACT_TARGET_UNRESOLVED_FINDING_RULE_ID
    assert "classification row was not used" in instr.finding.message


def test_named_act_target_uses_grounded_table3_lane_when_refs_are_flattened(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A ref-less named Act can resolve through the existing typed Table III lane.

    Source witness: converter-flattened prose such as ``Section 5 of the
    Securities Act of 1933`` carries neither a USC href nor an inline
    parenthetical. The act-name registry and Table III row are independent
    evidence, so the production lowerer may admit the resulting address without
    falling back to a raw-text guess.
    """
    registry = PopularNameRegistry(
        [
            {
                "name": "Securities Act of 1933",
                "acts": [
                    {
                        "raw_name": "Securities Act of 1933",
                        "act_key": "38",
                        "usc_title": "15",
                        "usc_node": "/us/usc/t15/s77e",
                        "origin_ref": "/us/act/1933-05-27/ch38",
                    }
                ],
            }
        ]
    )
    table3 = Table3Resolver(
        [
            Table3Record(
                act_num="38",
                act_congress="73",
                act_section="5",
                usc_title="15",
                usc_section="77e",
                status="",
                public_law="22",
                usckey="k77e",
            )
        ]
    )
    monkeypatch.setattr(
        "lawvm.us_federal.act_name_registry.load_default_act_name_registry",
        lambda: registry,
    )
    monkeypatch.setattr(
        "lawvm.us_federal.table3.load_default_table3_resolver",
        lambda: table3,
    )
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content>Section 5 of the Securities Act of 1933 is amended by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new</quotedText>”.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="15")
    instr = report.instructions[0]
    assert instr.target_address is None
    assert instr.operation is None
    assert instr.instruction_status == "unsupported"
    assert instr.finding is not None
    assert instr.finding.rule_id == (
        us_amendatory.NONPOSITIVE_CODE_PLACEMENT_NOT_WRITE_TARGET_RULE_ID
    )


def test_named_act_target_uses_explicit_public_law_table3_key_without_registry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An explicit originating Public Law closes the popular-name registry gap."""
    table3 = Table3Resolver(
        [
            Table3Record(
                act_num="116-5",
                act_congress="116",
                act_section="4",
                usc_title="15",
                usc_section="777",
                status="",
                public_law="5",
                usckey="k777",
            )
        ]
    )
    monkeypatch.setattr(
        "lawvm.us_federal.table3.load_default_table3_resolver",
        lambda: table3,
    )
    monkeypatch.setattr(
        "lawvm.us_federal.act_name_registry.load_default_act_name_registry",
        lambda: None,
    )
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content>Section 4(b) of the Example Act of 2020 '
        '(Public Law 116–5; 134 Stat. 10) is amended by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new</quotedText>”.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="15")
    instr = report.instructions[0]
    assert instr.target_address is None
    assert instr.operation is None
    assert instr.instruction_status == "unsupported"
    assert instr.finding is not None
    assert instr.finding.rule_id == (
        us_amendatory.NONPOSITIVE_CODE_PLACEMENT_NOT_WRITE_TARGET_RULE_ID
    )


def test_named_act_table3_root_does_not_authorize_child_strike_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A named Act root row cannot be widened to a separately stated child."""
    table3 = Table3Resolver(
        [
            Table3Record(
                act_num="111-84",
                act_congress="111",
                act_section="351",
                usc_title="10",
                usc_section="2642",
                status="",
                public_law="84",
                usckey="k2642",
            )
        ]
    )
    monkeypatch.setattr(
        "lawvm.us_federal.table3.load_default_table3_resolver",
        lambda: table3,
    )
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>Section 351 of the National Defense Authorization Act for "
        "Fiscal Year 2010 (Public Law 111–84; 123 Stat. 2262) is amended by "
        '<amendingAction type="delete">striking</amendingAction> '
        "subsection (b).</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = report.instructions[0]
    assert instr.target_address is None
    assert instr.operation is None
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.finding is not None
    assert instr.finding.rule_id == NAMED_ACT_SUBUNIT_SCOPE_UNPROVEN_FINDING_RULE_ID
    assert "structural child scope" in instr.finding.message
    assert "Section 351" in instr.finding.raw_text


def test_named_act_text_inside_quoted_payload_cannot_become_target() -> None:
    """The named-act lane only scans the unquoted target prefix."""
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content>Part I of title 11, United States Code, is amended by '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“Section 5 of the Securities Act of 1933”.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.target_address is None
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == TARGET_UNRESOLVED_FINDING_RULE_ID


def test_coverage_counts_are_witness_anchored_not_replay():
    report = lower_plaw_amendatory(_read("PLAW-114publ89.xml"))
    cov = report.coverage()
    assert cov["replay_claims"] is False
    assert cov["candidate_claims"] is True
    # Every instruction is accounted: lowered + unsupported == total.
    assert (
        cov["instructions_accepted"] + cov["instructions_needs_review"] + cov["instructions_unsupported"]
        == cov["instructions_total"]
    )
    # There are unlowered forms in this multi-target law -> findings exist.
    assert cov["findings_total"] >= 1


def test_compound_candidate_accounting_survives_json_and_title_projection():
    """Every member of a compound candidate remains visible at each waist."""
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsections (i) through (k) as subsections (j) through (l), respectively.'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instruction = report.instructions[0]

    # One source instruction owns three typed RENUMBER operations.
    assert instruction.operation is not None
    assert len(instruction.extra_operations) == 2
    assert len(report.operations()) == 3
    assert report.coverage()["candidate_operations"] == 3

    # The JSON evidence waist must carry the same three operations, not just the
    # primary member.
    serialized = report.to_jsonable()
    serialized_instruction = serialized["instructions"][0]
    assert serialized_instruction["operation"] is not None
    assert len(serialized_instruction["extra_operations"]) == 2
    expected_group_id = f"us_compound_{instruction.instruction_id}"
    assert serialized_instruction["operation"]["group_id"] == expected_group_id
    assert {
        operation["group_id"] for operation in serialized_instruction["extra_operations"]
    } == {expected_group_id}

    # The title-scoped candidate projection must preserve the extra members too.
    title_report = USTitleEffectCandidateReport(
        title="11",
        rows=(
            USLawCandidateRow(
                identity=PlawMemberIdentity(congress=116, number=900, kind="publ"),
                targets_title=True,
                report=report,
            ),
        ),
    )
    assert len(title_report.operations()) == 3
    assert title_report.coverage()["title_candidate_operations"] == 3

    title_json = title_report.to_jsonable()
    assert len(title_json["operations"]) == 3
    assert len(title_json["laws"][0]["instructions"][0]["extra_operations"]) == 2
    assert {operation["group_id"] for operation in title_json["operations"]} == {
        expected_group_id
    }
    assert [row["public_law"] for row in title_json["scanned_laws"]] == [
        "Public Law 116-900"
    ]
    assert title_json["findings"] == []


def test_candidate_operation_json_preserves_source_anchor() -> None:
    """The candidate operation waist carries the verified source byte proof."""
    from lawvm.core.ir import LegalOperation
    from lawvm.core.provenance import OperationSource, SourceAnchor

    source_anchor = SourceAnchor(
        source_artifact_id="PL 116-900",
        byte_offset=42,
        byte_len=7,
        quote_hash="sha256:" + ("a" * 64),
    )
    operation = LegalOperation(
        op_id="i1",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            path=(("title", "11"), ("section", "101")),
        ),
        source=OperationSource(
            statute_id="PL 116-900",
            source_anchor=source_anchor,
        ),
    )

    projected = us_amendatory._operation_jsonable(operation)
    assert projected is not None
    assert projected["source_anchor"] == source_anchor.as_jsonable()


def test_title_candidate_json_preserves_unlowered_findings() -> None:
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>Part I of title 11, United States Code, is amended by "
        '<amendingAction type="insert">inserting</amendingAction> '
        '“Section 5 of the Securities Act of 1933”.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    assert report.findings

    title_report = USTitleEffectCandidateReport(
        title="11",
        rows=(
            USLawCandidateRow(
                identity=PlawMemberIdentity(congress=116, number=900, kind="publ"),
                targets_title=True,
                report=report,
            ),
        ),
    )
    payload = title_report.to_jsonable()
    assert payload["findings"]
    assert payload["findings"] == [finding.to_jsonable() for finding in report.findings]
    assert payload["laws"][0]["findings"] == payload["findings"]


def test_title_candidate_json_preserves_non_target_scan_receipts() -> None:
    """Coverage rows excluded from lowering remain visible in JSON evidence."""
    targeting = USLawCandidateRow(
        identity=PlawMemberIdentity(congress=116, number=900, kind="publ"),
        targets_title=True,
        report=lower_plaw_amendatory(_synthetic_plaw(
            '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
            '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
            'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
            'by adding subsection (z).</content></section>'
        )),
    )
    non_target = USLawCandidateRow(
        identity=PlawMemberIdentity(congress=117, number=177, kind="publ"),
        targets_title=False,
    )
    report = USTitleEffectCandidateReport(
        title="11",
        rows=(targeting, non_target),
    )

    payload = report.to_jsonable()
    assert len(payload["laws"]) == 1
    assert payload["laws"][0]["public_law"] == "Public Law 116-900"
    assert [row["public_law"] for row in payload["scanned_laws"]] == [
        "Public Law 116-900",
        "Public Law 117-177",
    ]
    excluded = payload["scanned_laws"][1]
    assert excluded["targets_title"] is False
    assert excluded["instructions"] == []
    assert excluded["findings"] == []
    assert payload["coverage"]["laws_scanned"] == len(payload["scanned_laws"])

    compact = report.to_jsonable(include_rows=False)
    assert "laws" not in compact
    assert "scanned_laws" not in compact


# ---------------------------------------------------------------------------
# Window scan over a tmp farchive built from fixtures (NO network)
# ---------------------------------------------------------------------------


def _build_tmp_farchive(tmp_path: Path) -> Path:
    db = tmp_path / "us_fixture.farchive"
    archive = open_us_federal_farchive(db, allow_create=True)
    try:
        for name, (cong, num) in {
            "PLAW-116publ51.xml": (116, 51),
            "PLAW-116publ52.xml": (116, 52),
            "PLAW-117publ177.xml": (117, 177),
            "PLAW-114publ89.xml": (114, 89),
        }.items():
            archive.store(plaw_locator(cong, num), _read(name))
    finally:
        archive.close()
    return db


def test_scan_title_11_over_fixture_farchive(tmp_path):
    db = _build_tmp_farchive(tmp_path)
    archive = open_us_federal_farchive(db, readonly=True)
    try:
        report = scan_title_effect_candidates(archive, title="11", congress_window=(114, 116, 117))
    finally:
        archive.close()
    cov = report.coverage()
    # 116-51 and 116-52 amend title 11; 117-177 (t18) and 114-89 (t21/t35) do not.
    targeting = set(cov["law_labels_targeting_title"])
    assert "PL 116-51" in targeting
    assert "PL 116-52" in targeting
    assert "PL 117-177" not in targeting
    # Two clean accepted Title-11 candidate operations from the two laws.
    assert cov["title_candidate_operations"] == 2
    assert len(report.operations()) == 2
    # All emitted candidate ops are addressed at title 11.
    for op in report.operations():
        assert op.target.path[0] == ("title", "11")
    assert cov["replay_claims"] is False
    assert cov["candidate_claims"] is True


def test_scan_records_findings_for_unlowered_instructions(tmp_path):
    db = _build_tmp_farchive(tmp_path)
    archive = open_us_federal_farchive(db, readonly=True)
    try:
        report = scan_title_effect_candidates(archive, title="11", congress_window=(114, 116, 117))
    finally:
        archive.close()
    # 114-89 targets title 11 only via short-marker false positives? No: it is t21/t35.
    # It should NOT be in the title-11 targeting set, so no unresolved spam from it.
    labels = set(report.coverage()["law_labels_targeting_title"])
    assert "PL 114-89" not in labels
    # The unlowered-finding family id is stable and present in the amendatory module.
    assert UNLOWERED_FINDING_RULE_ID == "us_amendatory_unlowered"


def test_scan_preserves_unavailable_source_receipt() -> None:
    """An enumerated but unreadable law is a typed residual, not a silent skip."""

    class _PartialArchive:
        def locators(self, pattern: str = "%") -> list[str]:
            del pattern
            return [plaw_locator(116, 51), plaw_locator(116, 52)]

        def get(self, locator: str) -> bytes | None:
            if locator == plaw_locator(116, 51):
                return None
            return _read("PLAW-116publ52.xml")

    report = scan_title_effect_candidates(
        _PartialArchive(), title="11", congress_window=(116,)
    )

    coverage = report.coverage()
    assert coverage["laws_scanned"] == 2
    assert coverage["laws_source_unavailable"] == 1
    assert coverage["source_status_counts"] == {"loaded": 1, "unavailable": 1}
    assert coverage["source_findings_total"] == 1
    assert coverage["source_finding_rule_counts"] == {
        SOURCE_UNAVAILABLE_RULE_ID: 1
    }
    assert len(report.operations()) == 1

    source_finding = report.source_findings()[0]
    assert source_finding.rule_id == SOURCE_UNAVAILABLE_RULE_ID
    assert source_finding.public_law == "Public Law 116-51"
    assert source_finding.locator == plaw_locator(116, 51)

    payload = report.to_jsonable()
    assert payload["source_findings"] == [source_finding.to_jsonable()]
    missing_row = next(
        row for row in payload["scanned_laws"] if row["public_law"] == "Public Law 116-51"
    )
    assert missing_row["source_status"] == USCandidateSourceStatus.UNAVAILABLE
    assert missing_row["source_finding"]["rule_id"] == SOURCE_UNAVAILABLE_RULE_ID
    compact = report.to_jsonable(include_rows=False)
    assert compact["source_findings"] == payload["source_findings"]


# ---------------------------------------------------------------------------
# Multi-unit structural strike + inherited-title threading from classification
# ---------------------------------------------------------------------------


def test_multi_unit_structural_strike_lowers_to_one_repeal_per_member():
    # "by striking subsections (a), (c), and (g)" -> one REPEAL per named member,
    # each typed by the prose verb ("subsection"), not positional label form (so a
    # roman-ambiguous letter among siblings is not mis-typed as a clause).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s364">Section 364 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> subsections '
        "(a), (c), and (g).</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_UNIT_LIST
    ops = report.operations()
    assert len(ops) == 3
    for o in ops:
        assert o.action is StructuralAction.REPEAL
    struck = sorted(o.target.leaf_label() for o in ops)
    assert struck == ["a", "c", "g"]
    # Every struck node is typed as a subsection (the prose verb), hanging off s364.
    for o in ops:
        assert o.target.path[:2] == (("title", "11"), ("section", "364"))
        assert o.target.path[-1][0] == "subsection"


def test_future_effective_multi_strike_is_not_an_immediate_repeal():
    # A deferred/sunset multi-unit strike is owned by the temporal layer; lowering it
    # to immediate REPEALs would delete nodes still in force in the window.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>Effective on the date that is 1 year after the date of enactment "
        'of this Act, <ref href="/us/usc/t11/s364">Section 364 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> subsections '
        "(a) and (b).</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    # Future-effective strike is owned by the temporal layer; the FUTURE_EFFECTIVE
    # guard at the top of the strike family emits DEFERRED_AMEND_TO_READ before
    # the multi-unit structural-strike path runs.
    assert instr.finding.rule_id == DEFERRED_AMEND_TO_READ_FINDING_RULE_ID


def test_structural_strike_with_list_conjunction_trailing_semicolon():
    # Nested conforming-amendment leaves end with "; and" or just ";". The single-
    # unit structural strike recognizer must consume the list terminator, not require
    # the raw text to end immediately after the label.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<paragraph identifier="/us/pl/116/900/s1/1"><num value="1">(1) </num>'
        '<content><ref href="/us/usc/t11/s364/b">Section 364(b) of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> paragraph (2); and</content>'
        "</paragraph>"
        '<paragraph identifier="/us/pl/116/900/s1/2"><num value="2">(2) </num>'
        '<content><ref href="/us/usc/t11/s364/c">Section 364(c) of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> paragraph (3).</content>'
        "</paragraph></content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    ops = [o for o in report.operations() if o.action is StructuralAction.REPEAL]
    assert len(ops) == 2
    targets = sorted(str(o.target) for o in ops)
    assert targets == [
        "title:11/section:364/subsection:b/paragraph:2",
        "title:11/section:364/subsection:c/paragraph:3",
    ]


def test_multi_unit_structural_strike_with_list_conjunction():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t11/s364">Section 364 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> subsections '
        "(a), (c), and (g); and</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_UNIT_LIST
    ops = report.operations()
    assert len(ops) == 3
    struck = sorted(o.target.leaf_label() for o in ops)
    assert struck == ["a", "c", "g"]


def test_mixed_nested_structural_strike_list_lowers_typed_chains():
    # The source list mixes paragraph siblings with one explicitly nested
    # subparagraph. Each chain is source-owned; the nested (6)(E) member must
    # not be flattened to paragraph (6) or widened to the whole subsection.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t17/s119/a">Subsection (a) of section 119 '
        'of title 17, United States Code</ref>, <amendingAction type="amend">is '
        'amended</amendingAction> by <amendingAction type="delete">striking</amendingAction> '
        'paragraphs (3), (6)(E), (9), (10), and (13);</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="17")
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_UNIT_LIST
    assert instr.finding is None
    assert [str(op.target) for op in report.operations()] == [
        "title:17/section:119/subsection:a/paragraph:3",
        "title:17/section:119/subsection:a/paragraph:6/subparagraph:E",
        "title:17/section:119/subsection:a/paragraph:9",
        "title:17/section:119/subsection:a/paragraph:10",
        "title:17/section:119/subsection:a/paragraph:13",
    ]
    assert all(op.action is StructuralAction.REPEAL for op in report.operations())


def test_mixed_nested_structural_strike_list_rejects_unowned_separator_tail():
    # A malformed/unsupported connector must remain a typed residual; the
    # scanner may not treat ``or`` as an implicit final list separator.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t17/s119/a">Subsection (a) of section 119 '
        'of title 17, United States Code</ref>, <amendingAction type="amend">is '
        'amended</amendingAction> by <amendingAction type="delete">striking</amendingAction> '
        'paragraphs (3), (6)(E), (9), (10), or (13);</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="17").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID


# ---------------------------------------------------------------------------
# Strike family — page-stamp pruning in _text_of (Fix 1) + compound / range
# forms. Source witnesses drawn from PL 108-136, PL 108-7, PL 109-173.
# ---------------------------------------------------------------------------


def test_text_of_prunes_stat_page_stamp_from_instruction_raw_text():
    # govinfo PLAW USLM interleaves <page> Statutes-at-Large page-break stamps
    # ("117 STAT. 1613") inside the instruction prose, immediately after the
    # trailing list-conjunction. The stamp is editorial pagination, never
    # enacted statutory text — and it would break the structural-strike
    # recognizers' `[.,;]? and? $`-anchored trailing suffix ("(1); and117 STAT.
    # 1613" has no terminator before the stamp). Pruning at _text_of makes the
    # enacted clause flow through clean: "by striking paragraph (1); and".
    body = (
        '<section identifier="/us/pl/108/136/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t11/s364">Section 364 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> paragraph (1)'
        '<page identifier="/us/stat/117/1613">117 STAT. 1613</page>; and</content>'
        "</section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    # A previous failure: the trailing "117 STAT. 1613" stamp broke the
    # _STRIKE_UNIT_RE regex's `[.,;]? and? $` anchor and the instruction fell
    # into STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID. With page stamps pruned at
    # _text_of, the structural-unit strike lowers cleanly.
    assert instr.witness_rule_id == RULE_STRIKE_UNIT
    assert "117 STAT" not in instr.raw_text
    assert instr.raw_text.endswith("by striking paragraph (1); and")
    op = instr.operation
    assert op is not None and op.action is StructuralAction.REPEAL
    assert str(op.target) == "title:11/section:364/paragraph:1"


def test_structural_strike_range_lowers_to_one_repeal_per_member_numeric():
    # "by striking paragraphs (1) through (6)" — a contiguous NUMERIC range
    # strike. Each member of [1..6] lowers to one REPEAL — same accounting
    # shape as RULE_STRIKE_UNIT_LIST. Source witness: PL 108-136 §(3).
    body = (
        '<section identifier="/us/pl/108/136/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s364">Section 364 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> paragraphs '
        "(1) through (6).</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_UNIT_RANGE
    ops = report.operations()
    assert len(ops) == 6
    for op in ops:
        assert op.action is StructuralAction.REPEAL
    labels = [op.target.leaf_label() for op in ops]
    assert labels == ["1", "2", "3", "4", "5", "6"]
    for op in ops:
        assert op.witness_rule_id == RULE_STRIKE_UNIT_RANGE


def test_structural_strike_mixed_range_and_repeated_kind_lowers():
    # PL 116-92 §361(b)(4) names a range and one repeated-noun sibling. The
    # typed parser expands only the explicit subsection members.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s482">Section 482 of title 10, United '
        'States Code</ref> is amended by '
        '<amendingAction type="delete">striking</amendingAction> subsections '
        "(d) through (h) and subsection (j);</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_STRIKE_UNIT_MIXED_RANGE_LIST
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 6
    assert [str(op.target.leaf_label()) for op in ops if op is not None] == [
        "d",
        "e",
        "f",
        "g",
        "h",
        "j",
    ]
    assert all(
        op is not None
        and op.action is StructuralAction.REPEAL
        and op.witness_rule_id == RULE_STRIKE_UNIT_MIXED_RANGE_LIST
        for op in ops
    )


def test_structural_strike_mixed_range_kind_mismatch_stays_residual():
    # Repeating a different noun after the range is not a safe sibling list;
    # preserve the no-quoted-anchor finding rather than coercing its kind.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s482">Section 482 of title 10, United '
        'States Code</ref> is amended by '
        '<amendingAction type="delete">striking</amendingAction> subsections '
        "(d) through (h) and paragraph (j);</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.instruction_status.value == "unsupported"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_92_s361_mixed_structural_strike_lowers():
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 92)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-92",
        enacted="2019-12-20",
        proof_title="10",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s361/b/4")
    )
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_STRIKE_UNIT_MIXED_RANGE_LIST
    ops = (instr.operation, *instr.extra_operations)
    assert [str(op.target.leaf_label()) for op in ops if op is not None] == [
        "d",
        "e",
        "f",
        "g",
        "h",
        "j",
    ]


def test_structural_strike_insert_range_replaces_each_named_payload_member():
    # ``striking paragraphs (1) through (2) and inserting the following new
    # paragraphs`` owns two child replacements.  Replacing subsection (b) with
    # the flattened block would delete its unmentioned lead-in and siblings.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s364/b">Section 364(b) of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> paragraphs '
        '(1) through (2) and <amendingAction type="insert">inserting</amendingAction> '
        'the following new paragraphs:<quotedContent>'
        '<paragraph><num value="1">“(1) </num><content>first new.</content></paragraph>'
        '<paragraph><num value="2">“(2) </num><content>second new.”</content></paragraph>'
        '</quotedContent>.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.instruction_status == us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    ops = report.operations()
    assert len(ops) == 2
    assert [str(op.target) for op in ops] == [
        "title:11/section:364/subsection:b/paragraph:1",
        "title:11/section:364/subsection:b/paragraph:2",
    ]
    assert all(op.action is StructuralAction.REPLACE for op in ops)
    assert {op.group_id for op in ops} == {f"us_compound_{instr.instruction_id}"}
    assert all(RULE_STRIKE_INSERT_UNIT_RANGE in op.provenance_tags for op in ops)
    assert [op.payload.label if op.payload is not None else None for op in ops] == [
        "1",
        "2",
    ]


def test_structural_strike_insert_range_partial_payload_repeals_omitted_members():
    # A typed payload may replace a source-ordered subset of an explicitly
    # struck range; the omitted range members are independently owned REPEALs.
    # Source witness: PL 116-260 §1011(a) / 42 U.S.C. §6872.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s6872">Section 422 of the Energy '
        'Conservation and Production Act (11 U.S.C. 6872)</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> paragraphs '
        '(1) through (3) and <amendingAction type="insert">inserting</amendingAction> '
        'the following:<quotedContent>'
        '<paragraph><num value="1">“(1) </num><content>first new.</content></paragraph>'
        '<paragraph><num value="2">“(2) </num><content>second new.</content></paragraph>'
        '</quotedContent>.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11")
    instr = _accepted_instr(report)
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_UNIT_RANGE_PARTIAL_PAYLOAD
    ops = report.operations()
    assert [op.action for op in ops] == [
        StructuralAction.REPLACE,
        StructuralAction.REPLACE,
        StructuralAction.REPEAL,
    ]
    assert [str(op.target) for op in ops] == [
        "title:11/section:6872/paragraph:1",
        "title:11/section:6872/paragraph:2",
        "title:11/section:6872/paragraph:3",
    ]
    assert {op.group_id for op in ops} == {f"us_compound_{instr.instruction_id}"}
    assert all(RULE_COMPOUND_GROUP_ATOMIC in op.provenance_tags for op in ops)
    assert all(
        RULE_STRIKE_INSERT_UNIT_RANGE_PARTIAL_PAYLOAD in op.provenance_tags
        for op in ops
    )


def test_structural_strike_insert_range_partial_payload_rejects_out_of_order_subset():
    # NEGATIVE: an out-of-source-order payload cannot authorize a guessed range
    # pairing; preserve the existing typed payload residual.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s6872">Section 422 of the Energy '
        'Conservation and Production Act (11 U.S.C. 6872)</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> paragraphs '
        '(1) through (3) and <amendingAction type="insert">inserting</amendingAction> '
        'the following:<quotedContent>'
        '<paragraph><num value="2">“(2) </num><content>second new.</content></paragraph>'
        '<paragraph><num value="1">“(1) </num><content>first new.</content></paragraph>'
        '</quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.operation is None
    assert instr.extra_operations == ()
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_INSERT_UNIT_RANGE_PAYLOAD_FINDING_RULE_ID
    assert instr.witness_rule_id != RULE_STRIKE_INSERT_UNIT_RANGE_PARTIAL_PAYLOAD


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_260_s1011_partial_structural_range_lowers():
    # Real-corpus witness: PL 116-260 §1011(a) strikes paragraphs (1)–(5) but
    # supplies typed replacements only for (1) and (2); (3)–(5) are explicit
    # source-owned repeals.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 260)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-260",
        enacted="2020-12-27",
        proof_title="42",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s1011/a")
    )
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_UNIT_RANGE_PARTIAL_PAYLOAD
    # ``USAmendatoryReport.operations()`` is the complete law-level candidate
    # stream. Scope this witness back to its owning instruction so unrelated
    # improvements elsewhere in PL 116-260 cannot change the local assertion.
    ops = tuple(
        operation
        for operation in (instr.operation, *instr.extra_operations)
        if operation is not None
    )
    assert [op.action for op in ops] == [
        StructuralAction.REPLACE,
        StructuralAction.REPLACE,
        StructuralAction.REPEAL,
        StructuralAction.REPEAL,
        StructuralAction.REPEAL,
    ]
    assert [str(op.target) for op in ops] == [
        "title:42/section:6872/paragraph:1",
        "title:42/section:6872/paragraph:2",
        "title:42/section:6872/paragraph:3",
        "title:42/section:6872/paragraph:4",
        "title:42/section:6872/paragraph:5",
    ]


def test_structural_strike_insert_range_without_new_keyword_preserves_siblings():
    # PL 114-94 §1112(a)(2) says ``striking subsections (d) through (g) and
    # inserting the following:``.  The typed payload contains the struck range
    # plus new trailing siblings (h)–(j); replace d–g and anchor each new sibling
    # after the preceding payload member instead of replacing the whole section.
    body = (
        '<section identifier="/us/pl/114/94/s1112/a/2">'
        '<num value="2">(2)</num><content>'
        '<ref href="/us/usc/t23/s147">section 147 of title 23</ref>, '
        'by <amendingAction type="delete">striking</amendingAction> subsections '
        '(d) through (g) and <amendingAction type="insert">inserting</amendingAction> '
        'the following:<quotedContent>'
        '<subsection><num value="d">“(d) </num><content>new d.</content></subsection>'
        '<subsection><num value="e">“(e) </num><content>new e.</content></subsection>'
        '<subsection><num value="f">“(f) </num><content>new f.</content></subsection>'
        '<subsection><num value="g">“(g) </num><content>new g.</content></subsection>'
        '<subsection><num value="h">“(h) </num><content>new h.</content></subsection>'
        '</quotedContent>.</content></section>'
    )
    report = lower_plaw_amendatory(
        _synthetic_plaw_with_title(
            "To amend title 23, United States Code, and for other purposes.", body
        ),
        proof_title="23",
    )
    instr = report.instructions[0]
    assert instr.instruction_status == us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_UNIT_RANGE
    ops = report.operations()
    assert [op.action for op in ops] == [
        StructuralAction.REPLACE,
        StructuralAction.REPLACE,
        StructuralAction.REPLACE,
        StructuralAction.REPLACE,
        StructuralAction.INSERT,
    ]
    assert [str(op.target) for op in ops] == [
        "title:23/section:147/subsection:d",
        "title:23/section:147/subsection:e",
        "title:23/section:147/subsection:f",
        "title:23/section:147/subsection:g",
        "title:23/section:147/subsection:h",
    ]
    assert ops[-1].anchor == LegalAddress(
        path=(
            ("title", "23"),
            ("section", "147"),
            ("subsection", "g"),
        )
    )
    assert {op.group_id for op in ops} == {f"us_compound_{instr.instruction_id}"}


def test_structural_strike_insert_range_kind_mismatch_stays_held_out():
    # NEGATIVE: the source cannot strike subsections while supplying a typed
    # paragraph payload.  Do not cross the USC level boundary or replace the
    # enclosing section merely because the labels happen to be enumerable.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t23/s147">section 147 of title 23</ref>, '
        'by <amendingAction type="delete">striking</amendingAction> subsections '
        '(d) through (e) and <amendingAction type="insert">inserting</amendingAction> '
        'the following new paragraphs:<quotedContent>'
        '<paragraph><num value="d">“(d) </num><content>wrong d.</content></paragraph>'
        '<paragraph><num value="e">“(e) </num><content>wrong e.”</content></paragraph>'
        '</quotedContent>.</content></section>'
    )
    report = lower_plaw_amendatory(
        _synthetic_plaw_with_title(
            "To amend title 23, United States Code, and for other purposes.", body
        ),
        proof_title="23",
    )
    instr = report.instructions[0]
    assert instr.operation is None
    assert instr.extra_operations == ()
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_INSERT_UNIT_RANGE_PAYLOAD_FINDING_RULE_ID
    assert not report.operations()


def test_strike_insert_paragraph_with_redesignated_qualifier_targets_named_child():
    # PL 117-58 §12001(i)(1)(C) strikes paragraph (6) ``as so redesignated``
    # and supplies its replacement.  The qualifier is lineage context, not a
    # reason to replace the enclosing subsection (a).
    body = (
        '<section identifier="/us/pl/117/58/dA/tII/s12001/i/1/C"><num value="C">'
        '(C) </num><content><ref href="/us/usc/t23/s608/a">Section 608(a) of title 23, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="delete">striking</amendingAction> paragraph (6) '
        '(as so redesignated) and <amendingAction type="insert">inserting</amendingAction> '
        'the following:<quotedContent><paragraph><num value="6">“(6) </num>'
        '<content>Administrative costs are limited to $10,000,000.</content>'
        '</paragraph></quotedContent>.</content></section>'
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(
            _synthetic_plaw_with_title(
                "To amend title 23, United States Code, and for other purposes.", body
            ),
            proof_title="23",
        )
    )
    assert instr.action == "strike_insert"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.REPLACE
    assert op.target == LegalAddress(
        path=(
            ("title", "23"),
            ("section", "608"),
            ("subsection", "a"),
            ("paragraph", "6"),
        )
    )
    assert op.payload is not None
    assert "(6) Administrative costs" in op.payload.text


def test_strike_insert_nested_paragraph_targets_subparagraph_not_parent():
    # PL 114-94 §1110(1) says ``striking paragraph (2)(A)``.  The nested
    # subparagraph is the named target; replacing paragraph (2) would erase its
    # heading and the untouched sibling subparagraph (B).
    body = (
        '<section identifier="/us/pl/114/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t23/s143/b">Section 143(b) of title 23, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> paragraph (2)(A) '
        'and <amendingAction type="insert">inserting</amendingAction> the following:'
        '<quotedContent><subparagraph><num value="A">“(A) </num><content>new A.</content>'
        '</subparagraph></quotedContent>.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23")
    instr = report.instructions[0]
    assert instr.action == "strike_insert"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT
    assert instr.operation is not None
    assert instr.operation.target == LegalAddress(
        path=(
            ("title", "23"),
            ("section", "143"),
            ("subsection", "b"),
            ("paragraph", "2"),
            ("subparagraph", "A"),
        )
    )


def test_heading_for_nested_paragraph_scope_targets_named_paragraph():
    # PL 114-94 §1110(2) uses ``in the heading for paragraph (8) by inserting``.
    # The ``for`` heading form and the comma-less ``by`` boundary both carry a
    # typed paragraph scope; patching subsection (b) would hit the wrong
    # occurrence of the heading text.
    body = (
        '<section identifier="/us/pl/114/900/s2"><num value="2">SEC. 2. </num>'
        '<content><ref href="/us/usc/t23/s143/b">Section 143(b) of title 23, United '
        'States Code</ref>, (1) in the heading for paragraph (8) by '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>block grant</quotedText>” after '
        '“<quotedText>surface transportation</quotedText>”.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23")
    instr = report.instructions[0]
    expected = LegalAddress(
        path=(
            ("title", "23"),
            ("section", "143"),
            ("subsection", "b"),
            ("paragraph", "8"),
        )
    )
    assert instr.target_address == expected
    assert instr.operation is not None
    assert instr.operation.target == expected


def test_structural_strike_insert_range_extra_payload_member_stays_held_out():
    # An extra typed sibling outside the explicitly struck range must not be
    # smuggled into the partial replacement/repeal group.  The typed payload
    # residual keeps that source lane visible.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s364/b">Section 364(b) of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> paragraphs '
        '(1) through (2) and <amendingAction type="insert">inserting</amendingAction> '
        'the following new paragraphs:<quotedContent>'
        '<paragraph><num value="1">“(1) replacement one.</num></paragraph>'
        '<paragraph><num value="3">“(3) unstruck sibling.</num></paragraph>'
        '</quotedContent>.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_INSERT_UNIT_RANGE_PAYLOAD_FINDING_RULE_ID
    assert not report.operations()


def test_structural_strike_insert_list_replaces_struck_children_and_inserts_new_siblings():
    # A list form may replace the named children and continue with newly created
    # siblings in the quoted block.  The enclosing section is not a legal target:
    # ``(a)`` and ``(b)`` are REPLACEs, while ``(c)`` is an anchored INSERT after
    # ``(b)``.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s364">Section 364 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> subsections '
        '(a), (b) and <amendingAction type="insert">inserting</amendingAction> '
        'the following new subsections:<quotedContent>'
        '<subsection><num value="a">“(a) </num><content>new a.</content></subsection>'
        '<subsection><num value="b">“(b) </num><content>new b.</content></subsection>'
        '<subsection><num value="c">“(c) </num><content>new c.”</content></subsection>'
        '</quotedContent>.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_UNIT_LIST
    assert instr.finding is None
    ops = report.operations()
    assert len(ops) == 3
    assert [op.action for op in ops] == [
        StructuralAction.REPLACE,
        StructuralAction.REPLACE,
        StructuralAction.INSERT,
    ]
    assert [str(op.target) for op in ops] == [
        "title:11/section:364/subsection:a",
        "title:11/section:364/subsection:b",
        "title:11/section:364/subsection:c",
    ]
    assert ops[2].anchor == LegalAddress(
        path=(("title", "11"), ("section", "364"), ("subsection", "b"))
    )
    assert {op.group_id for op in ops} == {f"us_compound_{instr.instruction_id}"}


def test_structural_strike_insert_list_without_new_keyword_preserves_siblings():
    # PL 114-94 §1109(b)(1) says ``striking subsections (a), (b), (c), and
    # (d) and inserting the following``.  The omitted ``new subsections`` noun
    # is only transport syntax; typed direct children still authorize one
    # replacement per struck sibling, never a whole-section replacement.
    body = (
        '<section identifier="/us/pl/114/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t23/s133">Section 133 of title 23, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> subsections '
        '(a), (b), (c), and (d) and <amendingAction type="insert">inserting</amendingAction> '
        'the following:<quotedContent>'
        '<subsection><num value="a">“(a) </num><content>new a.</content></subsection>'
        '<subsection><num value="b">“(b) </num><content>new b.</content></subsection>'
        '<subsection><num value="c">“(c) </num><content>new c.</content></subsection>'
        '<subsection><num value="d">“(d) </num><content>new d.”</content></subsection>'
        '</quotedContent>.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23")
    instr = report.instructions[0]
    assert instr.action == "strike_insert"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_UNIT_LIST
    assert instr.finding is None
    ops = report.operations()
    assert len(ops) == 4
    assert [op.action for op in ops] == [StructuralAction.REPLACE] * 4
    assert [str(op.target) for op in ops] == [
        "title:23/section:133/subsection:a",
        "title:23/section:133/subsection:b",
        "title:23/section:133/subsection:c",
        "title:23/section:133/subsection:d",
    ]
    assert {op.group_id for op in ops} == {f"us_compound_{instr.instruction_id}"}


def test_structural_strike_insert_list_partial_payload_repeals_unreplaced_members():
    # PL 116-92 §581(a)(3)(A) strikes paragraphs (1)–(4) but supplies a typed
    # replacement only for paragraph (1).  The remaining named paragraphs are
    # intentionally repealed; they are not an incomplete payload to be guessed
    # into replacements or silently retained as siblings.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s1126/d">Subsection (d) of section 1126 '
        'of title 10, United States Code</ref>, <amendingAction type="amend">is '
        'amended</amendingAction> by <amendingAction type="delete">striking</amendingAction> '
        'paragraphs (1), (2), (3), and (4) and '
        '<amendingAction type="insert">inserting</amendingAction> the following new '
        'paragraph (1):<quotedContent><paragraph><num value="1">“(1) </num>'
        '<content>The next of kin is determined under this subsection.</content>'
        '</paragraph></quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(
        _synthetic_plaw(body), proof_title="10"
    ).instructions[0]
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_UNIT_LIST_PARTIAL_PAYLOAD
    ops = [op for op in (instr.operation, *instr.extra_operations) if op is not None]
    assert [op.action for op in ops] == [
        StructuralAction.REPLACE,
        StructuralAction.REPEAL,
        StructuralAction.REPEAL,
        StructuralAction.REPEAL,
    ]
    assert [op.target.leaf_label() for op in ops] == ["1", "2", "3", "4"]
    assert all(
        op.witness_rule_id == RULE_STRIKE_INSERT_UNIT_LIST_PARTIAL_PAYLOAD
        and op.group_id == f"us_compound_{instr.instruction_id}"
        for op in ops
    )
    assert ops[0].payload is not None
    assert "next of kin" in ops[0].payload.text


def test_structural_strike_insert_list_extra_partial_payload_label_stays_held_out():
    # NEGATIVE: a typed payload label outside the struck list is not a license
    # to invent a new sibling placement.  The conservative full-list residual
    # remains visible instead of mixing a partial replacement with an INSERT.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s1126/d">Subsection (d) of section 1126 '
        'of title 10, United States Code</ref>, <amendingAction type="amend">is '
        'amended</amendingAction> by <amendingAction type="delete">striking</amendingAction> '
        'paragraphs (1), (2), (3), and (4) and '
        '<amendingAction type="insert">inserting</amendingAction> the following new '
        'paragraphs:<quotedContent><paragraph><num value="1">“(1) </num>'
        '<content>new one.</content></paragraph><paragraph><num value="5">“(5) </num>'
        '<content>unowned new sibling.</content></paragraph></quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(
        _synthetic_plaw(body), proof_title="10"
    ).instructions[0]
    assert instr.operation is None
    assert instr.extra_operations == ()
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_INSERT_UNIT_LIST_PAYLOAD_FINDING_RULE_ID
    assert instr.witness_rule_id == STRIKE_INSERT_UNIT_LIST_PAYLOAD_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_92_s581_partial_structural_list_payload_lowers():
    # Real-corpus witness: PL 116-92 §581(a)(3)(A) / 10 U.S.C. §1126(d).
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 92)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-92",
        enacted="2019-12-20",
        proof_title="10",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s581/a/3/A")
    )
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_UNIT_LIST_PARTIAL_PAYLOAD
    ops = [op for op in (instr.operation, *instr.extra_operations) if op is not None]
    assert [op.action for op in ops] == [
        StructuralAction.REPLACE,
        StructuralAction.REPEAL,
        StructuralAction.REPEAL,
        StructuralAction.REPEAL,
    ]
    assert [str(op.target) for op in ops] == [
        "title:10/section:1126/subsection:d/paragraph:1",
        "title:10/section:1126/subsection:d/paragraph:2",
        "title:10/section:1126/subsection:d/paragraph:3",
        "title:10/section:1126/subsection:d/paragraph:4",
    ]
    assert ops[0].payload is not None
    assert "next of kin" in ops[0].payload.text


def test_structural_strike_insert_list_flattened_payload_stays_held_out():
    # A flattened quotedContent block has no typed child boundary.  It must not
    # fall back to replacing the enclosing section or inventing sibling anchors.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s364">Section 364 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> subsections '
        '(a), (b) and <amendingAction type="insert">inserting</amendingAction> '
        'the following new subsections:<quotedContent>(a) new a. (b) new b. (c) new c.'
        '</quotedContent>.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.operation is None
    assert instr.extra_operations == ()
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_INSERT_UNIT_LIST_PAYLOAD_FINDING_RULE_ID
    assert not report.operations()


def test_structural_strike_range_lowers_to_one_repeal_per_member_alpha():
    # "(i) through (k)" — single-letter alphabetic range enumerable by char offset.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s364">Section 364 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> subparagraphs '
        "(i) through (k).</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_UNIT_RANGE
    ops = report.operations()
    assert len(ops) == 3
    labels = sorted(op.target.leaf_label() for op in ops)
    assert labels == ["i", "j", "k"]


def test_structural_strike_range_roman_numeral_refused_not_guessed():
    # "(i) through (iv)" — multi-char roman-numeral range IS NOT enumerable from
    # arithmetic alone (iv != 4 in the source-code sense — it could be 1..4 or
    # i..iv as roman numerals; the deterministic enumeration doesn't exist).
    # Hold out as STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID rather than guess.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s364">Section 364 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> subparagraphs '
        "(i) through (iv).</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID


def test_structural_strike_range_through_typo_is_typed_and_strict_rejectable():
    # Historical-tolerance lane: the source says ``though`` where the range
    # connector must be ``through``. The candidates remain explicit REPEALs,
    # while the finding preserves the source pathology for strict consumers.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s2534/c">Section 2534(c) of title 10, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> paragraphs '
        '(2) though (5);</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_UNIT_RANGE_THOUGH
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_STRIKE_UNIT_RANGE_THOUGH
    assert [op.target.leaf_label() for op in report.operations()] == [
        "2",
        "3",
        "4",
        "5",
    ]
    assert all(
        RULE_STRIKE_UNIT_RANGE_THOUGH in op.provenance_tags
        for op in report.operations()
    )


def test_real_pl116_283_excerpt_lowers_historical_range_connector_typo():
    # Exact USLM excerpt from PL 116-283 §845(a)(3)(B).
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s845a3B.xml"), proof_title="10"
    )
    instr = report.instructions[0]
    assert instr.instruction_id.endswith("/s845/a/3/B")
    assert instr.witness_rule_id == RULE_STRIKE_UNIT_RANGE_THOUGH
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_STRIKE_UNIT_RANGE_THOUGH
    assert [str(op.target) for op in report.operations()] == [
        "title:10/section:2534/subsection:c/paragraph:2",
        "title:10/section:2534/subsection:c/paragraph:3",
        "title:10/section:2534/subsection:c/paragraph:4",
        "title:10/section:2534/subsection:c/paragraph:5",
    ]


def test_structural_strike_list_with_explicit_parent_chain_lowers_children():
    # The explicit ``of paragraph (1)(B)`` scope is part of the legal target;
    # stripping it and applying the clauses directly under the section would
    # violate the mutation boundary.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t14/s4902">Section 4902 of title 14, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> clauses (i) and '
        '(ii) of paragraph (1)(B);</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="14")
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_UNIT_EXPLICIT_PARENT_CONTEXT
    assert instr.finding is None
    assert [str(op.target) for op in report.operations()] == [
        "title:14/section:4902/paragraph:1/subparagraph:B/clause:i",
        "title:14/section:4902/paragraph:1/subparagraph:B/clause:ii",
    ]
    assert all(
        op.witness_rule_id == RULE_STRIKE_UNIT_EXPLICIT_PARENT_CONTEXT
        and RULE_STRIKE_UNIT_EXPLICIT_PARENT_CONTEXT in op.provenance_tags
        for op in report.operations()
    )


def test_structural_strike_singular_explicit_parent_chain_lowers_child():
    # The singular ``of subsection (a)`` scope is part of the legal target;
    # applying paragraph (4) directly under the section would cross the
    # mutation boundary. This is the same typed parent-chain family as the
    # sibling-list form above, with one source-owned child.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t2/s288">Section 288 of title 2, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> paragraph (4) '
        'of subsection (a);</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="2")
    instr = report.instructions[0]
    expected = "title:2/section:288/subsection:a/paragraph:4"
    assert instr.witness_rule_id == RULE_STRIKE_UNIT_EXPLICIT_PARENT_CONTEXT
    assert instr.finding is None
    assert instr.operation is not None
    assert str(instr.operation.target) == expected
    assert instr.operation.action is StructuralAction.REPEAL
    assert RULE_STRIKE_UNIT_EXPLICIT_PARENT_CONTEXT in instr.operation.provenance_tags


def test_structural_strike_singular_explicit_parent_scope_conflict_stays_unlowered():
    # A same-level target with a different explicit parent is a scope conflict,
    # not permission to append subsection (a) or search another sibling.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t14/s4902/b">Section 4902(b) of title 14, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> paragraph (4) '
        'of subsection (a);</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="14").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID


def test_structural_strike_plural_parent_scope_stays_unlowered():
    # A plural parent list has no pairwise/cross-product authority in this
    # family. It must not be silently attached to the first parent.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t14/s4902">Section 4902 of title 14, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> clauses (i) and '
        '(ii) of paragraphs (1) and (2);</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="14").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID


def test_real_pl116_283_excerpt_lowers_explicit_parent_strike_list():
    # Exact USLM excerpt from PL 116-283 §8101(4). The source target is the
    # section, while the operative clause names paragraph (1)(B) explicitly.
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s8101-4.xml"), proof_title="14"
    )
    instr = report.instructions[0]
    assert instr.instruction_id.endswith("/s8101/4")
    assert instr.witness_rule_id == RULE_STRIKE_UNIT_EXPLICIT_PARENT_CONTEXT
    assert instr.finding is None
    assert [str(op.target) for op in report.operations()] == [
        "title:14/section:4902/paragraph:1/subparagraph:B/clause:i",
        "title:14/section:4902/paragraph:1/subparagraph:B/clause:ii",
    ]


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_94_s212_singular_explicit_parent_strike_lowers():
    # Canonical witness: PL 116-94 §212(a)(3)(I)(i) says ``by striking paragraph
    # (4) of subsection (a); and``. The source target is inherited from the
    # preceding sibling, while the operative parent phrase proves the child
    # path under 2 U.S.C. §288.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 94)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-94",
        enacted="2019-12-20",
        proof_title="2",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s212/a/3/I/i")
    )
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_STRIKE_UNIT_EXPLICIT_PARENT_CONTEXT
    assert instr.operation is not None
    assert instr.operation.target == LegalAddress(
        path=(
            ("title", "2"),
            ("section", "288"),
            ("subsection", "a"),
            ("paragraph", "4"),
        )
    )


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_94_s1102_mixed_nested_structural_strike_lowers():
    # Canonical witness: PL 116-94 §1102(a)(1)(B) says ``by striking paragraphs
    # (3), (6)(E), (9), (10), and (13); and`` in 17 U.S.C. §119(a). The nested
    # subparagraph remains below paragraph (6), while the other four members
    # remain paragraph siblings.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 94)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-94",
        enacted="2019-12-20",
        proof_title="17",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s1102/a/1/B")
    )
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_STRIKE_UNIT_LIST
    assert [str(op.target) for op in ((instr.operation,) if instr.operation else ()) + instr.extra_operations] == [
        "title:17/section:119/subsection:a/paragraph:3",
        "title:17/section:119/subsection:a/paragraph:6/subparagraph:E",
        "title:17/section:119/subsection:a/paragraph:9",
        "title:17/section:119/subsection:a/paragraph:10",
        "title:17/section:119/subsection:a/paragraph:13",
    ]


def test_compound_strike_and_redesignate_lowers_ordered_strike_and_renumber_ops():
    # "by striking paragraph (4) and redesignating paragraphs (5) through (7) as
    # paragraphs (4) through (6), respectively" — a true compound whose two
    # canonical clauses both lower. The strike lands first, then the redesignation
    # range moves the remaining paragraphs into the vacated labels. Source witness:
    # PL 108-203 §(B).
    body = (
        '<section identifier="/us/pl/108/203/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s364">Section 364 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> paragraph (4) '
        'and redesignating paragraphs (5) through (7) as paragraphs (4) through (6), '
        "respectively.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_UNIT
    ops = report.operations()
    assert [op.action for op in ops] == [
        StructuralAction.REPEAL,
        StructuralAction.RENUMBER,
        StructuralAction.RENUMBER,
        StructuralAction.RENUMBER,
    ]
    assert [str(op.target) for op in ops] == [
        "title:11/section:364/paragraph:4",
        "title:11/section:364/paragraph:7",
        "title:11/section:364/paragraph:6",
        "title:11/section:364/paragraph:5",
    ]
    assert [str(op.destination) for op in ops[1:]] == [
        "title:11/section:364/paragraph:6",
        "title:11/section:364/paragraph:5",
        "title:11/section:364/paragraph:4",
    ]
    assert all(
        RULE_STRIKE_REDESIGNATE_COMPOUND in op.provenance_tags for op in ops
    )
    assert instr.finding is None


def test_compound_strike_list_does_not_scope_to_secondary_redesignation():
    # PL 114-94 §2001(g)(2)(C) strikes paragraphs (4) and (6), then
    # redesignates paragraph (5).  The secondary redesignation is not the
    # target scope for the strike list; otherwise the emitted targets become
    # paragraph (5)/paragraph (4) and delete the wrong descendants.
    body = (
        '<section identifier="/us/pl/114/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t23/s608/a">Section 608(a) of title 23, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> paragraphs (4) '
        'and (6) and redesignating paragraphs (5) through (7) as paragraphs (4) '
        'through (6), respectively.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23")
    instr = report.instructions[0]
    assert instr.operation is not None
    ops = report.operations()
    assert [str(op.target) for op in ops[:2]] == [
        "title:23/section:608/subsection:a/paragraph:4",
        "title:23/section:608/subsection:a/paragraph:6",
    ]
    assert [str(op.target) for op in ops[2:]] == [
        "title:23/section:608/subsection:a/paragraph:7",
        "title:23/section:608/subsection:a/paragraph:6",
        "title:23/section:608/subsection:a/paragraph:5",
    ]


def test_compound_strike_and_redesignate_does_not_fire_on_list_strike():
    # Negative test: "by striking subparagraphs (III) and (IV) of clause (i)" is
    # a list strike — the "and" connector joins labels, not actions. The
    # compound-cut regex must NOT fire (strike is excluded from the secondary-
    # verb alternation).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s364">Section 364 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> subclauses '
        "(III) and (IV) of clause (i); and</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    # We DO NOT expect the compound-cut to fire here — the strike didn't lower
    # because the trailing "of clause (i)" suffix breaks _STRIKE_UNIT_LIST_RE's
    # $ anchor. But that's a different failure mode from compound cut. Most
    # importantly: no RULE_STRIKE_COMPOUND_HELD_OUT in the audit trail.
    op = instr.operation
    if op is not None:
        assert RULE_STRIKE_COMPOUND_HELD_OUT not in op.provenance_tags


def test_redesignate_then_destination_strike_insert_lowers_in_source_order():
    # Reverse-order compound witness: the source relabels subsection (d) as
    # (e), then patches text in ``that subsection``. The phrase patch must target
    # the destination (e), never the still-live source (d), and both members are
    # one atomic legal act.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s2377">Section 2377 of title 10, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsection (d) as subsection (e), and in that subsection by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>subsection (c)</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>subsections (c) and (d)</quotedText>”; and</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = report.instructions[0]
    ops = report.operations()
    assert instr.witness_rule_id == RULE_REDESIGNATE_STRIKE_INSERT_COMPOUND
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_REDESIGNATE_STRIKE_INSERT_COMPOUND
    assert [op.action for op in ops] == [
        StructuralAction.RENUMBER,
        StructuralAction.TEXT_PATCH,
    ]
    assert ops[0].target == LegalAddress(
        path=(("title", "10"), ("section", "2377"), ("subsection", "d"))
    )
    assert ops[0].destination == LegalAddress(
        path=(("title", "10"), ("section", "2377"), ("subsection", "e"))
    )
    assert ops[1].target == ops[0].destination
    assert ops[1].text_patch is not None
    assert ops[1].text_patch.selector.match_text == "subsection (c)"
    assert ops[1].text_patch.replacement == "subsections (c) and (d)"
    assert all(RULE_REDESIGNATE_STRIKE_INSERT_COMPOUND in op.provenance_tags for op in ops)
    assert len({op.group_id for op in ops}) == 1


def test_redesignate_then_such_subparagraph_strike_insert_lowers_in_source_order():
    # Forward-order variant from PL 114-92 §2813: subparagraph (B) becomes
    # (A), then ``in such subparagraph`` scopes the phrase patch to the new
    # destination.  The comma-bearing ``and, in such`` transport spelling is
    # source-owned grammar, not a generic text fallback.
    body = (
        '<section identifier="/us/pl/114/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s2688">Section 2688 of title 10, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subparagraph (B) as subparagraph (A) and, in such subparagraph, by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>utility system;</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>utility system or operation</quotedText>”.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = report.instructions[0]
    ops = report.operations()
    assert instr.witness_rule_id == RULE_REDESIGNATE_STRIKE_INSERT_COMPOUND
    assert [op.action for op in ops] == [
        StructuralAction.RENUMBER,
        StructuralAction.TEXT_PATCH,
    ]
    assert str(ops[0].target) == "title:10/section:2688/subparagraph:B"
    assert str(ops[0].destination) == "title:10/section:2688/subparagraph:A"
    assert ops[1].target == ops[0].destination
    assert ops[1].text_patch is not None
    assert ops[1].text_patch.replacement == "utility system or operation"
    assert len({op.group_id for op in ops}) == 1


def test_redesignate_destination_strike_insert_requires_that_subunit_witness():
    # Nearby form without the destination pronoun is not this family. It may
    # retain the ordinary quoted phrase patch, but it must not mint a RENUMBER
    # from a surface redesignation mention.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s2377">Section 2377 of title 10, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsection (d) as subsection (e), and by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>subsection (c)</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>subsections (c) and (d)</quotedText>”.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = report.instructions[0]
    ops = report.operations()
    assert RULE_REDESIGNATE_STRIKE_INSERT_COMPOUND not in {
        op.witness_rule_id for op in ops
    }
    assert all(op.action is StructuralAction.TEXT_PATCH for op in ops)


def test_sentence_strike_range_recognized_as_typed_finding():
    # "striking the second and third sentences" — a multi-sentence range that
    # cannot be located deterministically from prose alone. The old
    # _SENTENCE_STRIKE_RE only matched "striking the <one-optional-ordinal>
    # sentence" (singular); plutal compounds fell into the generic
    # STRIKE_NO_QUOTED_ANCHOR bucket. The extended regex recognizes the plural
    # form so it stays held out as the specific SENTENCE_STRIKE typed finding.
    body = (
        '<section identifier="/us/pl/108/136/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s364">Section 364 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> the second and '
        "third sentences.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.finding is not None
    assert instr.finding.rule_id == SENTENCE_STRIKE_FINDING_RULE_ID


def test_sentence_strike_count_form_recognized_as_typed_finding():
    # "striking the last two sentences" — count form ("two/three/four/five
    # sentences"). Same hold-out discipline.
    body = (
        '<section identifier="/us/pl/108/136/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s364">Section 364 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> the last two '
        "sentences.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.finding is not None
    assert instr.finding.rule_id == SENTENCE_STRIKE_FINDING_RULE_ID


def test_strike_duplicate_punctuation_lowers_to_targeted_text_replace():
    # PL 116-283 §862(d)(2)(A)(i)(I) / 15 U.S.C. §645(d)(1): the source names
    # the second comma by its structural relation to the first. Lowering the
    # duplicate pair ```,,``` to one comma is deterministic inside the resolved
    # paragraph and does not require a guessed quoted operand.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t15/s645/d/1">Section 645(d)(1) of title 15, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> the comma that '
        'immediately follows another comma; and</content></section>'
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="15")
    )
    assert instr.action == "strike_duplicate_punct"
    assert instr.witness_rule_id == RULE_STRIKE_DUPLICATE_PUNCT
    op = instr.operation
    assert op is not None
    assert op.target == LegalAddress(
        path=(
            ("title", "15"),
            ("section", "645"),
            ("subsection", "d"),
            ("paragraph", "1"),
        )
    )
    patch = _patch(instr)
    assert patch.selector.match_text == ",,"
    assert patch.selector.occurrence == 0
    assert patch.replacement == ","

    section = UscSection(
        title=15,
        section="645",
        heading="",
        address=usc_section_address(15, "645"),
        statutory_text="(d) (1) The old phrase,, and the rest.",
        source_credit_raw="",
        repealed=False,
        paragraphs=(
            UscStatutoryParagraph(indent_depth=0, css_class="", text="(d)"),
            UscStatutoryParagraph(
                indent_depth=1,
                css_class="",
                text="(1) The old phrase,, and the rest.",
            ),
        ),
    )
    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == "(d) (1) The old phrase, and the rest."


def test_strike_duplicate_punctuation_compound_tail_stays_out_of_family():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t15/s645">Section 645 of title 15, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> the comma that '
        'immediately follows another comma and by '
        '<amendingAction type="redesignate">redesignating</amendingAction> '
        'paragraph (1) as paragraph (2).</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="15").instructions[0]
    assert instr.action == "strike"
    assert instr.witness_rule_id != RULE_STRIKE_DUPLICATE_PUNCT


def test_strike_second_period_at_end_lowers_to_terminal_duplicate_patch():
    # PL 114-94 §4005(c)(3)(B) / 23 U.S.C. §405(d)(7)(D) says to strike the
    # second period at the end. The source names a duplicate-period pair, so the
    # typed terminal selector removes only ``..`` in subparagraph (D), not every
    # period in the enclosing section.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/c"><num value="c">(c) </num>'
        '<chapeau><ref href="/us/usc/t23/s405/d">Section 405(d) of title 23, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>—'
        '</chapeau><paragraph identifier="/us/pl/116/900/s1/c/3">'
        '<num value="3">(3) </num><chapeau>in paragraph (7)—</chapeau>'
        '<subparagraph identifier="/us/pl/116/900/s1/c/3/B"><num value="B">(B) </num>'
        '<content>in subparagraph (D) by <amendingAction type="delete">striking</amendingAction> '
        'the second period at the end.</content></subparagraph></paragraph>'
        '</subsection></section>'
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23")
    )
    assert instr.action == "strike_second_period_at_end"
    assert instr.witness_rule_id == RULE_STRIKE_SECOND_PERIOD_AT_END
    op = instr.operation
    assert op is not None
    assert op.target == LegalAddress(
        path=(
            ("title", "23"),
            ("section", "405"),
            ("subsection", "d"),
            ("paragraph", "7"),
            ("subparagraph", "D"),
        )
    )
    patch = _patch(instr)
    assert patch.selector.match_text == ".."
    assert patch.selector.occurrence == -1
    assert patch.selector.occurrence_mode == "Last"
    assert patch.replacement == "."

    section = synthetic_usc_section(
        title=23,
        section="405",
        text=(
            "(a) A. (b) B. (c) C. (d) Impaired. (7) Eligibility.— "
            "(A) Alpha. (B) Beta. (C) High. (D) Low-range state.—The term "
            "is 0.30 or lower.. (E) Mid-range state.—Other."
        ),
    )
    outcome = _materialize_one(op, section.statutory_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert "0.30 or lower." in materialized
    assert "0.30 or lower.." not in materialized
    assert "(E) Mid-range state.—Other." in materialized


def test_strike_second_period_at_end_compound_tail_is_typed_residual():
    # A secondary action cannot be silently dropped after the punctuation strike.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t23/s405/d/7/D">Subparagraph (D) of '
        'paragraph (7) of section 405 of title 23, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the second period '
        'at the end and by <amendingAction type="redesignate">redesignating</amendingAction> '
        'paragraph (1) as paragraph (2).</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23").instructions[0]
    assert instr.operation is None
    assert instr.instruction_status == us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.finding is not None
    assert (
        instr.finding.rule_id
        == STRIKE_SECOND_PERIOD_AT_END_UNRECOGNIZED_FINDING_RULE_ID
    )


def test_strike_first_period_at_end_does_not_fire_second_period_rule():
    # Nearby positional prose names a single first period, not the published
    # duplicate-period correction; it remains on the generic typed strike lane.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t23/s405/d/7/D">Subparagraph (D) of '
        'paragraph (7) of section 405 of title 23, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the first period '
        'at the end.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23").instructions[0]
    assert instr.witness_rule_id != RULE_STRIKE_SECOND_PERIOD_AT_END
    assert instr.operation is None


def test_strike_period_after_dash_lowers_to_exact_em_dash_pair():
    # PL 116-283 §1081(a)(45) / 10 U.S.C. §8680(a)(2)(C)(ii): the source names
    # the full stop after the statutory em dash, not an arbitrary period in the
    # clause. The typed selector keeps the exact ``—.`` pair and replay removes
    # only the full stop.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s8680/a/2/C/ii">Section 8680(a)(2)(C)(ii) '
        'of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the period after '
        'the dash; and</content></section>'
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    )
    assert instr.action == "strike_punct_after_dash"
    assert instr.witness_rule_id == RULE_STRIKE_PUNCT_AFTER_DASH
    op = instr.operation
    assert op is not None
    assert op.target == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "8680"),
            ("subsection", "a"),
            ("paragraph", "2"),
            ("subparagraph", "C"),
            ("clause", "ii"),
        )
    )
    patch = _patch(instr)
    assert patch.selector.match_text == "—."
    assert patch.selector.occurrence == 0
    assert patch.selector.occurrence_mode == "Auto"
    assert patch.replacement == "—"

    section = UscSection(
        title=10,
        section="8680",
        heading="",
        address=usc_section_address(10, "8680"),
        statutory_text="(a) (2) (C) (ii) The term means—.",
        source_credit_raw="",
        repealed=False,
        paragraphs=(
            UscStatutoryParagraph(indent_depth=0, css_class="", text="(a)"),
            UscStatutoryParagraph(indent_depth=1, css_class="", text="(2)"),
            UscStatutoryParagraph(indent_depth=2, css_class="", text="(C)"),
            UscStatutoryParagraph(
                indent_depth=3,
                css_class="",
                text="(ii) The term means—.",
            ),
        ),
    )
    outcome = _materialize_one(op, section.statutory_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == "(a) (2) (C) (ii) The term means—"


def test_strike_period_after_dash_compound_tail_stays_out_of_family():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s8680/a/2/C/ii">Section 8680(a)(2)(C)(ii) '
        'of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the period after '
        'the dash and by <amendingAction type="redesignate">redesignating</amendingAction> '
        'paragraph (1) as paragraph (2).</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.action == "strike"
    assert instr.witness_rule_id != RULE_STRIKE_PUNCT_AFTER_DASH


def test_end_punct_strike_insert_with_quoted_anchor_and_word_insert():
    # "by striking '; and' at the end of paragraph (2) and inserting a period" —
    # Pattern B with the WORD insert form. Previously the regex required the
    # insert to be a QUOTED literal; the "a period" word form fell into
    # STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID. With word_ins_end added,
    # the regex matches and the OP lowers to TEXT_REPLACE on the quoted anchor.
    # Source witness: PL 108-136 §3058 "(iv) by striking "; and" at the end of
    # paragraph (2) and inserting a period; and".
    body = (
        '<section identifier="/us/pl/108/136/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<paragraph identifier="/us/pl/108/136/s1/1"><num value="1">(1) </num>'
        '<content><ref href="/us/usc/t11/s364/b">Section 364(b) of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> “; and” at the end '
        'of paragraph (2) and <amendingAction type="insert">inserting</amendingAction> '
        "a period; and</content>"
        "</paragraph></content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    op = instr.operation
    assert op is not None
    patch = op.text_patch
    assert patch is not None
    assert patch.selector.match_text == "; and"
    assert patch.replacement == "."
    # The op anchors on the named sub-unit (paragraph (2)), one level below the
    # resolved target (subsection (b)).
    assert str(op.target) == "title:11/section:364/subsection:b/paragraph:2"


@pytest.mark.parametrize("surface", ("at the end the period", "the period at the ending"))
def test_end_punct_strike_insert_accepts_source_order_variants(surface: str):
    """PL 117-263-style terminal punctuation order stays one typed patch."""

    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t11/s364">Section 364 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        f"{surface} and "
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>; and</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "strike_insert_end_punct"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence == -1
    assert patch.replacement == "; and"


def test_end_punct_strike_insert_accepts_hyphenated_semicolon_word():
    """The source spelling ``a semi-colon`` maps to the typed ``;`` operand."""

    body = (
        '<section identifier="/us/pl/115/141/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t11/s364">Section 364 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the period and '
        '<amendingAction type="insert">inserting</amendingAction> a semi-colon;'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "strike_insert_end_punct"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.replacement == ";"


@pytest.mark.parametrize(
    ("surface", "expected_old", "expected_new"),
    (
        ("the semicolon at the end of the paragraph", ";", "."),
        ("the period at end", ".", ";"),
    ),
)
def test_end_punct_strike_insert_accepts_bare_unit_end_variants(
    surface: str, expected_old: str, expected_new: str
):
    """Bare ``the paragraph`` and ``at end`` still name a terminal boundary."""

    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t11/s364/b">Section 364(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        f"{surface} and "
        '<amendingAction type="insert">inserting</amendingAction> '
        f"a {'period' if expected_new == '.' else 'semicolon'};"
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "strike_insert_end_punct"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    patch = _patch(instr)
    assert patch.selector.match_text == expected_old
    assert patch.selector.occurrence == -1
    assert patch.replacement == expected_new


@pytest.mark.parametrize(
    ("surface", "expected_target", "expected_new"),
    (
        (
            "the period at the end of item (cc) and inserting a semicolon;",
            "title:11/section:364/subsection:b/item:cc",
            ";",
        ),
        (
            "the period at the end of item (bb), as redesignated by subclause (I), "
            "and inserting “<quotedText>; and</quotedText>”;",
            "title:11/section:364/subsection:b/item:bb",
            "; and",
        ),
    ),
)
def test_end_punct_strike_insert_drills_named_items(
    surface: str, expected_target: str, expected_new: str
):
    """An explicit item endpoint owns the item, including a redesignation note."""

    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t11/s364/b">Section 364(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        f"{surface}"
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11")
    )
    assert instr.action == "strike_insert_end_punct"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    assert instr.operation is not None
    assert str(instr.operation.target) == expected_target
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence == -1
    assert patch.replacement == expected_new


def test_end_punct_strike_insert_accepts_terminal_position_after_quoted_insert():
    """A quoted replacement may state its terminal position after insertion."""

    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t10/s1705/e/3/D">Section 1705(e)(3)(D) of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the period and by '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>; and</quotedText>” at the end of subparagraph (D);'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    )
    assert instr.action == "strike_insert_end_punct"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence == -1
    assert patch.replacement == "; and"
    assert str(instr.operation.target) == (
        "title:10/section:1705/subsection:e/paragraph:3/subparagraph:D"
    )


def test_end_punct_strike_insert_accepts_each_of_named_paragraphs():
    """Explicit sibling lists lower to one terminal patch per paragraph."""

    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t11/s364/b">Section 364(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the comma at the end of '
        'each of paragraphs (1) and (2) and '
        '<amendingAction type="insert">inserting</amendingAction> a semicolon;'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "strike_insert_end_punct"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    operations = (instr.operation, *instr.extra_operations)
    assert [str(operation.target) for operation in operations if operation is not None] == [
        "title:11/section:364/subsection:b/paragraph:1",
        "title:11/section:364/subsection:b/paragraph:2",
    ]
    assert all(
        operation is not None
        and operation.text_patch is not None
        and operation.text_patch.selector.match_text == ","
        for operation in operations
    )
    assert all(
        operation is not None
        and operation.text_patch is not None
        and operation.text_patch.replacement == ";"
        for operation in operations
    )


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_terminal_punctuation_source_order_variants_lower():
    """Archive witnesses for the bounded terminal-punctuation variants."""

    from lawvm.us_federal.sources import read_plaw

    cases = (
        (115, 91, "/s843/a/1/B/ii", "10"),
        (117, 167, "/s10312/f/2/D/ii", "42"),
        (118, 14, "/s3/3/A", "42"),
        (118, 31, "/s3514/k/2/B/iii", "33"),
        (118, 272, "/s2211/a/4/B", "42"),
    )
    archive = open_us_federal_farchive(readonly=True)
    try:
        for congress, number, suffix, proof_title in cases:
            blob = read_plaw(archive, congress, number)
            assert blob is not None
            report = lower_plaw_amendatory(
                blob,
                statute_id=f"PL {congress}-{number}",
                proof_title=proof_title,
            )
            instr = next(
                item
                for item in report.instructions
                if item.instruction_id.endswith(suffix)
            )
            assert instr.instruction_status == "accepted"
            assert instr.finding is None
            assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
            assert instr.operation is not None
            assert instr.operation.text_patch is not None
    finally:
        archive.close()


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_item_terminal_punctuation_variants_lower():
    """Item endpoints remain scoped below a nested clause target."""

    from lawvm.us_federal.sources import read_plaw

    cases = (
        (
            117,
            169,
            "/s11201/a/3/A/i/III",
            "42",
            "bb",
            "; and",
        ),
        (
            117,
            200,
            "/s2/b/2",
            "20",
            "cc",
            "; or",
        ),
    )
    archive = open_us_federal_farchive(readonly=True)
    try:
        for congress, number, suffix, proof_title, item_label, replacement in cases:
            blob = read_plaw(archive, congress, number)
            assert blob is not None
            report = lower_plaw_amendatory(
                blob,
                statute_id=f"PL {congress}-{number}",
                proof_title=proof_title,
            )
            instr = next(
                item
                for item in report.instructions
                if item.instruction_id.endswith(suffix)
            )
            assert instr.instruction_status == "accepted"
            assert instr.finding is None
            assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
            operation = instr.operation
            assert operation is not None
            assert str(operation.target).endswith(f"/item:{item_label}")
            patch = operation.text_patch
            assert patch is not None
            assert patch.selector.match_text == "."
            assert patch.selector.occurrence == -1
            assert patch.replacement == replacement
    finally:
        archive.close()


def test_end_punct_strike_insert_rejects_unmapped_dash_word():
    """An unsupported punctuation word remains the generic typed residual."""

    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t11/s364">Section 364 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the period and '
        '<amendingAction type="insert">inserting</amendingAction> an em dash;'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.action == "strike_insert"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID


def test_strike_insert_quoted_anchor_accepts_em_dash_word():
    """A quoted old literal plus ``an em dash`` is a typed phrase replacement."""

    body = (
        '<section identifier="/us/pl/118/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t11/s364">Section 364 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>not less than 10 percent;</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> an em dash;'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11")
    )
    assert instr.action == "strike_insert_punct_word"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_PUNCT_WORD
    patch = _patch(instr)
    assert patch.selector.match_text == "not less than 10 percent;"
    assert patch.replacement == "—"


def test_strike_insert_em_dash_payload_does_not_hijack_punctuation_lane():
    """A quoted replacement containing the words ``em dash`` stays a phrase swap."""

    body = (
        '<section identifier="/us/pl/118/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t11/s364">Section 364 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old phrase</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>an em dash</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11")
    )
    assert instr.action == "strike_insert"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT
    patch = _patch(instr)
    assert patch.selector.match_text == "old phrase"
    assert patch.replacement == "an em dash"


def test_end_punct_strike_insert_post_position_word_lowers_and_replays():
    # PL 116-283 §347(a)(4)(B): the source puts the positional scope first and
    # describes the quoted terminal conjunction before the insertion clause:
    # ``in paragraph (2), by striking "; and" and inserting a period at the end``.
    # This is distinct from Pattern B's ``striking "; and" at the end ...``;
    # it must still select the LAST terminal anchor and stay scoped to paragraph
    # (2), rather than falling into the generic first-occurrence phrase swap.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<chapeau>"
        '<ref href="/us/usc/t10/s118">Section 118 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction>—'
        "</chapeau>"
        '<subparagraph identifier="/us/pl/116/900/s1/B" role="instruction">'
        '<num value="B">(B) </num><content>in paragraph (2), by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>; and</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        "a period at the end; and</content></subparagraph>"
        "</section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    )
    assert instr.action == "strike_insert_end_punct"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    op = instr.operation
    assert op is not None
    assert op.target == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "118"),
            ("paragraph", "2"),
        )
    )
    patch = _patch(instr)
    assert patch.selector.match_text == "; and"
    assert patch.selector.occurrence == -1
    assert patch.selector.occurrence_mode == "Last"
    assert patch.replacement == "."

    section = UscSection(
        title=10,
        section="118",
        heading="",
        address=usc_section_address(10, "118"),
        statutory_text="(1) Intro. (2) The paragraph ends; and (3) Other.",
        source_credit_raw="",
        repealed=False,
        paragraphs=(
            UscStatutoryParagraph(indent_depth=0, css_class="", text="(1) Intro."),
            UscStatutoryParagraph(
                indent_depth=0,
                css_class="",
                text="(2) The paragraph ends; and",
            ),
            UscStatutoryParagraph(indent_depth=0, css_class="", text="(3) Other."),
        ),
    )
    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == "(1) Intro. (2) The paragraph ends. (3) Other."


def test_end_punct_strike_insert_named_paragraph_list_lowers_atomically():
    # PL 116-283 §1846(f)(3)(G): one instruction names three sibling paragraphs.
    # Lowering to one section-wide patch would authorize the wrong occurrence;
    # emit one last-occurrence patch per named paragraph and keep the members in
    # the shared atomic group.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<chapeau>"
        '<ref href="/us/usc/t10/s4204">Section 4204 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction>—'
        "</chapeau>"
        '<subparagraph identifier="/us/pl/116/900/s1/G" role="instruction">'
        '<num value="G">(G) </num><content>by '
        '<amendingAction type="delete">striking</amendingAction> the semicolon at the end '
        'of paragraphs (1), (2), and (3), as so redesignated, and '
        '<amendingAction type="insert">inserting</amendingAction> a period; and'
        "</content></subparagraph></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    )
    assert instr.action == "strike_insert_end_punct"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 3
    assert [str(op.target) for op in ops] == [
        "title:10/section:4204/paragraph:1",
        "title:10/section:4204/paragraph:2",
        "title:10/section:4204/paragraph:3",
    ]
    assert {op.group_id for op in ops} == {f"us_compound_{instr.instruction_id}"}
    assert all(RULE_COMPOUND_GROUP_ATOMIC in op.provenance_tags for op in ops)
    for op in ops:
        assert op.text_patch is not None
        patch = op.text_patch
        assert patch.selector.match_text == ";"
        assert patch.selector.occurrence == -1
        assert patch.selector.occurrence_mode == "Last"
        assert patch.replacement == "."

    section = UscSection(
        title=10,
        section="4204",
        heading="",
        address=usc_section_address(10, "4204"),
        statutory_text="(1) Alpha; (2) Beta; (3) Gamma; (4) Delta.",
        source_credit_raw="",
        repealed=False,
        paragraphs=tuple(
            UscStatutoryParagraph(indent_depth=0, css_class="", text=text)
            for text in ("(1) Alpha;", "(2) Beta;", "(3) Gamma;", "(4) Delta.")
        ),
    )
    for op, expected in zip(
        ops,
        (
            "(1) Alpha. (2) Beta; (3) Gamma; (4) Delta.",
            "(1) Alpha; (2) Beta. (3) Gamma; (4) Delta.",
            "(1) Alpha; (2) Beta; (3) Gamma. (4) Delta.",
        ),
        strict=True,
    ):
        outcome = _materialize_one(op, section.statutory_text, before_section=section)
        assert not isinstance(outcome, USDryRunRefusal), outcome
        materialized, signal_rule_id, disposition = outcome
        assert signal_rule_id == ""
        assert disposition == ""
        assert materialized == expected


def test_end_punct_post_position_shape_does_not_capture_ordinary_phrase_swap():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101/18">Section 101(18) of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new</quotedText>”.</content></section>'
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "strike_insert"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT
    patch = _patch(instr)
    assert patch.selector.match_text == "old"
    assert patch.replacement == "new"


def test_quoted_strike_at_end_lowers_to_last_occurrence_delete():
    # PL 114-22 §605 witness shape: "by striking 'and' at the end" of a
    # subparagraph. The quoted token is positional; deleting the first "and" in
    # the node can corrupt body text such as "within and outside".
    body = (
        '<section identifier="/us/pl/114/22/s605"><num value="605">SEC. 605. </num>'
        "<chapeau>"
        '<ref href="/us/usc/t28/s566/e/1/B">Section 566(e)(1)(B) of title 28, '
        "United States Code</ref>, "
        '<amendingAction type="amend">is amended</amendingAction>—'
        "</chapeau>"
        "<content>by "
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>and</quotedText>” at the end;</content>"
        "</section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="28")
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_QUOTED_AT_END
    op = instr.operation
    assert op is not None
    assert op.target == LegalAddress(
        path=(
            ("title", "28"),
            ("section", "566"),
            ("subsection", "e"),
            ("paragraph", "1"),
            ("subparagraph", "B"),
        )
    )
    patch = op.text_patch
    assert patch is not None
    assert patch.selector.match_text == "and"
    assert patch.selector.occurrence == -1
    assert patch.selector.occurrence_mode == "Last"


def test_quoted_strike_at_end_of_named_child_scopes_patch_to_that_child():
    """A terminal strike names a child, so the patch target carries that child."""

    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s2576a/b">Section 2576a(b) of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>and</quotedText>” at the end of paragraph (4).</content></section>'
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10"))
    assert instr.witness_rule_id == RULE_STRIKE_QUOTED_AT_END_SUBUNIT
    op = instr.operation
    assert op is not None
    assert op.target == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2576a"),
            ("subsection", "b"),
            ("paragraph", "4"),
        )
    )
    patch = op.text_patch
    assert patch is not None
    assert patch.kind is TextPatchKindEnum.DELETE
    assert patch.selector.match_text == "and"
    assert patch.selector.occurrence == -1
    assert patch.selector.occurrence_mode == "Last"
    assert RULE_STRIKE_QUOTED_AT_END_SUBUNIT in op.provenance_tags


def test_quoted_strike_at_end_of_named_child_operand_mismatch_is_residual():
    """A surface child strike cannot override a mismatched extracted operand."""

    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s2576a/b">Section 2576a(b) of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> '
        '“and” at the end of paragraph (4). <quotedText>other</quotedText>'
        '</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = report.instructions[0]
    assert instr.instruction_status == "unsupported"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_QUOTED_AT_END_SUBUNIT_UNPARSED_FINDING_RULE_ID


def test_strike_punctuation_after_quoted_anchor_preserves_anchor():
    # PL 113-291 §1071(f)(5) / 10 U.S.C. §407(a)(3)(A): the source strikes the
    # comma after ``as applicable``.  The quoted phrase is the anchor, not the
    # deleted operand; a generic quoted strike would erase the phrase itself.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t10/s407/a/3/A">Section 407(a)(3)(A) of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> the comma after '
        '“<quotedText>as applicable</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10"))
    assert instr.action == "strike_punct_after_quoted"
    assert instr.witness_rule_id == RULE_STRIKE_PUNCT_AFTER_QUOTED
    op = instr.operation
    assert op is not None
    patch = op.text_patch
    assert patch is not None
    assert patch.selector.match_text == "as applicable,"
    assert patch.replacement == "as applicable"

    section = synthetic_usc_section(
        title=10,
        section="407",
        text="(a) (3) (A) The phrase as applicable, (unless otherwise provided).",
    )
    outcome = _materialize_one(op, section.statutory_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert "as applicable (unless" in materialized
    assert "as applicable, (unless" not in materialized


def test_strike_punctuation_after_quoted_requires_the_punctuation_relation():
    # Negative: an ordinary quoted phrase strike remains in the existing strike
    # family; the punctuation-after-quoted recognizer must not widen to it.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>as applicable</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.witness_rule_id != RULE_STRIKE_PUNCT_AFTER_QUOTED


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl113_291_section407_punctuation_after_quoted_lowers_precisely():
    # Real-corpus witness: PL 113-291 §1071(f)(5) / 10 U.S.C. §407(a)(3)(A)
    # strikes the comma after ``as applicable``.  The typed patch must preserve
    # the anchor phrase while removing only its following punctuation.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 113, 291)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 113-291",
        enacted="2014-12-19",
        proof_title="10",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s1071/f/5")
    )
    assert instr.witness_rule_id == RULE_STRIKE_PUNCT_AFTER_QUOTED
    assert instr.operation is not None
    patch = instr.operation.text_patch
    assert patch is not None
    assert patch.selector.match_text == "as applicable,"
    assert patch.replacement == "as applicable"


def test_end_punct_strike_insert_with_the_following_connector():
    # "by striking the period at the end and inserting the following: '<...>'" —
    # Pattern A's "the following:" + quote insert form. Previously the regex
    # only accepted the quoted-literal insert directly; the "the following:"
    # connector form fell into STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID.
    # Source witness: PL 108-7 §"(ii) by striking the period at the end and
    # inserting the following: ...".
    body = (
        '<section identifier="/us/pl/108/7/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s364">Section 364 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> the period at '
        'the end and <amendingAction type="insert">inserting</amendingAction> the '
        'following: “and to establish a program.”</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    op = instr.operation
    assert op is not None
    patch = op.text_patch
    assert patch is not None
    assert patch.selector.match_text == "."
    assert patch.replacement == "and to establish a program."


def test_structured_end_punct_payload_stays_a_typed_terminal_patch():
    # Real-corpus witness: PL 114-22 §111(a)(3) carries the insertion in a
    # quotedContent block whose nested paragraph marker repeats the smart quote
    # (``“; or“(3) ...”``). The source replaces only the terminal period; the
    # typed CONTENT payload must not be promoted to a whole-subsection REPLACE.
    body = (
        '<section identifier="/us/pl/114/22/tI/s111/a/3"><num value="3">(3) </num>'
        '<content><ref href="/us/usc/t18/s2423/f">Subsection (f) of section 2423 of '
        'title 18, United States Code</ref> is amended by striking the period at the '
        'end and <amendingAction type="insert">inserting</amendingAction> the following: '
        '<quotedContent>“; or“(3) production of child pornography (as defined in section '
        '2256(8)).”</quotedContent>.</content></section>'
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="18"))
    assert instr.action == "strike_insert_end_punct"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    assert instr.finding is None
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.TEXT_PATCH
    assert str(op.target) == "title:18/section:2423/subsection:f"
    patch = op.text_patch
    assert patch is not None
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence == -1
    assert patch.replacement.startswith("; or")
    assert "(3) production of child pornography" in patch.replacement


def test_structured_end_punct_payload_can_target_the_enclosing_section():
    # A section-level target is still a bounded terminal TEXT_PATCH when the
    # source explicitly says ``Subsection (a) of such section ... striking the
    # period at the end``.  The typed quotedContent owns only the inserted
    # payload; it must not be promoted to a whole-section replacement.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content><ref href=\"/us/usc/t10/s2330a\">Section 2330a of title 10, "
        "United States Code</ref>, <amendingAction type=\"amend\">is amended</amendingAction> "
        "by striking the period at the end and "
        '<amendingAction type="insert">inserting</amendingAction> the following: '
        '<quotedContent>“, for services in the following groups:'
        '<paragraph><num value="1">“(1) </num><content>Logistics management services.</content></paragraph>'
        '<paragraph><num value="2">“(2) </num><content>Equipment related services.”</content></paragraph>'
        '</quotedContent>.</content></section>'
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10"))
    assert instr.action == "strike_insert_end_punct"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    op = instr.operation
    assert op is not None
    assert op.target == LegalAddress(path=(("title", "10"), ("section", "2330a")))
    patch = op.text_patch
    assert patch is not None
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence == -1
    assert patch.replacement.startswith(", for services in the following groups:")
    assert "Logistics management services." in patch.replacement


def test_structured_end_punct_without_typed_payload_is_not_authorized():
    # Negative: the same surface phrase without a source-owned quotedContent
    # payload must remain unsupported; raw quote markers cannot authorize a patch.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t18/s2423/f">Subsection (f) of section 2423 of '
        'title 18, United States Code</ref> is amended by striking the period at the end '
        'and <amendingAction type="insert">inserting</amendingAction> the following: '
        '“; or“(3) production of child pornography (as defined in section 2256(8)).”'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="18").instructions[0]
    assert instr.operation is None
    assert instr.instruction_status == "unsupported"
    assert instr.finding is not None


def test_paired_redesignation_lowers_to_one_renumber_per_pair():
    # Non-contiguous paired relabel: (2)->(4), (4)->(5).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        "paragraphs (2) and (4) as paragraphs (4) and (5), respectively."
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_REDESIGNATE_PAIRS
    ops = report.operations()
    assert len(ops) == 2
    for o in ops:
        assert o.action is StructuralAction.RENUMBER
        assert o.destination is not None
    renumbers = sorted((o.target.leaf_label(), (o.destination.leaf_label() if o.destination else "")) for o in ops)
    assert renumbers == [("2", "4"), ("4", "5")]


def test_paired_redesignation_three_labels():
    # Non-contiguous 3-way relabel with Oxford comma, e.g.
    # "redesignating paragraphs (1), (2), and (3) as subsections (a), (b), and (c)".
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        "paragraphs (1), (2), and (3) as subsections (a), (b), and (c)."
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.witness_rule_id == RULE_REDESIGNATE_PAIRS
    ops = report.operations()
    assert len(ops) == 3
    for o in ops:
        assert o.action is StructuralAction.RENUMBER
        assert o.destination is not None
    renumbers = sorted((o.target.leaf_label(), (o.destination.leaf_label() if o.destination else "")) for o in ops)
    assert renumbers == [("1", "a"), ("2", "b"), ("3", "c")]


def test_paired_redesignation_with_list_conjunction():
    # A nested-list leaf whose raw text ends with "; and".
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<subsection identifier="/us/pl/116/900/s1/a" role="instruction">'
        '<num value="a">(a) </num><content>'
        '<ref href="/us/usc/t11/s101">Section 101 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction>—</content>'
        '<paragraph identifier="/us/pl/116/900/s1/a/1"><num value="1">(1) </num>'
        "<content>in subsection (b), "
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        "paragraphs (1) and (2) as paragraphs (2) and (3), respectively; and</content>"
        "</paragraph>"
        '<paragraph identifier="/us/pl/116/900/s1/a/2"><num value="2">(2) </num>'
        "<content>in subsection (c), by striking paragraph (1).</content>"
        "</paragraph></subsection></content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    renumbers = [o for o in report.operations() if o.action is StructuralAction.RENUMBER]
    assert len(renumbers) == 2
    labels = sorted((o.target.leaf_label(), (o.destination.leaf_label() if o.destination else "")) for o in renumbers)
    assert labels == [("1", "2"), ("2", "3")]


def test_strike_and_substitute_lowers_as_strike_insert():
    # 'strike X and substitute Y' is the older-drafting imperative form of
    # 'striking X and inserting Y' — semantically identical text replacement.
    # The USLM marks these with <amendingAction type="substitute">. Without the
    # classifier extension, these fell to us_amendatory_unrecognized_form;
    # with it, the word-boundary \bstrike\b match + substitute in actions routes
    # to the strike_insert family.
    # Source witness: PL 108-136 §7 "strike (40 U.S.C. 1003 note) and substitute
    # (40 U.S.C. 8903 note)".
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        '<content>'
        '<ref href="/us/usc/t11/s101">Section 101 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction>—'
        '(1) In subsection (a)(2), '
        'strike \u201c<quotedText>old section</quotedText>\u201d and '
        '<amendingAction type="substitute">substitute</amendingAction> '
        '\u201c<quotedText>new section</quotedText>\u201d.'
        '</content></section>'
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "strike_insert"
    patch = _patch(instr)
    assert patch.selector.match_text == "old section"
    assert patch.replacement == "new section"


def test_redesignate_table_form_lowers_one_renumber_per_row():
    # 'redesignating the sections as described in the table' — the section-number
    # pairs live in a sibling <xhtml:table> in the parent subsection. The lowerer
    # walks the table's <tr> rows, extracting (before, after) from the first and
    # third <td> columns, and emits one RENUMBER per row. Source witness: PL
    # 115-282 §103(b) — title-14 sections 1-5 (and 652) → 101-106.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t11/s101">Title 11, United States Code</ref> is amended—'
        '<subsection identifier="/us/pl/116/900/s1/a"><num value="a">(a) </num><content>'
        '<paragraph identifier="/us/pl/116/900/s1/a/1"><num value="1">(1) </num>'
        "<content>The sections identified in the table in paragraph (2) are amended—</content>"
        '<subparagraph identifier="/us/pl/116/900/s1/a/1/A" role="instruction"><num value="A">(A) </num>'
        '<content>by <amendingAction type="redesignate">redesignating</amendingAction> the sections as described in the table; and</content>'
        "</subparagraph>"
        '<subparagraph identifier="/us/pl/116/900/s1/a/1/B"><num value="B">(B) </num>'
        '<content>by transferring the sections, as necessary.</content>'
        "</subparagraph></paragraph>"
        '<paragraph identifier="/us/pl/116/900/s1/a/2"><num value="2">(2) </num>'
        '<content>The table referred to in paragraph (1) is the following:'
        '<xhtml:table xmlns:xhtml="http://www.w3.org/1999/xhtml">'
        '<xhtml:thead><xhtml:tr><xhtml:th>Before</xhtml:th><xhtml:th>Heading</xhtml:th><xhtml:th>After</xhtml:th></xhtml:tr></xhtml:thead>'
        '<xhtml:tbody>'
        '<xhtml:tr><xhtml:td>1</xhtml:td><xhtml:td>First</xhtml:td><xhtml:td>101</xhtml:td></xhtml:tr>'
        '<xhtml:tr><xhtml:td>2</xhtml:td><xhtml:td>Second</xhtml:td><xhtml:td>102</xhtml:td></xhtml:tr>'
        '<xhtml:tr><xhtml:td>3</xhtml:td><xhtml:td>Third</xhtml:td><xhtml:td>103</xhtml:td></xhtml:tr>'
        "</xhtml:tbody></xhtml:table></content></paragraph>"
        "</content></subsection></content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    table_instrs = [i for i in report.instructions if i.witness_rule_id == RULE_REDESIGNATE_TABLE]
    assert len(table_instrs) == 1
    instr = table_instrs[0]
    assert instr.operation is not None
    ops = [instr.operation, *instr.extra_operations]
    assert len(ops) == 3
    for o in ops:
        assert o.action is StructuralAction.RENUMBER
        assert o.destination is not None
    renumbers = sorted(
        (o.target.leaf_label(), o.destination.leaf_label() if o.destination else "") for o in ops
    )
    assert renumbers == [("1", "101"), ("2", "102"), ("3", "103")]


def test_flat_relative_head_inherits_title_from_section_classification():
    # "Section 4980I(f) ... is amended by striking ..." with NO "of title 26": the
    # title is threaded from the section's OWN govinfo classification <ref>
    # (/us/usc/t26/s4980I, even as a note sidenote) — the OLRC's authoritative
    # classification of the very section named. Only fires because the head's
    # section (4980I) is the one the classification ref pins, to exactly one title.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<sidenote><p><ref href="/us/usc/t26/s4980I">26 USC 4980I note</ref></p>'
        "</sidenote>"
        "<content>Paragraph (10) of section 4980I(f) "
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '"<quotedText>2018</quotedText>".</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.target_address is not None
    # Title 26 threaded from the classification ref; section + segments from the head.
    assert instr.target_address.path[0] == ("title", "26")
    assert instr.target_address.path[1] == ("section", "4980I")
    assert instr.finding is None or instr.finding.rule_id != TARGET_UNRESOLVED_FINDING_RULE_ID


def test_relative_of_such_title_head_inherits_classified_title_without_sibling_hijack():
    # PL 116-283 §501(c)(2) uses the nested-list head
    # ``Section 526(b)(3)(A) of such title is amended``.  A relative head must
    # inherit only its title; the section/ladder comes from the head itself.  Keep
    # the only classification ref in a non-amendatory sibling's quoted operand so
    # the ordinary target-ref scan cannot use it as a section fallback.  The
    # classification lane may still use that ref as evidence, proving this path is
    # reachable through the production lowerer rather than only through the regex.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/a"><num value="a">(a) </num><content>'
        '<quotedText><ref href="/us/usc/t26/s100">26 USC 100 classification witness</ref>'
        '</quotedText></content></subsection>'
        '<subsection identifier="/us/pl/116/900/s1/b"><num value="b">(b) </num><content>'
        'Section 100(b) of such title '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new</quotedText>”.'
        '</content></subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="26")
    instr = report.instructions[0]
    assert instr.instruction_status.value == "accepted"
    assert instr.target_address is not None
    assert instr.target_address.path == (
        ("title", "26"),
        ("section", "100"),
        ("subsection", "b"),
    )
    assert instr.operation is not None
    assert TARGET_TITLE_FROM_SECTION_CLASSIFICATION in instr.operation.provenance_tags
    assert instr.operation.text_patch is not None
    assert instr.operation.text_patch.selector.match_text == "old"
    assert instr.operation.text_patch.replacement == "new"


def test_relative_of_such_title_head_inherits_unique_sibling_title_scope():
    # PL 116-283 §501(c)(1)/(2) establishes title 10 on one amendatory sibling
    # and then uses ``of such title`` for a different section on the next.  The
    # sibling scope is a title-only witness: the relative head still supplies its
    # own section and sub-unit ladder.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/c"><num value="c">(c) </num>'
        '<paragraph identifier="/us/pl/116/900/s1/c/1"><num value="1">(1) </num>'
        '<content><ref href="/us/usc/t10/s525/a/1/A">Section 525(a)(1)(A) of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>7</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>8</quotedText>”.</content></paragraph>'
        '<paragraph identifier="/us/pl/116/900/s1/c/2"><num value="2">(2) </num>'
        '<content>Section 526(b)(3)(A) of such title '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>20</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>19</quotedText>”.</content></paragraph>'
        '<paragraph identifier="/us/pl/116/900/s1/c/3"><num value="3">(3) </num>'
        '<content><sidenote><p><ref href="/us/usc/t11/s700">11 USC 700 note</ref>'
        '</p></sidenote>Construction text for the decrease.</content></paragraph>'
        '</subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = next(i for i in report.instructions if i.instruction_id.endswith("/s1/c/2"))
    assert instr.instruction_status.value == "accepted"
    assert instr.target_address is not None
    assert instr.target_address.path == (
        ("title", "10"),
        ("section", "526"),
        ("subsection", "b"),
        ("paragraph", "3"),
        ("subparagraph", "A"),
    )
    assert instr.operation is not None
    assert RULE_RELATIVE_SIBLING_TITLE_SCOPE in instr.operation.provenance_tags
    assert instr.operation.text_patch is not None
    assert instr.operation.text_patch.selector.match_text == "20"
    assert instr.operation.text_patch.replacement == "19"


def test_relative_such_title_scope_reads_explicit_target_from_prior_branch_child():
    # A prior branch can establish the title on a nested amendatory child while
    # later top-level siblings say ``Section X of such title``. The title-only
    # carrier may inspect those typed descendant targets, but must not infer a
    # section from the prior branch itself.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/a"><num value="a">(a) </num>'
        '<paragraph identifier="/us/pl/116/900/s1/a/1"><num value="1">(1) </num>'
        '<content><ref href="/us/usc/t10/s1481/a">Section 1481(a) of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new text</quotedText>”.</content></paragraph></subsection>'
        '<subsection identifier="/us/pl/116/900/s1/b"><num value="b">(b) </num>'
        '<content>Section 1482(a)(9) of such title '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>or inurnment</quotedText>”.</content></subsection>'
        '<subsection identifier="/us/pl/116/900/s1/c"><num value="c">(c) </num>'
        '<content>Section 1482(f) of such title '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old sentence</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new sentence</quotedText>”.</content></subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    b = next(item for item in report.instructions if item.instruction_id.endswith("/s1/b"))
    c = next(item for item in report.instructions if item.instruction_id.endswith("/s1/c"))
    assert b.target_address == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "1482"),
            ("subsection", "a"),
            ("paragraph", "9"),
        )
    )
    assert c.target_address == LegalAddress(
        path=(("title", "10"), ("section", "1482"), ("subsection", "f"))
    )
    assert b.operation is not None and c.operation is not None
    assert RULE_RELATIVE_SIBLING_TITLE_SCOPE in b.operation.provenance_tags
    assert RULE_RELATIVE_SIBLING_TITLE_SCOPE in c.operation.provenance_tags


def test_relative_container_such_title_scope_authorizes_bare_section_strike():
    # A container chapeau can prove only a title: the descendant's bare section
    # number still has to supply its own exact section identity. The title comes
    # from the unique prior sibling target, never from a live-tree search.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/a"><num value="a">(a) </num>'
        '<content><ref href="/us/usc/t10/s2334">Section 2334 of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>”.</content></subsection>'
        '<subsection identifier="/us/pl/116/900/s1/b"><num value="b">(b) </num>'
        '<chapeau>Chapter 144 of such title '
        '<amendingAction type="amend">is amended</amendingAction>—</chapeau>'
        '<paragraph identifier="/us/pl/116/900/s1/b/1"><num value="1">(1) </num>'
        '<content>by <amendingAction type="delete">striking</amendingAction> '
        'section 2434; and</content></paragraph></subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s1/b/1")
    )
    assert instr.target_address == LegalAddress(
        path=(("title", "10"), ("section", "2434"))
    )
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.REPEAL
    assert instr.witness_rule_id == RULE_REPEAL_SECTION_NUMBER
    assert RULE_RELATIVE_SIBLING_TITLE_SCOPE in instr.operation.provenance_tags


def test_relative_of_such_title_head_rejects_conflicting_sibling_titles():
    # Two explicit sibling titles are evidence of ambiguity, not an XML-order
    # choice.  The relative middle sibling remains a typed target residual.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/c"><num value="c">(c) </num>'
        '<paragraph identifier="/us/pl/116/900/s1/c/1"><num value="1">(1) </num>'
        '<content><ref href="/us/usc/t10/s525">Section 525 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>”.</content></paragraph>'
        '<paragraph identifier="/us/pl/116/900/s1/c/2"><num value="2">(2) </num>'
        '<content>Section 526(b)(3)(A) of such title '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>20</quotedText>”.</content></paragraph>'
        '<paragraph identifier="/us/pl/116/900/s1/c/3"><num value="3">(3) </num>'
        '<content><ref href="/us/usc/t11/s525">Section 525 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>other</quotedText>”.</content></paragraph>'
        '</subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = next(i for i in report.instructions if i.instruction_id.endswith("/s1/c/2"))
    assert instr.operation is None
    assert instr.target_address is None
    assert instr.finding is not None
    assert instr.finding.rule_id == TARGET_UNRESOLVED_FINDING_RULE_ID


def test_explicit_subunit_target_list_fans_phrase_patch_to_each_member():
    # PL 113-66 §502(1) says "in subsections (a)(2) and (c), by inserting ...
    # after ...".  A section-wide first-occurrence patch reaches only (a)(2)
    # and silently misses (c); the typed list parser emits one node-scoped op
    # per source-named member.
    body = (
        '<section identifier="/us/pl/113/66/dA/tV/stA/s502">'
        '<num value="502">SEC. 502. </num><content>'
        '<ref href="/us/usc/t10/s533">Section 533 of title 10, United States Code</ref> '
        '<amendingAction type="amend">is amended</amendingAction>—'
        '<subsection identifier="/us/pl/113/66/dA/tV/stA/s502/1">'
        '<num value="1">(1) </num><content>in subsections (a)(2) and (c), by '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>or (g)</quotedText>” after '
        '“<quotedText>subsection (b)</quotedText>”.</content>'
        '</subsection></content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = report.instructions[0]
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert [op.target for op in ops] == [
        LegalAddress(
            path=(
                ("title", "10"),
                ("section", "533"),
                ("subsection", "a"),
                ("paragraph", "2"),
            )
        ),
        LegalAddress(
            path=(("title", "10"), ("section", "533"), ("subsection", "c"))
        ),
    ]
    for op in ops:
        assert op.text_patch is not None
        assert op.text_patch.selector.match_text == "subsection (b)"
        assert op.text_patch.replacement == "subsection (b) or (g)"
        assert RULE_EXPLICIT_SUBUNIT_TARGET_LIST in op.provenance_tags


def test_nested_relative_sibling_title_scope_threads_section_to_leaves():
    # PL 113-66 §562(b) gives the Air Force branch only the relative head
    # ``Section 8744 of such title is amended—``.  The preceding Army sibling
    # proves title 10; nested leaves then name paragraph/subsection operands but
    # do not repeat the section.  The section-bearing sibling scope must thread
    # through the parent before the leaf anchor refines it.
    body = (
        '<section identifier="/us/pl/113/66/dA/tV/stG/s562">'
        '<num value="562">SEC. 562. </num>'
        '<subsection identifier="/us/pl/113/66/dA/tV/stG/s562/a">'
        '<num value="a">(a) </num><content>'
        '<ref href="/us/usc/t10/s3744">Section 3744 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>three years</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>five years</quotedText>”.'
        '</content></subsection>'
        '<subsection identifier="/us/pl/113/66/dA/tV/stG/s562/b">'
        '<num value="b">(b) </num><chapeau>Section 8744 of such title '
        '<amendingAction type="amend">is amended</amendingAction>—</chapeau>'
        '<paragraph identifier="/us/pl/113/66/dA/tV/stG/s562/b/1">'
        '<num value="1">(1) </num><chapeau>in subsection (b)—</chapeau>'
        '<subparagraph identifier="/us/pl/113/66/dA/tV/stG/s562/b/1/A">'
        '<num value="A">(A) </num><content>in paragraph (1), by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>three years</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>five years</quotedText>”.</content></subparagraph>'
        '<subparagraph identifier="/us/pl/113/66/dA/tV/stG/s562/b/1/B">'
        '<num value="B">(B) </num><content>in paragraph (2), by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>two years</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>three years</quotedText>”.</content></subparagraph>'
        '</paragraph>'
        '<paragraph identifier="/us/pl/113/66/dA/tV/stG/s562/b/2">'
        '<num value="2">(2) </num><content>in subsection (d)(1), by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>two years</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>three years</quotedText>”.</content></paragraph>'
        '</subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    targets = {
        instruction.instruction_id: instruction.target_address
        for instruction in report.instructions
        if "/s562/b/" in instruction.instruction_id
    }
    assert set(targets) == {
        "/us/pl/113/66/dA/tV/stG/s562/b/1/A",
        "/us/pl/113/66/dA/tV/stG/s562/b/1/B",
        "/us/pl/113/66/dA/tV/stG/s562/b/2",
    }
    assert targets["/us/pl/113/66/dA/tV/stG/s562/b/1/A"] == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "8744"),
            ("subsection", "b"),
            ("paragraph", "1"),
        )
    )
    assert targets["/us/pl/113/66/dA/tV/stG/s562/b/1/B"] == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "8744"),
            ("subsection", "b"),
            ("paragraph", "2"),
        )
    )
    assert targets["/us/pl/113/66/dA/tV/stG/s562/b/2"] == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "8744"),
            ("subsection", "d"),
            ("paragraph", "1"),
        )
    )
    for instruction in report.instructions:
        if "/s562/b/" not in instruction.instruction_id:
            continue
        assert instruction.operation is not None
        assert instruction.instruction_status.value == "accepted"
        assert RULE_RELATIVE_SIBLING_TITLE_SCOPE in instruction.operation.provenance_tags


def test_relative_head_is_not_threaded_when_section_multi_classified():
    # The head names "section 100", but the section's classification refs pin
    # section 100 under TWO different titles (26 and 42). The title is ambiguous, so
    # NOTHING is threaded — the target stays unresolved (no silent wrong-title guess).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<sidenote><p>"
        '<ref href="/us/usc/t26/s100">26 USC 100 note</ref>'
        '<ref href="/us/usc/t42/s100">42 USC 100 note</ref>'
        "</p></sidenote>"
        "<content>Section 100 "
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '"<quotedText>old</quotedText>".</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.target_address is None
    assert instr.finding is not None
    assert instr.finding.rule_id == TARGET_UNRESOLVED_FINDING_RULE_ID


def test_strike_insert_explicit_paragraph_list_fans_typed_targets():
    # ``in paragraphs (1) and (4), by striking OLD and inserting NEW`` names
    # two distinct child scopes.  A subsection-wide first-occurrence patch would
    # silently update only paragraph (1); lowering must emit one typed operation
    # per source-enumerated paragraph.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/a"><num value="a">(a) </num>'
        '<chapeau><ref href="/us/usc/t10/s2414">Section 2414 of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>—'
        '</chapeau>'
        '<paragraph identifier="/us/pl/116/900/s1/a/1"><num value="1">(1) </num>'
        '<content>in paragraphs (1) and (4), by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old amount</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new amount</quotedText>”.</content></paragraph>'
        '</subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s1/a/1")
    )
    ops = (instr.operation, *instr.extra_operations)
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert [op.target for op in ops if op is not None] == [
        LegalAddress(
            path=(
                ("title", "10"),
                ("section", "2414"),
                ("paragraph", "1"),
            )
        ),
        LegalAddress(
            path=(
                ("title", "10"),
                ("section", "2414"),
                ("paragraph", "4"),
            )
        ),
    ]
    assert all(
        op is not None
        and RULE_EXPLICIT_SUBUNIT_TARGET_LIST in op.provenance_tags
        and op.text_patch is not None
        and op.text_patch.selector.match_text == "old amount"
        for op in ops
    )


def test_embedded_strike_paragraph_list_fans_only_named_children():
    # PL 114-328 §953(b) places the paragraph list after the quoted OLD operand:
    # ``striking OLD in paragraphs (1), (2), and (3) and inserting NEW``.  The
    # list is still source-owned scope; a subsection-wide occurrence patch would
    # update only paragraph (1) and leave the other two named paragraphs stale.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s1505/c">Section 1505(c) of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended'
        '</amendingAction> by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>designated Agency Director</quotedText>” in paragraphs '
        '(1), (2), and (3) and <amendingAction type="insert">inserting'
        '</amendingAction> “<quotedText>Secretary of Defense</quotedText>”.'
        '</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instruction = report.instructions[0]
    operations = tuple(
        operation
        for operation in (instruction.operation, *instruction.extra_operations)
        if operation is not None
    )
    assert [operation.target for operation in operations] == [
        LegalAddress(
            path=(
                ("title", "10"),
                ("section", "1505"),
                ("subsection", "c"),
                ("paragraph", label),
            )
        )
        for label in ("1", "2", "3")
    ]
    assert all(
        RULE_EXPLICIT_SUBUNIT_TARGET_LIST in operation.provenance_tags
        and operation.text_patch is not None
        and operation.text_patch.selector.match_text == "designated Agency Director"
        and operation.text_patch.selector.occurrence == 0
        for operation in operations
    )


def test_embedded_strike_paragraph_list_rejects_non_action_suffix():
    # Nearby prose that mentions a paragraph list but does not prove the
    # strike/insert action must remain a residual rather than acquire scope.
    assert (
        _parse_embedded_strike_target_list(
            'Section 1505(c) is amended by striking “OLD” in paragraphs '
            '(1), (2), and (3) and retaining “NEW”'
        )
        is None
    )


def test_strike_unit_insert_new_units_lowers_to_atomic_group_replace():
    # "striking subparagraph (I) and inserting the following new subparagraphs (I)
    # and (J): <block>" is a NODE-LEVEL RESTRUCTURE (#186 follow-up). It was
    # previously held out as the compound residual; it now lowers to a whole-node
    # REPLACE of the STRUCK sub-unit's OWN address (subparagraph (I)) — not the
    # enclosing node — so the new block takes the struck unit's place without
    # dropping its siblings. The member carries a purpose-built atomic ``group_id``
    # (``us_compound_<instruction_id>``) stamped by the shared
    # ``enforce_group_atomicity`` kernel transform, so it is an atomic legal act.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101/10A">Section 101(10A) of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> subparagraph (I) '
        'and <amendingAction type="insert">inserting</amendingAction> the following '
        "new subparagraphs (I) and (J):<quotedContent><subparagraph>"
        '<num value="I">“(I) </num><content>first.</content></subparagraph>'
        '<subparagraph><num value="J">“(J) </num><content>second.”</content>'
        "</subparagraph></quotedContent>.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    # Previously held out (finding + no op); now an accepted group-atomic REPLACE.
    assert instr.finding is None
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.REPLACE
    # The REPLACE targets the STRUCK sub-unit's own address, one level below the
    # resolved node (subparagraph (I) under 11:101(10A)).
    assert op.target.path[-1] == ("subparagraph", "I")
    # The member carries the purpose-built atomic group id and the atomic-group tag.
    assert op.group_id == f"us_compound_{op.op_id}"
    assert RULE_COMPOUND_GROUP_ATOMIC in op.provenance_tags
    # The new block (both (I) and (J)) becomes the replacement payload.
    assert op.payload is not None and "(I)" in op.payload.text and "(J)" in op.payload.text


def test_compound_group_collapses_atomically_when_a_member_cannot_lower():
    # Group-atomicity kernel wiring (#186): a compound instruction is one atomic
    # legal act — if ANY member op cannot be built the WHOLE group is held, with no
    # half-applied compound. Directly exercise the parse-time adjudicator with a
    # two-member group whose second member is a rejected (could-not-build) member:
    # the kernel flips the accepted member to rejected, so ``_lower_atomic_group``
    # returns ``None`` and the caller keeps the typed hold finding.
    from lawvm.core.ir import LegalAddress, LegalOperation
    from lawvm.core.semantic_types import StructuralAction as SA
    from lawvm.us_federal.amendatory import _lower_atomic_group

    good = LegalOperation(
        op_id="i1",
        sequence=1,
        action=SA.REPEAL,
        target=LegalAddress(path=(("title", "11"), ("section", "1"), ("paragraph", "a"))),
    )
    bad = LegalOperation(
        op_id="i1#s1",
        sequence=1,
        action=SA.REPEAL,
        target=LegalAddress(path=(("title", "11"), ("section", "1"), ("paragraph", "b"))),
    )
    # All-accepted ⇒ the group survives, every member carries the shared group id.
    survived = _lower_atomic_group("i1", accepted_members=(good, bad))
    assert survived is not None
    assert {m.group_id for m in survived} == {"us_compound_i1"}
    # One member rejected ⇒ the whole group collapses (atomic hold).
    collapsed = _lower_atomic_group(
        "i1",
        accepted_members=(good,),
        rejected_members=((bad, "member could not be lowered"),),
    )
    assert collapsed is None


def test_title_only_chapeau_threads_title_to_relative_prose_leaf():
    # Real PL 115-392 §11 shape (recovers 18:1583): the section CHAPEAU amends a
    # whole title ("Part I of title 18, United States Code, is amended—") with NO
    # section of its own, and a leaf names its own section in RELATIVE prose ("(A) in
    # section 1583(a), … by striking 'X' and inserting 'Y'"). The bare title from the
    # chapeau is threaded down so the leaf resolves to 18:1583(a) — the enacted scope,
    # never invented. Before this threading the leaf stayed target_unresolved.
    body = (
        '<section identifier="/us/pl/115/392/s11"><num value="11">SEC. 11. </num>'
        '<chapeau>Part I of <ref href="/us/usc/t18">title 18, United States Code'
        '</ref>, <amendingAction type="amend">is amended</amendingAction>—</chapeau>'
        '<paragraph identifier="/us/pl/115/392/s11/1"><num value="1">(1) </num>'
        "<chapeau>in chapter 77—</chapeau>"
        '<subparagraph identifier="/us/pl/115/392/s11/1/A"><num value="A">(A) </num>'
        "<content>in section 1583(a), in the flush text following paragraph (3), by "
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>not more than 20 years</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>not more than 30 years</quotedText>”."
        "</content></subparagraph></paragraph></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    leaf = next(i for i in report.instructions if i.target_address is not None)
    assert str(leaf.target_address) == "title:18/section:1583/subsection:a"
    assert leaf.action == "strike_insert"
    op = leaf.operation
    assert op is not None and op.text_patch is not None
    assert op.text_patch.selector.match_text == "not more than 20 years"
    assert op.text_patch.replacement == "not more than 30 years"
    # The title is threaded, never invented: a chapeau naming no USC title leaves the
    # relative-prose leaf unresolved.
    no_title_body = body.replace(
        '<ref href="/us/usc/t18">title 18, United States Code</ref>',
        "Part I",
    )
    no_title_report = lower_plaw_amendatory(_synthetic_plaw(no_title_body))
    assert all(i.target_address is None for i in no_title_report.instructions)


def test_add_at_end_new_section_block_lowers_to_insert_not_appended_to_sibling():
    # Real PL 115-70 §402 shape (protects 18:2326): "(4) by adding at the end the
    # following: '§ 2328. Mandatory forfeiture …'" CREATES a new section §2328. It must
    # NOT be appended to the inherited section's body (which would corrupt the sibling
    # section's text). It now lowers to a whole-new-section INSERT targeted at §2328.
    body = (
        '<section identifier="/us/pl/115/70/s402"><num value="402">SEC. 402. </num>'
        '<content><ref href="/us/usc/t18/s2326">Section 2326 of title 18, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">adding</amendingAction> at the end the '
        "following:<quotedContent>“§ 2328. Mandatory forfeiture “(a) In General.—The "
        "court shall order forfeiture.”</quotedContent>.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "add_at_end"
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.INSERT
    assert str(instr.operation.target) == "title:18/section:2328"
    assert instr.operation.witness_rule_id == RULE_ADD_AT_END_NEW_SECTIONS
    assert instr.finding is not None
    assert instr.finding.rule_id == NON_TITLE_TARGET_RULE_ID


def test_add_at_end_structured_section_without_period_uses_typed_catchline():
    # USLM witness shape: the quoted <section><num value="2350n"> child owns
    # the created section even though its flattened ``§ 2350n`` catchline has no
    # terminal period.  The lowerer must consume that typed identity and retain
    # the structural body carrier rather than guessing a prose split.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/ch138/schII">Subchapter II of chapter '
        '138 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="add">adding</amendingAction> at the end the '
        'following new section:<quotedContent><section>'
        '<num value="2350n">“§ 2350n</num><heading>North Atlantic Treaty '
        'Organization Joint Force Command</heading><subsection>'
        '<num value="a">“(a) </num><content>Authorization.</content>'
        '</subsection></section></quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(
        _synthetic_plaw(body), proof_title="10"
    ).instructions[0]
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is not None
    assert (
        instr.finding.rule_id
        == us_amendatory.STRUCTURAL_QUOTE_MARKER_NORMALIZATION_FINDING_RULE_ID
    )
    assert instr.witness_rule_id == RULE_ADD_AT_END_NEW_SECTIONS
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.INSERT
    assert op.target == LegalAddress(
        path=(("title", "10"), ("section", "2350n"))
    )
    assert op.payload is not None
    assert len(op.payload.children) == 1
    child = op.payload.children[0]
    assert child.kind is IRNodeKind.SECTION
    assert child.label == "2350n"
    assert child.text.lstrip("“").startswith("(a) Authorization.")


def test_add_at_end_untyped_section_without_period_stays_new_section_residual():
    # NEGATIVE: without a typed section child, the punctuation-incomplete
    # catchline cannot authorize a destination or body boundary.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/ch138/schII">Subchapter II of chapter '
        '138 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="add">adding</amendingAction> at the end the '
        'following new section:<quotedContent>“§ 2350n North Atlantic Treaty '
        'Organization Joint Force Command “(a) Authorization.”</quotedContent>.'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(
        _synthetic_plaw(body), proof_title="10"
    ).instructions[0]
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == NEW_SECTION_INSERT_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_92_s1249_structured_new_section_uses_typed_catchline():
    # Canonical witness: PL 116-92 §1249(a) / 10 U.S.C. §2350n.  Govinfo's
    # quoted section has ``<num value="2350n">“§ 2350n</num>`` (no period),
    # while the source tree still exposes the exact section/body structure.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 92)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-92",
        enacted="2019-12-20",
        proof_title="10",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s1249/a")
    )
    assert instr.action == "add_at_end"
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    # The typed payload normalizer records its transport-wrapper cleanup as an
    # owned finding; absence of a finding is no longer the contract.
    assert instr.finding is not None
    assert (
        instr.finding.rule_id
        == us_amendatory.STRUCTURAL_QUOTE_MARKER_NORMALIZATION_FINDING_RULE_ID
    )
    assert instr.witness_rule_id == RULE_ADD_AT_END_NEW_SECTIONS
    op = instr.operation
    assert op is not None
    assert op.target == LegalAddress(
        path=(("title", "10"), ("section", "2350n"))
    )
    assert op.payload is not None
    assert len(op.payload.children) == 1
    child = op.payload.children[0]
    assert child.kind is IRNodeKind.SECTION
    assert child.label == "2350n"
    assert child.text.lstrip("“").startswith("(a) Authorization.")


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_22_nested_sec_catchline_stays_new_section_residual():
    # NEGATIVE canonical witness: PL 116-22 §204 adds a new PART whose nested
    # payload section is still numbered ``SEC. 1291`` in the Public Law.  That
    # Statutes-at-Large number is not the codified USC section (the source
    # sidenote maps it to 42 U.S.C. §300d–91), so the §-only fallback must not
    # mint title:42/section:1291.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 22)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-22",
        enacted="2019-06-24",
        proof_title="42",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s204")
    )
    assert instr.action == "add_at_end"
    assert instr.operation is None
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.finding is not None
    assert instr.finding.rule_id == NEW_SECTION_INSERT_FINDING_RULE_ID


def test_add_at_end_subsection_content_still_lowers_guard_is_precise():
    # The new-section guard must NOT reject a legitimate add-at-end of subsection
    # content: a payload that opens with a bare "(d)" enumerator is a body append, not
    # a new-section create, and still lowers to an INSERT anchored at the section.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s523">Section 523 of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">adding</amendingAction> at the end the '
        "following:<quotedContent>“(d) The court may award costs.”</quotedContent>."
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "add_at_end"
    assert instr.operation is not None
    assert instr.witness_rule_id == RULE_ADD_AT_END
    # And the head detector itself: section/chapter heads are new units; bare
    # subsection/paragraph enumerators are body content.
    assert _payload_opens_new_section("§ 2328. Mandatory forfeiture")
    assert _payload_opens_new_section("“§ 171. Wildlife crossings")
    assert _payload_opens_new_section("CHAPTER 37—NONPOSTAL SERVICES")
    assert not _payload_opens_new_section("(d) The court may award costs.")
    assert not _payload_opens_new_section("“(2) If a disclosure is made")
    assert instr.operation.payload is not None
    assert instr.operation.payload.text.startswith("(d) The court")
    assert us_amendatory.RULE_NORMALIZE_STRUCTURAL_QUOTE_MARKERS not in (
        instr.operation.provenance_tags
    )


def test_add_at_end_normalizes_typed_structural_marker_wrappers():
    # Positive/source-owned witness: the append payload exposes typed subsection
    # and paragraph children, so repeated USLM wrapper quotes before their
    # markers can be normalized without scanning an untyped body.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t50/s98e">Section 98e of title 50, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="add">adding</amendingAction> at the end the '
        'following:<quotedContent><subsection><num value="g">“(g) </num>'
        '<content>The Manager shall establish a program—<paragraph>'
        '<num value="1">“(1) </num><content>The program must report results.'
        '</content></paragraph></content></subsection></quotedContent>.</content>'
        '</section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="50")
    instr = report.instructions[0]
    assert instr.operation is not None
    payload = instr.operation.payload
    assert payload is not None
    assert payload.text.startswith("(g) The Manager")
    assert "“(g)" not in payload.text
    assert "“(1)" not in payload.text
    assert us_amendatory.RULE_NORMALIZE_STRUCTURAL_QUOTE_MARKERS in (
        instr.operation.provenance_tags
    )
    assert instr.finding is not None
    assert (
        instr.finding.rule_id
        == us_amendatory.STRUCTURAL_QUOTE_MARKER_NORMALIZATION_FINDING_RULE_ID
    )


def test_add_at_end_explicit_subunit_scope_refines_inherited_section():
    # ``adding at the end of subsection (b)`` owns a child placement even when
    # the citation/ref lane resolves only the enclosing section.  The typed
    # target must keep the append inside (b), never at the section tail.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s949f">Section 949f of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="add">adding</amendingAction> at the end of '
        'subsection (b) the following new sentence: '
        '<quotedContent>Nothing in this subsection limits the court.</quotedContent>.'
        '</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = report.instructions[0]
    assert instr.action == "add_at_end"
    assert instr.operation is not None
    assert instr.operation.target == LegalAddress(
        path=(("title", "10"), ("section", "949f"), ("subsection", "b"))
    )
    assert RULE_EXPLICIT_SUBUNIT_SCOPE in instr.operation.provenance_tags

    # A section-level add-at-end remains section-scoped when no child placement
    # phrase is present; the new recognizer must not fire on this nearby shape.
    section_body = body.replace(
        "at the end of subsection (b) the following new sentence",
        "at the end the following new sentence",
    )
    section_instr = lower_plaw_amendatory(
        _synthetic_plaw(section_body), proof_title="10"
    ).instructions[0]
    assert section_instr.operation is not None
    assert section_instr.operation.target == LegalAddress(
        path=(("title", "10"), ("section", "949f"))
    )
    assert RULE_EXPLICIT_SUBUNIT_SCOPE not in section_instr.operation.provenance_tags


def test_add_at_end_punctuation_lowers_to_typed_text_end_append():
    # PL 116-260 §107(d)(3)(D): ``in subsection (c)(2) by adding a period at the
    # end``.  The punctuation word is a legal text operand, not a missing quoted
    # payload; the operation carries an explicit TEXT_END selector and remains
    # scoped to paragraph (2).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t49/s44740">Section 44740 of title 49, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        '—<paragraph><num>(D) </num>in subsection (c)(2) by '
        '<amendingAction type="add">adding</amendingAction> a period at the end.'
        '</paragraph></content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="49").instructions[0]
    assert instr.action == "add_at_end"
    assert instr.witness_rule_id == RULE_ADD_AT_END_PUNCT
    assert instr.finding is None
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(
        path=(
            ("title", "49"),
            ("section", "44740"),
            ("subsection", "c"),
            ("paragraph", "2"),
        )
    )
    patch = op.text_patch
    assert patch is not None
    assert patch.kind is TextPatchKindEnum.APPEND
    assert patch.selector.match_text == "TEXT_END"
    assert patch.selector.occurrence == 0
    assert patch.replacement == "."

    # The source tree proves the child boundary; materialization appends only to
    # paragraph (2), preserving the sibling paragraph and subsection intro.
    parent = (("subsection", "c"),)
    section = UscSection(
        title=49,
        section="44740",
        heading="",
        address=usc_section_address(49, "44740"),
        statutory_text="Intro\n(1) Existing one.\n(2) Existing two",
        source_credit_raw="",
        repealed=False,
        paragraphs=(
            UscStatutoryParagraph(0, "statutory-body", "Intro", parent),
            UscStatutoryParagraph(1, "statutory-body-1em", "(1) Existing one.", parent),
            UscStatutoryParagraph(1, "statutory-body-1em", "(2) Existing two", parent),
        ),
    )
    outcome = _materialize_one(op, section.statutory_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == "Intro\n(1) Existing one.\n(2) Existing two."

    invalid_shape = replace(
        op,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.APPEND,
            selector=TextSelector(match_text="not-the-end", occurrence=0),
            replacement=".",
        ),
    )
    invalid_outcome = _materialize_one(
        invalid_shape,
        section.statutory_text,
        before_section=section,
    )
    assert isinstance(invalid_outcome, USDryRunRefusal)
    assert invalid_outcome.rule_id == US_DRY_RUN_REFUSED_APPEND_SELECTOR_RULE_ID

    # Unsupported punctuation remains a typed residual; it cannot silently become
    # an arbitrary quoted/structural append.
    unsupported = body.replace("a period at the end", "an em dash at the end")
    unsupported_instr = lower_plaw_amendatory(
        _synthetic_plaw(unsupported), proof_title="49"
    ).instructions[0]
    assert unsupported_instr.operation is None
    assert unsupported_instr.finding is not None
    assert unsupported_instr.finding.rule_id == ADD_AT_END_MISSING_PAYLOAD_FINDING_RULE_ID


def test_insert_at_end_punctuation_word_lowers_to_typed_text_end_append():
    # The corpus also uses ``inserting a semicolon at the end`` for a terminal
    # punctuation append (PL 116-92 §1731(a)(34), 10 U.S.C. §2273(b)(1)).  The
    # typed insert action must not fall through to the generic add-at-end
    # missing-payload residual.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s2273">Section 2273 of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> a semicolon at the end.'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.action == "add_at_end"
    assert instr.witness_rule_id == RULE_ADD_AT_END_PUNCT
    assert instr.finding is None
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(path=(("title", "10"), ("section", "2273")))
    patch = op.text_patch
    assert patch is not None
    assert patch.kind is TextPatchKindEnum.APPEND
    assert patch.selector.match_text == "TEXT_END"
    assert patch.replacement == ";"


def test_insert_at_end_punctuation_word_compound_tail_stays_held_out():
    # A punctuation append followed by another action is not a single terminal
    # patch.  Keep the whole source instruction visible instead of accepting the
    # punctuation prefix and silently dropping the compound tail.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s2273">Section 2273 of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> a semicolon at the end '
        'and inserting “other text”.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == ADD_AT_END_MISSING_PAYLOAD_FINDING_RULE_ID


def test_insert_at_end_punctuation_word_refines_typed_child_endpoint():
    # The same punctuation family may scope the append to a child endpoint:
    # ``adding a period at the end of subsection (b)(2)`` (PL 116-283 §2811(d)(1),
    # 10 U.S.C. §2891a). The endpoint is source-owned and must not widen to the
    # enclosing section.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s2891a">Section 2891a of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="add">adding</amendingAction> a period at the end '
        'of subsection (b)(2).</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.action == "add_at_end"
    assert instr.witness_rule_id == RULE_ADD_AT_END_PUNCT
    assert instr.finding is None
    op = instr.operation
    assert op is not None
    assert op.target == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2891a"),
            ("subsection", "b"),
            ("paragraph", "2"),
        )
    )
    patch = op.text_patch
    assert patch is not None
    assert patch.kind is TextPatchKindEnum.APPEND
    assert patch.selector.match_text == "TEXT_END"
    assert patch.replacement == "."


def test_insert_at_end_punctuation_word_malformed_child_endpoint_stays_held_out():
    # NEGATIVE: a malformed child suffix cannot be partially parsed into a
    # subsection root append. The typed source lane remains visible as a finding.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s2891a">Section 2891a of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="add">adding</amendingAction> a period at the end '
        'of subsection (b)(2.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == ADD_AT_END_MISSING_PAYLOAD_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_92_s1731_unquoted_terminal_punctuation_lowers():
    # Real-corpus witness: PL 116-92 §1731(a)(34) / 10 U.S.C. §2273(b)(1).
    # The source uses the typed verb ``inserting`` rather than ``adding`` and
    # names the punctuation word without a quoted payload.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 92)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-92",
        enacted="2019-12-20",
        proof_title="10",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s1731/a/34")
    )
    assert instr.action == "add_at_end"
    assert instr.witness_rule_id == RULE_ADD_AT_END_PUNCT
    assert instr.finding is None
    assert instr.target_address == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2273"),
            ("subsection", "b"),
            ("paragraph", "1"),
        )
    )
    patch = _patch(instr)
    assert patch.kind is TextPatchKindEnum.APPEND
    assert patch.selector.match_text == "TEXT_END"
    assert patch.replacement == ";"


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_283_s2811_child_terminal_punctuation_lowers():
    # Real-corpus witness: PL 116-283 §2811(d)(1) / 10 U.S.C. §2891a.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 283)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-283",
        enacted="2021-01-01",
        proof_title="10",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s2811/d/1")
    )
    assert instr.action == "add_at_end"
    assert instr.witness_rule_id == RULE_ADD_AT_END_PUNCT
    assert instr.finding is None
    assert instr.target_address == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2891a"),
            ("subsection", "b"),
            ("paragraph", "2"),
        )
    )
    patch = _patch(instr)
    assert patch.kind is TextPatchKindEnum.APPEND
    assert patch.selector.match_text == "TEXT_END"
    assert patch.replacement == "."


def test_typed_add_at_end_prefix_wins_over_operative_words_in_payload():
    # The source action is typed ``add`` and its chapeau owns append semantics.
    # Quoted payload prose may itself contain ``after``/``substituting`` words;
    # those words are enacted text, not a second action family.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t15/s9024/c">Section 9024(c) of title 15, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="add">adding</amendingAction> at the end the following:'
        '<quotedContent><paragraph><num>“(3) </num><content>Partial reimbursement '
        'after December 31, 2020, by substituting “50 percent” for “100 percent”.'
        '</content></paragraph></quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="15").instructions[0]
    assert instr.action == "add_at_end"
    assert instr.witness_rule_id == RULE_ADD_AT_END
    assert instr.finding is None
    op = instr.operation
    assert op is not None
    assert op.target == LegalAddress(
        path=(("title", "15"), ("section", "9024"), ("subsection", "c"))
    )
    assert op.payload is not None
    assert "substituting" in (op.payload.text or "")


def test_insert_at_end_typed_child_lowers_inline_sentence_to_structural_insert():
    # Exact construction family from PL 116-260 §284(a)(1)(A): the source names
    # clause (iii) as the append target and carries one inline quotedText sentence.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t26/s6103/l/13/d">Section 6103(l)(13)(D) of title 26, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> at the end of '
        'clause (iii) the following new sentence: “<quotedText>Under such terms as the '
        'Secretary may prescribe.</quotedText>”</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="26").instructions[0]
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_AT_END_SUBUNIT
    assert instr.finding is None
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.INSERT
    expected = LegalAddress(
        path=(
            ("title", "26"),
            ("section", "6103"),
            ("subsection", "l"),
            ("paragraph", "13"),
            ("subparagraph", "d"),
            ("clause", "iii"),
        )
    )
    assert op.target == expected
    assert op.anchor == expected
    assert op.payload is not None
    assert op.payload.text == "Under such terms as the Secretary may prescribe."


def test_insert_at_end_typed_child_accepts_structured_paragraph_payload():
    # The companion form in PL 116-260 §2005(4) uses a quotedContent paragraph
    # rather than inline quotedText. The typed child anchor still owns the
    # mutation boundary, and the structural payload must remain a child carrier.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s16279">Section 16279 of title 42, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> at the end of '
        'subsection (d) the following:<quotedContent><paragraph><num value="4">“(4) '
        '</num><content>A description of the progress made.</content></paragraph>'
        '</quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_AT_END_SUBUNIT
    assert instr.operation is not None
    op = instr.operation
    expected = LegalAddress(
        path=(("title", "42"), ("section", "16279"), ("subsection", "d"))
    )
    assert op.action is StructuralAction.INSERT
    assert op.target == expected
    assert op.anchor == expected
    assert op.payload is not None
    assert op.payload.children
    assert op.payload.children[0].kind is IRNodeKind.PARAGRAPH
    assert op.payload.children[0].label == "4"
    before = synthetic_usc_section(
        title=42,
        section="16279",
        text="(a) A. (b) B. (c) C. (d) Existing text.",
    )
    outcome = _materialize_one(op, before.statutory_text, before_section=before)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert (signal_rule_id, disposition) == ("", "")
    assert "(d) Existing text." in materialized
    assert "(4) A description of the progress made." in materialized


def test_insert_at_end_typed_child_without_quoted_operand_stays_residual():
    # The anchor phrase alone is not authority for a mutation. Without the one
    # typed quotedText payload, preserve the unsupported insert receipt.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t26/s6103/l/13/d">Section 6103(l)(13)(D) of title 26, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> at the end of '
        'clause (iii) the following new sentence.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="26").instructions[0]
    assert instr.action == "insert_after"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_insert_at_end_new_subunit_requires_matching_typed_payload_child():
    # PL 114-10 §516(a) names only the host paragraph; the quotedContent child
    # owns the new subparagraph (E) identity.  The source action remains INSERT,
    # and the host target is the materialization boundary.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s1395y/b/5">Section 1862(b)(5) of the '
        'Social Security Act</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> at the end the '
        'following new subparagraph:<quotedContent><subparagraph><num value="E">“(E) '
        'End date.—The provisions of this paragraph shall not apply.”</num></subparagraph>'
        '</quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.action == "insert_after"
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.witness_rule_id == RULE_INSERT_AT_END_NEW_SUBUNIT
    assert instr.finding is None
    op = instr.operation
    assert op is not None
    expected = LegalAddress(
        path=(
            ("title", "11"),
            ("section", "1395y"),
            ("subsection", "b"),
            ("paragraph", "5"),
        )
    )
    assert op.action is StructuralAction.INSERT
    assert op.target == expected
    assert op.anchor == expected
    assert op.payload is not None
    assert op.payload.children[0].kind is IRNodeKind.SUBPARAGRAPH
    assert op.payload.children[0].label == "E"
    before = synthetic_usc_section(
        title=11,
        section="1395y",
        text="(b) (5) Existing paragraph.",
    )
    outcome = _materialize_one(op, before.statutory_text, before_section=before)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert (signal_rule_id, disposition) == ("", "")
    assert materialized.endswith("(E) End date.—The provisions of this paragraph shall not apply.")


def test_insert_at_end_new_subunit_mismatched_payload_stays_residual():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s1395y/b/5">Section 1862(b)(5) of the '
        'Social Security Act</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> at the end the '
        'following new subparagraph:<quotedContent><paragraph><num value="E">“(E) '
        'Not a subparagraph payload.”</num></paragraph></quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.action == "insert_after"
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_insert_node_before_prefix_lowers_payload_owned_sibling_and_materializes():
    # The source-order prefix puts the anchor before the operative verb:
    # ``before subsection (b), as redesignated by paragraph (2), by inserting
    # the following``.  The typed subsection payload owns the new sibling (a),
    # while subsection (b) remains the exact placement anchor.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s290aa–4">Section 290aa–4 of title 42, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> before subsection '
        '(b), as redesignated by paragraph (2), by inserting the following:'
        '<quotedContent><subsection><num value="a">“(a) In General.—</num>'
        '<content>The Secretary shall carry out this section.</content></subsection>'
        '</quotedContent>.</content></section>'
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42")
    )
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_NODE_BEFORE_PREFIX
    assert instr.finding is None
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.INSERT
    assert op.anchor == LegalAddress(
        path=(
            ("title", "42"),
            ("section", "290aa–4"),
            ("subsection", "b"),
        )
    )
    assert op.target == LegalAddress(
        path=(
            ("title", "42"),
            ("section", "290aa–4"),
            ("subsection", "a"),
        )
    )
    assert RULE_INSERT_NODE_EXPLICIT_SUBUNIT_SCOPE in op.provenance_tags
    before = synthetic_usc_section(
        title=42,
        section="290aa–4",
        text="(b) Existing subsection.",
    )
    outcome = _materialize_one(op, before.statutory_text, before_section=before)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert (signal_rule_id, disposition) == ("", "")
    assert materialized.index("(a) In General.") < materialized.index(
        "(b) Existing subsection."
    )


def test_insert_node_before_prefix_mismatched_payload_stays_residual():
    # NEGATIVE: the source noun names a subsection, but a paragraph payload does
    # not prove the same sibling level.  Preserve the insert receipt and finding
    # rather than widening the payload to a host replacement.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s290aa–4">Section 290aa–4 of title 42, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> before subsection '
        '(b), as redesignated by paragraph (2), by inserting the following:'
        '<quotedContent><paragraph><num value="a">“(a) Not a subsection.</num>'
        '<content>This payload is intentionally at the wrong level.</content></paragraph>'
        '</quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.action == "insert_after"
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(), reason="canonical US archive is not configured"
)
def test_real_pl114_255_s6004_source_order_before_insert_lowers():
    # Real-corpus witness: PL 114-255 §6004(c)(3) / 42 U.S.C. §290aa–4.  The
    # source-order prefix is the motivating residual for this family.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 255)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-255",
        enacted="2016-12-13",
        proof_title="42",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s6004/3")
    )
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_INSERT_NODE_BEFORE_PREFIX
    assert instr.operation is not None
    assert instr.operation.anchor == LegalAddress(
        path=(
            ("title", "42"),
            ("section", "290aa–4"),
            ("subsection", "b"),
        )
    )
    assert instr.operation.target == LegalAddress(
        path=(
            ("title", "42"),
            ("section", "290aa–4"),
            ("subsection", "a"),
        )
    )
    assert instr.operation.payload is not None
    assert instr.operation.payload.children[0].kind is IRNodeKind.SUBSECTION
    assert instr.operation.payload.children[0].label == "a"


def test_insert_node_after_such_lowers_inherited_anchor_and_materializes():
    # ``such`` is an enacted inheritance qualifier, not a reason to broaden the
    # target. The resolved paragraph is the exact parent of subparagraph (X),
    # and the typed payload owns the new subparagraph (Y).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s1395cc/a/1">Paragraph 1 of subsection (a) '
        'of section 1395cc of title 42, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after such '
        'subparagraph (X) the following new subparagraph:'
        '<quotedContent><subparagraph><num value="Y">“(Y) New notification.</num>'
        '<content>The Secretary shall provide the notification.</content></subparagraph>'
        '</quotedContent>.</content></section>'
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42")
    )
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_NODE_AFTER_SUCH
    op = instr.operation
    assert op is not None
    assert op.anchor == LegalAddress(
        path=(
            ("title", "42"),
            ("section", "1395cc"),
            ("subsection", "a"),
            ("paragraph", "1"),
            ("subparagraph", "X"),
        )
    )
    assert op.target == LegalAddress(
        path=(
            ("title", "42"),
            ("section", "1395cc"),
            ("subsection", "a"),
            ("paragraph", "1"),
            ("subparagraph", "Y"),
        )
    )
    assert RULE_INSERT_NODE_EXPLICIT_SUBUNIT_SCOPE in op.provenance_tags
    before = synthetic_usc_section(
        title=42,
        section="1395cc",
        text="(X) Existing notification.",
    )
    node_overrides: dict[tuple[tuple[str, str], ...], str] = {
        (
            ("subsection", "a"),
            ("paragraph", "1"),
            ("subparagraph", "X"),
        ): "(X) Existing notification."
    }
    outcome = _materialize_one(
        op,
        before.statutory_text,
        before_section=before,
        node_overrides=node_overrides,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert (signal_rule_id, disposition) == ("", "")
    assert materialized.index("(X) Existing notification.") < materialized.index(
        "(Y) New notification."
    )


def test_insert_node_after_such_mismatched_payload_stays_residual():
    # NEGATIVE: a paragraph payload cannot satisfy a ``such subparagraph``
    # anchor, even though both carry a leading label.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s1395cc/a/1">Paragraph 1 of subsection (a) '
        'of section 1395cc of title 42, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after such '
        'subparagraph (X) the following new subparagraph:'
        '<quotedContent><paragraph><num value="Y">“(Y) Wrong level.</num>'
        '<content>This is not a subparagraph.</content></paragraph></quotedContent>.'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(
        _synthetic_plaw(body), proof_title="42"
    ).instructions[0]
    assert instr.action == "insert_after"
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(), reason="canonical US archive is not configured"
)
def test_real_pl114_42_s2_4_insert_after_such_subparagraph_lowers():
    # Real-corpus witness: PL 114-42 §2(4) / 42 U.S.C. §1395cc(a)(1)(X).
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 42)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-42",
        enacted="2015-04-16",
        proof_title="42",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s2/4")
    )
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_INSERT_NODE_AFTER_SUCH
    assert instr.operation is not None
    assert instr.operation.anchor == LegalAddress(
        path=(
            ("title", "42"),
            ("section", "1395cc"),
            ("subsection", "a"),
            ("paragraph", "1"),
            ("subparagraph", "X"),
        )
    )
    assert instr.operation.target == LegalAddress(
        path=(
            ("title", "42"),
            ("section", "1395cc"),
            ("subsection", "a"),
            ("paragraph", "1"),
            ("subparagraph", "Y"),
        )
    )
    assert instr.operation.payload is not None
    assert instr.operation.payload.children[0].label == "Y"


@pytest.mark.skipif(
    not _canonical_archive_available(), reason="canonical US archive is not configured"
)
def test_real_pl114_10_insert_at_end_new_subparagraph_lowers():
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 10)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-10",
        enacted="2015-04-16",
        proof_title="42",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s516/a")
    )
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_INSERT_AT_END_NEW_SUBUNIT
    assert instr.operation is not None
    expected = LegalAddress(
        path=(
            ("title", "42"),
            ("section", "1395y"),
            ("subsection", "b"),
            ("paragraph", "5"),
        )
    )
    assert instr.operation.action is StructuralAction.INSERT
    assert instr.operation.target == expected
    assert instr.operation.anchor == expected
    assert instr.operation.payload is not None
    assert instr.operation.payload.children[0].label == "E"


@pytest.mark.skipif(
    not _canonical_archive_available(), reason="canonical US archive is not configured"
)
def test_real_pl114_94_insert_at_end_new_clause_lowers():
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 94)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-94",
        enacted="2015-11-02",
        proof_title="12",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s82001/b/3")
    )
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_INSERT_AT_END_NEW_SUBUNIT
    assert instr.operation is not None
    assert instr.operation.target == LegalAddress(
        path=(
            ("title", "12"),
            ("section", "1831t"),
            ("subsection", "a"),
            ("paragraph", "2"),
            ("subparagraph", "A"),
        )
    )
    assert instr.operation.anchor == instr.operation.target
    assert instr.operation.payload is not None
    child = instr.operation.payload.children[0]
    assert child.kind is IRNodeKind.BLOCK
    assert child.attrs.get("source_kind") == "clause"
    assert child.label == "iii"


def test_add_at_end_multisection_payload_splits_into_per_section_inserts():
    # Container-level add-at-end with a block that defines multiple new sections.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/c11">Chapter 11 of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">adding</amendingAction> at the end the '
        "following:<quotedContent>SUBCHAPTER V—TEST “§ 1100A. First new section “(a)"
        " Body one. “§ 1100B. Second new section “(b) Body two.”</quotedContent>."
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "add_at_end"
    assert instr.operation is not None
    targets = {str(op.target) for op in (instr.operation, *instr.extra_operations)}
    assert targets == {"title:11/section:1100A", "title:11/section:1100B"}


def test_add_at_end_single_typed_section_payload_preserves_descendant_tree():
    """A one-section add-at-end uses the typed section boundary, not flat splitting.

    PL 114-22 §101(a) carries the new USC section as one structured child.  The
    lowerer must retain that child and its descendants so same-act §905 edits
    can address ``§3014(e)(1)(B)/(C)`` without reparsing prose.
    """
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t18/ch201">Chapter 201 of title 18, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="add">adding</amendingAction> at the end the '
        'following:<quotedContent><section><num value="3014">“§ 3014.</num>'
        '<heading>Additional special assessment</heading>'
        '<subsection><num value="e">“(e) </num><heading>Use of Funds.—</heading>'
        '<paragraph><num value="1">“(1) </num><heading>In general.—</heading>'
        '<subparagraph><num value="A">“(A) </num><content>alpha;</content></subparagraph>'
        '<subparagraph><num value="B">“(B) </num><content>beta; and</content></subparagraph>'
        '<subparagraph><num value="C">“(C) </num><content>gamma.</content></subparagraph>'
        '</paragraph><paragraph><num value="2">“(2) </num><content>Limitation.</content>'
        '</paragraph></subsection>'
        '<subsection><num value="h">“(h) </num><heading>Health or Medical Services.—</heading>'
        '<paragraph><num value="2">“(2) </num><content>Use of funds—</content>'
        '<subparagraph><num value="A">“(A) </num><content>alpha;</content></subparagraph>'
        '<subparagraph><num value="B">“(B) </num><content>beta; and</content></subparagraph>'
        '<subparagraph><num value="C">“(C) </num><content>gamma.</content></subparagraph>'
        '</paragraph></subsection></section></quotedContent>.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="18")
    instruction = report.instructions[0]
    assert instruction.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instruction.operation is not None
    operation = instruction.operation
    assert operation.action is StructuralAction.INSERT
    assert operation.target == LegalAddress(
        path=(("title", "18"), ("section", "3014"))
    )
    payload = operation.payload
    assert payload is not None
    assert len(payload.children) == 1
    section = payload.children[0]
    assert section.kind is IRNodeKind.SECTION
    assert section.label == "3014"
    assert {child.label for child in section.children} == {"e", "h"}
    paragraph = next(child for child in section.children if child.label == "e").children[0]
    assert paragraph.kind is IRNodeKind.PARAGRAPH
    assert [child.label for child in paragraph.children] == ["A", "B", "C"]


def test_add_at_end_duplicate_section_labels_keep_typed_operation_identity():
    """A reused source label keeps both distinct payloads addressable."""
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/c11">Chapter 11 of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">adding</amendingAction> at the end the '
        'following:<quotedContent>“§ 1100A. First declaration “(a) First body.” '
        '“§ 1100A. Second declaration “(a) Second body.”</quotedContent>.'
        '</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instruction = report.instructions[0]
    operations = (instruction.operation, *instruction.extra_operations)
    selected = tuple(
        operation
        for operation in operations
        if operation is not None and str(operation.target) == "title:11/section:1100A"
    )
    assert len(selected) == 2
    assert len({operation.op_id for operation in selected}) == 2
    assert all(
        OPERATION_ID_COLLISION_WITNESS_RULE_ID in operation.provenance_tags
        for operation in selected
    )
    assert any(
        finding.rule_id == OPERATION_ID_COLLISION_WITNESS_RULE_ID
        for finding in report.findings
    )


def test_following_sections_list_after_operands_fans_out_explicit_targets():
    # Source witness: PL 116-283 §611(b)/(d), where the converter places the
    # ``(1) Section ... (2) Section ...`` list AFTER the quoted strike/insert
    # operands. The bare ``/us/usc/t10``/``/t37`` title ref cannot authorize a
    # section-level operation; only the consecutive enumerated list may do so.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content>The following sections of title 10, United States Code, are amended '
        'by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new</quotedText>”:(1) Section 2130a(a)(1), relating to nurses. '
        '(2) Section 16302(d), relating to loans.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    assert len(report.instructions) == 2
    by_target = {str(i.target_address): i for i in report.instructions}
    assert set(by_target) == {
        "title:10/section:2130a/subsection:a/paragraph:1",
        "title:10/section:16302/subsection:d",
    }
    for instr in by_target.values():
        assert instr.instruction_status.value == "accepted"
        assert instr.operation is not None
        assert RULE_FOLLOWING_SECTION_LIST in instr.operation.provenance_tags
        assert instr.operation.text_patch is not None
        assert instr.operation.text_patch.selector.match_text == "old"
        assert instr.operation.text_patch.replacement == "new"


def test_following_sections_list_requires_a_complete_numbered_run():
    # A single numbered item is not enough evidence for fan-out. The unresolved
    # instruction remains visible instead of broadening the bare-title target or
    # inventing the missing second section.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content>The following sections of title 10, United States Code, are amended '
        'by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new</quotedText>”:(1) Section 2130a(a)(1), relating to nurses, '
        'and another section.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    assert len(report.instructions) == 1
    instr = report.instructions[0]
    assert instr.instruction_status.value == "unsupported"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == TARGET_UNRESOLVED_FINDING_RULE_ID


def test_following_sections_list_does_not_fan_out_a_nonconsecutive_prefix():
    # A valid-looking (1) item followed by (3) is not a complete list. Keeping the
    # prefix out of replay prevents the missing (2) target from being silently lost.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content>The following sections of title 10, United States Code, are amended '
        'by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new</quotedText>”:(1) Section 2130a(a)(1), relating to nurses. '
        '(3) Section 16302(d), relating to loans.</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = report.instructions[0]
    assert instr.instruction_status.value == "unsupported"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == TARGET_UNRESOLVED_FINDING_RULE_ID


def test_following_sections_list_ignores_section_enumerators_inside_operands():
    # A quoted replacement may itself contain numbered prose such as ``(1) Section``.
    # The target-list recognizer runs on the quoted-subtree-pruned surface, so those
    # payload words cannot authorize a fan-out.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content>The following sections of title 10, United States Code, are amended '
        'by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>(1) Section 2130a(a)(1). (2) Section 16302(d).</quotedText>”.'
        '</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = report.instructions[0]
    assert instr.instruction_status.value == "unsupported"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == TARGET_UNRESOLVED_FINDING_RULE_ID


def test_title_only_chapeau_threads_ancestor_section_to_conforming_amendment():
    # Nested conforming-amendment form: the title lives on the parent chapeau, and an
    # intermediate ancestor names the target section. The leaf inherits that full section.
    body = (
        '<section identifier="/us/pl/116/900/s4"><num value="4">SEC. 4. </num>'
        "<heading>Conforming amendments</heading>"
        '<subsection identifier="/us/pl/116/900/s4/a" role="instruction">'
        '<num value="a">(a)</num><heading>Title 11.—</heading>'
        "<content>Title 11, United States Code, is amended—"
        '<paragraph identifier="/us/pl/116/900/s4/a/2">'
        '<num value="2">(2)</num> in section 322(a), '
        '<amendingAction type="amend">by redesignating</amendingAction> '
        'subsections <amendingAction type="redesignate">(i) through (k)</amendingAction> '
        'as subsections <amendingAction type="redesignate">(j) through (l)</amendingAction>.'
        "</paragraph></content></subsection></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "redesignate"
    assert str(instr.target_address) == "title:11/section:322/subsection:a"
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.RENUMBER
    # Single-letter alphabetic labels like (i)-(k) may route through the
    # roman-numeral range handler if the endpoints happen to be roman
    # numerals; both produce valid RENUMBER ops.
    assert instr.operation.witness_rule_id in (
        RULE_REDESIGNATE_RANGE,
        "us_amend_redesignate_range_roman",
    )


def test_alphabetic_redesignate_range_lowers_to_renumber_high_end_first():
    # Non-numeric alphabetic redesignation ranges are enumerable by character offset.
    # High-end-first ordering prevents intermediate relabel collisions.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s322">Section 322 of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> subsections '
        '<amendingAction type="redesignate">(i) through (k)</amendingAction> as subsections '
        '<amendingAction type="redesignate">(j) through (l)</amendingAction>.'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "redesignate"
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.RENUMBER
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    from_labels: list[str] = []
    to_labels: list[str] = []
    for op in ops:
        assert op.destination is not None
        assert op.target.path[-1] == ("subsection", op.target.leaf_label())
        assert op.destination.path[-1] == ("subsection", op.destination.leaf_label())
        from_labels.append(str(op.target.leaf_label()))
        to_labels.append(str(op.destination.leaf_label() if op.destination else ""))
    assert from_labels == ["k", "j", "i"]
    assert to_labels == ["l", "k", "j"]


def test_redesignate_range_accepts_comma_before_destination():
    # PL 116-92 §3506(d)(2)(B) inserts a comma between the source range and
    # ``as``; punctuation does not change the contiguous range proof.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t46/s53704/c/4">Paragraph (4) of subsection (c) of '
        'section 53704 of title 46, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="redesignate">redesignating</amendingAction> subparagraphs '
        '<amendingAction type="redesignate">(B) through (K)</amendingAction>, as '
        'subparagraphs <amendingAction type="redesignate">(A) through (J)</amendingAction>, '
        'respectively.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="46").instructions[0]
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 10
    assert [str(op.target.leaf_label()) for op in ops] == list("kjihgfedcb")
    destination_labels: list[str] = []
    for op in ops:
        destination = op.destination
        assert destination is not None
        destination_labels.append(str(destination.leaf_label()))
    assert destination_labels == list("jihgfedcba")
    assert all(op.witness_rule_id == RULE_REDESIGNATE_RANGE for op in ops)


def test_redesignate_range_historical_through_typo_is_typed_and_rejectable():
    # Historical-tolerance witness: PL 114-94 §24332(3) publishes ``though``
    # where the range connector is ``through``. Lower the bounded members but
    # retain the source pathology as a strict-rejectable finding.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t23/s167">Section 167 of title 23, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsections <amendingAction type="redesignate">(b) though (e)</amendingAction> '
        'as subsections <amendingAction type="redesignate">(e) through (h)</amendingAction>, '
        'respectively; and</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23").instructions[0]
    assert instr.instruction_status == "accepted"
    assert instr.operation is not None
    assert instr.witness_rule_id == RULE_REDESIGNATE_RANGE_THOUGH
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_REDESIGNATE_RANGE_THOUGH
    ops = (instr.operation, *instr.extra_operations)
    assert [str(op.target.leaf_label()) for op in ops] == ["e", "d", "c", "b"]
    assert [str(op.destination.leaf_label()) for op in ops if op.destination] == [
        "h",
        "g",
        "f",
        "e",
    ]


def test_redesignate_range_destination_connector_comma_is_typed_and_rejectable():
    # Historical-tolerance witness: PL 114-328 §922(c)(2)(A) publishes a comma
    # between the first destination label and ``through``. The punctuation is
    # not an operand, but it remains a strict-rejectable source finding.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s1383/e/2">Paragraph (2) of subsection '
        '(e) of section 1383 of title 42, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="redesignate">redesignating</amendingAction> '
        'subsections (f) through (k) as subsections (g), through (l), respectively;'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.instruction_status == "accepted"
    assert instr.operation is not None
    assert instr.witness_rule_id == RULE_REDESIGNATE_RANGE_COMMA
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_REDESIGNATE_RANGE_COMMA
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 6
    assert [str(op.target.leaf_label()) for op in ops] == list("kjihgf")
    assert [str(op.destination.leaf_label()) for op in ops if op.destination] == list("lkjihg")


def test_redesignate_range_through_typo_rule_does_not_fire_on_through():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t23/s167">Section 167 of title 23, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsections (b) through (e) as subsections (e) through (h), respectively;'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23").instructions[0]
    assert instr.instruction_status == "accepted"
    assert instr.witness_rule_id == RULE_REDESIGNATE_RANGE
    assert instr.finding is None


def test_redesignate_mixed_range_and_list_lowers_in_source_order():
    # PL 116-94 §302(a)(3) mixes one contiguous source range with two explicit
    # labels and pairs it to the same expanded cardinality via ``respectively``.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t20/s5602">Section 5602 of title 20, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        'paragraphs <amendingAction type="redesignate">(3) through (5)</amendingAction>, '
        '(8), and (9) as paragraphs '
        '<amendingAction type="redesignate">(4) through (6)</amendingAction>, '
        '(11), and (12), respectively; and</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="20").instructions[0]
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 5
    assert [str(op.target.leaf_label()) for op in ops] == ["3", "4", "5", "8", "9"]
    assert [str(op.destination.leaf_label()) for op in ops if op.destination is not None] == [
        "4",
        "5",
        "6",
        "11",
        "12",
    ]
    assert all(op.witness_rule_id == RULE_REDESIGNATE_MIXED_LIST for op in ops)


def test_redesignate_mixed_range_and_list_refuses_mismatched_cardinality():
    # A source range/list with four members cannot be paired to a three-member
    # destination range.  It must remain the strict-rejectable typed residual.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t20/s5602">Section 5602 of title 20, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        'paragraphs (3) through (5), (8) as paragraphs (4) through (6), respectively;'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="20").instructions[0]
    assert instr.instruction_status.value == "unsupported"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


def test_redesignate_repeated_kind_range_groups_lower_in_source_order():
    # PL 116-261 §3(b)(1): two explicitly repeated paragraph ranges are paired
    # to two destination ranges. The bounded comma before ``as`` is punctuation,
    # while each ``paragraphs`` marker proves the same structural kind.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t25/s4302">Section 4302 of title 25, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        'paragraphs <amendingAction type="redesignate">(1) through (6)</amendingAction> '
        'and paragraphs <amendingAction type="redesignate">(7) through (9)</amendingAction>, '
        'as paragraphs <amendingAction type="redesignate">(2) through (7)</amendingAction> '
        'and paragraphs <amendingAction type="redesignate">(9) through (11)</amendingAction>, '
        'respectively; and</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="25").instructions[0]
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_REDESIGNATE_MIXED_LIST
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 9
    assert [str(op.target.leaf_label()) for op in ops if op is not None] == [
        str(n) for n in range(1, 10)
    ]
    assert [
        str(op.destination.leaf_label())
        for op in ops
        if op is not None and op.destination is not None
    ] == [str(n) for n in (2, 3, 4, 5, 6, 7, 9, 10, 11)]
    assert all(
        op is not None
        and op.target.path[-1][0] == "paragraph"
        and op.destination is not None
        and op.destination.path[-1][0] == "paragraph"
        and op.witness_rule_id == RULE_REDESIGNATE_MIXED_LIST
        for op in ops
    )


def test_redesignate_repeated_kind_range_groups_refuse_kind_mismatch():
    # NEGATIVE: a second operand with a different noun is not a repeated-kind
    # range group. Do not erase that boundary by accepting only its labels.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t25/s4302">Section 4302 of title 25, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        'paragraphs (1) through (2) and subsections (a) through (b) as paragraphs '
        '(2) through (3) and paragraphs (4) through (5), respectively;'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="25").instructions[0]
    assert instr.instruction_status == "unsupported"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_94_mixed_redesignation_lists_lower():
    # Real witnesses: PL 116-94 §§302(a)(3) and 1102(a)(1)(C).
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 94)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-94",
        enacted="2019-12-20",
        proof_title="20",
    )
    first = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s302/a/3")
    )
    assert first.finding is None
    assert first.witness_rule_id == RULE_REDESIGNATE_MIXED_LIST
    first_ops = (first.operation, *first.extra_operations)
    assert [str(op.target.leaf_label()) for op in first_ops if op is not None] == [
        "3",
        "4",
        "5",
        "8",
        "9",
    ]

    report_17 = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-94",
        enacted="2019-12-20",
        proof_title="17",
    )
    second = next(
        item
        for item in report_17.instructions
        if item.instruction_id.endswith("/s1102/a/1/C")
    )
    assert second.finding is None
    assert second.witness_rule_id == RULE_REDESIGNATE_MIXED_LIST
    second_ops = (second.operation, *second.extra_operations)
    assert [str(op.target.leaf_label()) for op in second_ops if op is not None] == [
        "4",
        "5",
        "6",
        "7",
        "8",
        "11",
        "12",
        "14",
    ]


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_261_s3_repeated_kind_range_groups_lower():
    # Canonical witness: PL 116-261 §3(b)(1) / 25 U.S.C. §4302 says
    # ``redesignating paragraphs (1) through (6) and paragraphs (7) through (9),
    # as paragraphs (2) through (7) and paragraphs (9) through (11),
    # respectively``. The repeated same-kind markers and bounded ranges provide
    # nine source-order pairs; the comma before ``as`` is non-semantic.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 261)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-261",
        enacted="2020-12-27",
        proof_title="25",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s3/b/1")
    )
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_REDESIGNATE_MIXED_LIST
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 9
    assert [str(op.target) for op in ops if op is not None] == [
        f"title:25/section:4302/paragraph:{n}" for n in range(1, 10)
    ]
    assert [
        str(op.destination)
        for op in ops
        if op is not None and op.destination is not None
    ] == [
        f"title:25/section:4302/paragraph:{n}"
        for n in (2, 3, 4, 5, 6, 7, 9, 10, 11)
    ]


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_94_s24332_redesignate_through_typo_lowers():
    # Canonical witness: PL 114-94 §24332(3) / 49 U.S.C. §32304A uses
    # ``subsections (b) through (e) as subsections (e) though (h), respectively``.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 94)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-94",
        enacted="2015-12-04",
        proof_title="49",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s24332/3")
    )
    assert instr.instruction_status == "accepted"
    assert instr.witness_rule_id == RULE_REDESIGNATE_RANGE_THOUGH
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_REDESIGNATE_RANGE_THOUGH
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 4
    assert [str(op.target) for op in ops if op is not None] == [
        "title:49/section:32304A/subsection:e",
        "title:49/section:32304A/subsection:d",
        "title:49/section:32304A/subsection:c",
        "title:49/section:32304A/subsection:b",
    ]
    assert [
        str(op.destination)
        for op in ops
        if op is not None and op.destination is not None
    ] == [
        "title:49/section:32304A/subsection:h",
        "title:49/section:32304A/subsection:g",
        "title:49/section:32304A/subsection:f",
        "title:49/section:32304A/subsection:e",
    ]


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_94_s1120_parenthetical_layout_tail_lowers():
    # Canonical witness: PL 114-94 §1120(a)(1)(A) appends the presentation-only
    # parenthetical ``(and by moving the subclauses 2 ems to the right)`` to a
    # two-member clause-to-subclause redesignation.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 94)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-94",
        enacted="2015-12-04",
        proof_title="23",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s1120/1/A")
    )
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_REDESIGNATE_PAIRS
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 2
    assert [str(op.target) for op in ops if op is not None] == [
        "title:23/section:201/subsection:c/paragraph:6/subparagraph:A/clause:i",
        "title:23/section:201/subsection:c/paragraph:6/subparagraph:A/clause:ii",
    ]
    assert [str(op.destination) for op in ops if op is not None] == [
        "title:23/section:201/subsection:c/paragraph:6/subparagraph:A/subclause:I",
        "title:23/section:201/subsection:c/paragraph:6/subparagraph:A/subclause:II",
    ]


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_94_s3012_quoted_old_unquoted_reference_lowers():
    # Canonical witness: PL 114-94 §3012(a)(2)(A)(i) replaces the quoted
    # ``section 5338(i)`` reference with the bare ``section 5338(f)`` reference.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 94)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-94",
        enacted="2015-12-04",
        proof_title="49",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s3012/2/A/i")
    )
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_UNQUOTED_REFERENCE
    assert instr.operation is not None
    assert str(instr.operation.target) == (
        "title:49/section:5327/subsection:d/paragraph:1"
    )
    patch = instr.operation.text_patch
    assert patch is not None
    assert patch.selector.match_text == "section 5338(i)"
    assert patch.replacement == "section 5338(f)"


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_94_s4005_second_period_at_end_lowers():
    # Canonical witness: PL 114-94 §4005(c)(3)(B) removes the duplicated terminal
    # period from 23 U.S.C. §405(d)(7)(D), whose 2014 edition reads ``lower..``.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 94)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-94",
        enacted="2015-12-04",
        proof_title="23",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s4005/c/3/B")
    )
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_STRIKE_SECOND_PERIOD_AT_END
    assert instr.operation is not None
    assert str(instr.operation.target) == (
        "title:23/section:405/subsection:d/paragraph:7/subparagraph:D"
    )
    patch = instr.operation.text_patch
    assert patch is not None
    assert patch.selector.match_text == ".."
    assert patch.selector.occurrence == -1
    assert patch.selector.occurrence_mode == "Last"
    assert patch.replacement == "."


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_94_title23_new_section_and_payload_redesignate_lower():
    # Canonical witnesses: §1105(a) creates 23 U.S.C. §117 from the whole-title
    # chapeau, while §1116(a) replaces §167 with body prose that says
    # ``redesignate``.  Both must retain their typed source owners.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 94)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-94",
        enacted="2015-12-04",
        proof_title="23",
    )

    inserted = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s1105/a")
    )
    assert inserted.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert inserted.finding is None
    assert inserted.witness_rule_id == RULE_INSERT_NODE_AFTER
    assert inserted.operation is not None
    assert inserted.operation.anchor == LegalAddress(
        path=(("title", "23"), ("section", "116"))
    )
    assert inserted.operation.target == LegalAddress(
        path=(("title", "23"), ("section", "117"))
    )
    assert (
        f"target_resolution:{RULE_TARGET_TITLE_SCOPE_INSERT_NODE_AFTER}"
        in inserted.operation.provenance_tags
    )

    replaced = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s1116/a")
    )
    assert replaced.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert replaced.finding is not None
    assert (
        replaced.finding.rule_id
        == us_amendatory.STRUCTURAL_QUOTE_MARKER_NORMALIZATION_FINDING_RULE_ID
    )
    assert replaced.action == "amend_to_read"
    assert replaced.operation is not None
    assert replaced.operation.action is StructuralAction.REPLACE
    assert replaced.operation.target == LegalAddress(
        path=(("title", "23"), ("section", "167"))
    )
    assert replaced.operation.payload is not None
    assert "redesignate" in replaced.operation.payload.text


def test_cross_kind_digit_to_alpha_redesignate_range_lowers_to_renumber():
    # Cross-kind range mapping digit labels to single-letter alpha labels (the
    # digit maps to its alphabet position — 1->A, 2->B, ... ). The range regex
    # matches; the handler enumerates the cross-kind pairs and tags the ops with
    # RULE_REDESIGNATE_RANGE_CROSS_KIND so the materializer can validate the
    # different from/to kinds. Source witness: PL 109-59 §4141.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'paragraphs (1) through (6) as subparagraphs (A) through (F), respectively.'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "redesignate"
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.RENUMBER
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 6
    renumbers = sorted(
        (str(op.target.leaf_label()), str(op.destination.leaf_label() if op.destination else ""))
        for op in ops
    )
    assert renumbers == [("1", "A"), ("2", "B"), ("3", "C"), ("4", "D"), ("5", "E"), ("6", "F")]
    for op in ops:
        assert op.witness_rule_id == RULE_REDESIGNATE_RANGE_CROSS_KIND
        assert op.target.path[-1][0] == "paragraph"
        assert op.destination is not None
        assert op.destination.path[-1][0] == "subparagraph"


def test_cross_kind_alpha_to_digit_redesignate_range_lowers_to_renumber():
    # The inverse cross-kind mapping is equally explicit: A=1, B=2, ... .
    # This source shape also omits the comma before ``respectively``; the word
    # still owns the source-order pairing and punctuation must not block it.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s4375">Section 4375 of title 10, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "subparagraphs (A) through (F) as paragraphs (1) through (6) respectively."
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.action == "redesignate"
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 6
    renumbers = sorted(
        (
            str(op.target.leaf_label()),
            str(op.destination.leaf_label() if op.destination else ""),
        )
        for op in ops
    )
    assert renumbers == [("A", "1"), ("B", "2"), ("C", "3"), ("D", "4"), ("E", "5"), ("F", "6")]
    for op in ops:
        assert op.witness_rule_id == RULE_REDESIGNATE_RANGE_CROSS_KIND
        assert op.target.path[-1][0] == "subparagraph"
        assert op.destination is not None
        assert op.destination.path[-1][0] == "paragraph"


def test_cross_kind_alpha_to_roman_redesignate_range_lowers_to_renumber():
    # A source-owned alphabet-to-Roman position mapping is deterministic when
    # both endpoints and the equal span are explicit. Source witness: PL 114-74
    # §824(c)(2)(A)(ii).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s1383/e/2">Paragraph (2) of subsection '
        '(e) of section 1383 of title 42, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="redesignate">redesignating</amendingAction> '
        'subparagraphs (A) through (C) as clauses (i) through (iii), respectively;'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.action == "redesignate"
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 3
    renumbers = sorted(
        (
            str(op.target.leaf_label()),
            str(op.destination.leaf_label() if op.destination else ""),
        )
        for op in ops
    )
    assert renumbers == [("A", "i"), ("B", "ii"), ("C", "iii")]
    for op in ops:
        assert op.witness_rule_id == RULE_REDESIGNATE_RANGE_CROSS_KIND
        assert op.target.path[-1][0] == "subparagraph"
        assert op.destination is not None
        assert op.destination.path[-1][0] == "clause"


def test_cross_kind_alpha_to_single_letter_roman_range_lowers_to_renumber():
    # ``(i)`` and ``(v)`` are single-letter surface tokens, but in a
    # clause-labelled destination they are canonical Roman endpoints.  The
    # generic alpha→alpha recognizer must defer to the typed alpha→Roman
    # mapping instead of treating A→E and i→v as an equal alphabetic span.
    # Source witness: PL 116-22 §205(a)(4)(C)(i).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s247d-4/c/3">Paragraph (3) of '
        'subsection (c) of section 247d-4 of title 42, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="redesignate">redesignating</amendingAction> '
        'subparagraphs (A) through (E) as clauses (i) through (v), respectively, '
        'and adjusting the margins accordingly;'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.action == "redesignate"
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 5
    assert [
        (str(op.target.leaf_label()), str(op.destination.leaf_label() if op.destination else ""))
        for op in ops
    ] == [("E", "v"), ("D", "iv"), ("C", "iii"), ("B", "ii"), ("A", "i")]
    assert all(op.witness_rule_id == RULE_REDESIGNATE_RANGE_CROSS_KIND for op in ops)
    assert all(op.target.path[-1][0] == "subparagraph" for op in ops)
    assert all(op.destination is not None and op.destination.path[-1][0] == "clause" for op in ops)


def test_cross_kind_alpha_to_roman_range_refuses_mismatched_span():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s1383/e/2">Paragraph (2) of subsection '
        '(e) of section 1383 of title 42, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="redesignate">redesignating</amendingAction> '
        'subparagraphs (A) through (C) as clauses (i) through (iv), respectively;'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


def test_cross_kind_alpha_to_digit_range_refuses_mismatched_span():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s4375">Section 4375 of title 10, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "subparagraphs (A) through (C) as paragraphs (1) through (4), respectively."
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


def test_multi_kind_compound_pairs_lowers_one_renumber_per_pair():
    # 'redesignating clauses (i) and (ii) and subclauses (I) and (II) as
    # subclauses (I) and (II) and items (aa) and (bb), respectively' — a
    # compound of two paired relabel groups whose kinds cycle within a single
    # instruction. The multi-kind pair recognizer zips the (kind, label) tuples
    # in source order. Source witness: PL 108-136 §1073.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "clauses (i) and (ii) and subclauses (I) and (II) as subclauses (I) and "
        "(II) and items (aa) and (bb), respectively."
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "redesignate"
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.RENUMBER
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 4
    renumbers: list[tuple[str, str, str, str]] = []
    for op in ops:
        assert op.witness_rule_id == RULE_REDESIGNATE_MULTI_KIND_PAIRS
        from_kind = op.target.path[-1][0]
        from_lbl = str(op.target.leaf_label())
        assert op.destination is not None
        to_kind = op.destination.path[-1][0]
        to_lbl = str(op.destination.leaf_label() if op.destination else "")
        renumbers.append((from_kind, from_lbl, to_kind, to_lbl))
    # Expected source-destination pairs (zipped in source order):
    #   clause (i) -> subclause (I)
    #   clause (ii) -> subclause (II)
    #   subclause (I) -> item (aa)
    #   subclause (II) -> item (bb)
    assert sorted(renumbers) == sorted([
        ("clause", "i", "subclause", "I"),
        ("clause", "ii", "subclause", "II"),
        ("subclause", "I", "item", "aa"),
        ("subclause", "II", "item", "bb"),
    ])


def test_compound_redesignation_chain_lowers_nested_pairs():
    # The second redesignation is scoped by ``of such subparagraph (A)`` to the
    # first destination created by the first pair list.  It must not be parsed
    # as another sibling-level pair list under the enclosing section.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s2304">Section 2304 of title 10, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "clauses (i) and (ii) as subparagraphs (A) and (B), respectively, "
        '<amendingAction type="redesignate">redesignating</amendingAction> '
        "subclauses (I) and (II) of such subparagraph (A) as clauses (i) and (ii), "
        "respectively, and moving such subparagraphs two ems to the right."
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 4
    assert [
        (str(op.target), str(op.destination)) for op in ops
    ] == [
        (
            "title:10/section:2304/clause:i",
            "title:10/section:2304/subparagraph:A",
        ),
        (
            "title:10/section:2304/clause:ii",
            "title:10/section:2304/subparagraph:B",
        ),
        (
            "title:10/section:2304/subparagraph:A/subclause:I",
            "title:10/section:2304/subparagraph:A/clause:i",
        ),
        (
            "title:10/section:2304/subparagraph:A/subclause:II",
            "title:10/section:2304/subparagraph:A/clause:ii",
        ),
    ]
    assert all(op.witness_rule_id == RULE_REDESIGNATE_COMPOUND_CHAIN for op in ops)


@pytest.mark.parametrize(
    "chain_tail",
    (
        "of such subparagraph (B) as clauses (i) and (ii), respectively.",
        "of such subparagraph (A) as clauses (i), (ii), and (iii), respectively.",
    ),
)
def test_compound_redesignation_chain_rejects_unproven_parent_or_count(chain_tail: str):
    # A mismatched ``such`` parent and an unequal second list are both
    # unresolved: accepting either would invent a nested target or a pairing.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s2304">Section 2304 of title 10, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "clauses (i) and (ii) as subparagraphs (A) and (B), respectively, "
        '<amendingAction type="redesignate">redesignating</amendingAction> '
        f"subclauses (I) and (II) {chain_tail}"
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


def test_ordinal_prefixed_redesignation_lowers_and_emits_ordinal_dropped_finding():
    # 'redesignating the second paragraph (6) as paragraph (7)' — the ordinal
    # tiebreaker cannot be encoded in LegalAddress positionally, so the lowerer
    # strips it for matching and emits RULE_REDESIGNATE_ORDINAL_DROPPED as a
    # findings witness (§1.1). Source witness: PL 108-136 §3016.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "the second paragraph (6) as paragraph (7)."
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "redesignate"
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.RENUMBER
    assert str(instr.operation.target.leaf_label()) == "6"
    assert instr.operation.destination is not None
    assert str(instr.operation.destination.leaf_label()) == "7"
    # The finding is the ordinal-dropped witness (strict-mode rejectable).
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_REDESIGNATE_ORDINAL_DROPPED
    # The op carries the ordinal-dropped witness in its provenance_tags too.
    assert RULE_REDESIGNATE_ORDINAL_DROPPED in instr.operation.provenance_tags


def test_redesignate_alphabetical_order_tail_lowers_pairs_and_keeps_finding():
    # PL 114-95 §1009(2): the labels are executable, while the enacted tail asks
    # OLRC to reorder the renamed siblings. The current LegalOperation waist has
    # no sibling-slot carrier, so lower only the two proved RENUMBER pairs and
    # preserve the ordering directive as a strict-rejectable finding.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t20/s6315">Section 6315 of title 20, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsections (b) and (c) as subsections (c) and (b), respectively, and '
        'moving those redesignated subsections so as to appear in alphabetical '
        'order;</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="20").instructions[0]
    assert instr.instruction_status == "accepted"
    assert instr.witness_rule_id == RULE_REDESIGNATE_PAIRS
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_REDESIGNATE_ORDERING_HELD_OUT
    assert "alphabetical order" in instr.finding.raw_text
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 2
    assert [str(op.target.leaf_label()) for op in ops if op is not None] == ["b", "c"]
    assert [
        str(op.destination.leaf_label())
        for op in ops
        if op is not None and op.destination is not None
    ] == ["c", "b"]
    assert all(
        op is not None
        and op.witness_rule_id == RULE_REDESIGNATE_PAIRS
        and RULE_REDESIGNATE_ORDERING_HELD_OUT in op.provenance_tags
        for op in ops
    )


def test_redesignate_semantic_move_tail_does_not_trigger_ordering_cleanup():
    # NEGATIVE: a named move to a destination is not the bounded presentation
    # ordering tail. Do not strip it to make the pair parser succeed.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t20/s6315">Section 6315 of title 20, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsections (b) and (c) as subsections (c) and (b), respectively, and '
        'moving subsection (b) to the end;</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="20").instructions[0]
    assert instr.instruction_status == "unsupported"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID
    assert instr.finding.rule_id != RULE_REDESIGNATE_ORDERING_HELD_OUT


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_95_alphabetical_redesignation_tail_lowers_pairs():
    # Archive witness: PL 114-95 §1009(2) / 20 U.S.C. §6315. The source-owned
    # label migration is executable; the explicit alphabetical sibling ordering
    # remains a typed finding until the core operation waist grows a slot carrier.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 95)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-95",
        enacted="2015-12-10",
        proof_title="20",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s1009/2")
    )
    assert instr.instruction_status == "accepted"
    assert instr.witness_rule_id == RULE_REDESIGNATE_PAIRS
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_REDESIGNATE_ORDERING_HELD_OUT
    ops = (instr.operation, *instr.extra_operations)
    assert [str(op.target) for op in ops if op is not None] == [
        "title:20/section:6315/subsection:b",
        "title:20/section:6315/subsection:c",
    ]
    assert [
        str(op.destination)
        for op in ops
        if op is not None and op.destination is not None
    ] == [
        "title:20/section:6315/subsection:c",
        "title:20/section:6315/subsection:b",
    ]


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_74_alpha_to_roman_redesignation_lowers():
    # Archive witness: PL 114-74 §824(c)(2)(A)(ii) / 42 U.S.C. §1383(e)(2).
    # The explicit A→i, B→ii, C→iii cross-kind mapping is source-authorized.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 74)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-74",
        enacted="2015-11-02",
        proof_title="42",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s824/c/2/A/ii")
    )
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 3
    assert sorted(
        (
            str(op.target.leaf_label()),
            str(op.destination.leaf_label() if op.destination else ""),
        )
        for op in ops
    ) == [("A", "i"), ("B", "ii"), ("C", "iii")]
    assert all(op.witness_rule_id == RULE_REDESIGNATE_RANGE_CROSS_KIND for op in ops)


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_22_single_letter_roman_redesignation_lowers():
    # Canonical witness: PL 116-22 §205(a)(4)(C)(i) / 42 U.S.C. §247d-4(c)(3).
    # The source uses the single-letter Roman endpoint ``(v)``; this catches
    # the recognizer ordering bug that the shorter A→C / i→iii witness cannot.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 22)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-22",
        enacted="2019-06-24",
        proof_title="42",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s205/a/4/C/i")
    )
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 5
    assert [
        (str(op.target.leaf_label()), str(op.destination.leaf_label() if op.destination else ""))
        for op in ops
    ] == [("E", "v"), ("D", "iv"), ("C", "iii"), ("B", "ii"), ("A", "i")]
    assert all(op.witness_rule_id == RULE_REDESIGNATE_RANGE_CROSS_KIND for op in ops)


def test_singular_redesignation_with_bare_as_so_redesignated_lowers():
    # A singular operand may name the prior relabel inline: ``paragraph (7),
    # as so redesignated, as paragraph (8)``.  The marker is lineage context,
    # not a second operand, so the exact singular form lowers to one RENUMBER.
    # Source witness: PL 116-283 §1716(a)(1)(D).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'paragraph (7), as so redesignated, as paragraph (8); and</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.action == "redesignate"
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.RENUMBER
    assert str(instr.operation.target.leaf_label()) == "7"
    assert instr.operation.destination is not None
    assert str(instr.operation.destination.leaf_label()) == "8"


def test_singular_redesignation_bare_marker_does_not_drop_parent_context():
    # ``of subsection (a)`` scopes the paragraph below a child container.  A
    # section-level target cannot authorize dropping that context merely to
    # make the bare ``as so redesignated`` marker match.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'paragraph (7) of subsection (a), as so redesignated, as paragraph (8); '
        'and</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


def test_compound_redesignate_and_inserting_lowers_redesignate_prefix_only():
    # 'redesignating paragraphs (12) through (24) as paragraphs (14) through (26)
    # and by inserting after paragraph (3) the following new paragraph' — the
    # redesignate prefix lowers; the secondary insert/transferring/striking clause
    # is held out as a typed residual (RULE_REDESIGNATE_COMPOUND_HELD_OUT, §1.8).
    # Source witness: PL 109-59 §4141.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "paragraphs (12) through (24) as paragraphs (14) through (26) and by "
        "inserting after paragraph (3) the following new paragraph:"
        '<quotedContent><paragraph class="indentUp0"><num value="13">"(13) New."</num>'
        "</paragraph></quotedContent>."
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "redesignate"
    # The redesignate prefix lowered as a RENUMBER range.
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 13
    for op in ops:
        assert op.action is StructuralAction.RENUMBER
        assert op.witness_rule_id == RULE_REDESIGNATE_RANGE
        assert RULE_REDESIGNATE_COMPOUND_HELD_OUT in op.provenance_tags
    # The compound-held-out finding is emitted.
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_REDESIGNATE_COMPOUND_HELD_OUT


def test_insert_first_redesignate_compound_lowers_atomic_insert_and_renumbers():
    # Real-corpus shape: insert a new subsection after (d), then redesignate
    # (f)/(g) to (g)/(h) inside a parenthetical chapeau.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s16396">Section 16396 of title 42, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> after subsection '
        '(d) the following (and <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsections (f) and (g) as subsections (g) and (h), respectively):'
        '<quotedContent><subsection><num value="e">(e) Coordination.</num>'
        '<content>Text.</content></subsection></quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.action == "redesignate"
    assert instr.witness_rule_id == RULE_INSERT_REDESIGNATE_COMPOUND
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_INSERT_REDESIGNATE_COMPOUND
    insert = instr.operation
    assert insert is not None
    renumber_high, renumber_low = instr.extra_operations
    ops = (insert, renumber_high, renumber_low)
    assert len(ops) == 3
    assert insert.action is StructuralAction.INSERT
    assert insert.witness_rule_id == RULE_INSERT_NODE_AFTER
    assert insert.anchor == LegalAddress(
        path=(("title", "42"), ("section", "16396"), ("subsection", "d"))
    )
    assert insert.target == LegalAddress(
        path=(("title", "42"), ("section", "16396"), ("subsection", "e"))
    )
    assert renumber_high.target == LegalAddress(
        path=(("title", "42"), ("section", "16396"), ("subsection", "g"))
    )
    assert renumber_high.destination == LegalAddress(
        path=(("title", "42"), ("section", "16396"), ("subsection", "h"))
    )
    assert renumber_low.target == LegalAddress(
        path=(("title", "42"), ("section", "16396"), ("subsection", "f"))
    )
    assert renumber_low.destination == LegalAddress(
        path=(("title", "42"), ("section", "16396"), ("subsection", "g"))
    )
    assert all(
        RULE_INSERT_REDESIGNATE_COMPOUND in op.provenance_tags
        for op in ops
    )
    assert len({op.group_id for op in ops}) == 1


def test_insert_first_redesignate_compound_rejects_occupied_payload_label():
    # The payload cannot reuse the anchor label; without that identity proof the
    # whole compound remains residual rather than overwriting an occupied node.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s16396">Section 16396 of title 42, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> after subsection '
        '(d) the following (and <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsections (f) and (g) as subsections (g) and (h), respectively):'
        '<quotedContent><subsection><num value="d">(d) Wrong label.</num>'
        '<content>Text.</content></subsection></quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


def test_compound_redesignate_reinserts_vacated_subsection_as_atomic_pair():
    # A vacated source label can be immediately reinserted as a new sibling.
    # The source-owned compound lowers to one RENUMBER plus one INSERT; generic
    # paragraph-level compounds with a mismatched payload remain held out.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsection (b) as subsection (c) and inserting after subsection (a) the '
        'following new subsection (b): <quotedContent><subsection>'
        '<num value="b">“(b) New subsection.</num><content>New text.”</content>'
        '</subsection></quotedContent>.</content></section>'
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.witness_rule_id == RULE_REDESIGNATE_INSERT_COMPOUND
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_REDESIGNATE_INSERT_COMPOUND
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 2
    renumber, insert = ops
    assert renumber is not None and insert is not None
    assert renumber.action is StructuralAction.RENUMBER
    assert renumber.target.leaf_label() == "b"
    assert renumber.destination is not None
    assert renumber.destination.leaf_label() == "c"
    assert insert.action is StructuralAction.INSERT
    assert insert.anchor is not None
    assert insert.anchor.leaf_label() == "a"
    assert insert.target.leaf_label() == "b"
    assert insert.payload is not None
    assert insert.payload.text.startswith("(b)")
    assert renumber.group_id == insert.group_id
    assert RULE_REDESIGNATE_INSERT_COMPOUND in insert.provenance_tags


def test_nested_subunit_children_inherit_parent_target_for_add_at_end():
    # AIA §25 / 35 U.S.C. §2(b)(2): the parent chapeau names
    # Section 2(b)(2), then child paragraphs edit subparagraphs (E)/(F) and add
    # new subparagraph (G). The leaf "by adding at the end" has no own ref, so it
    # must inherit the parent target instead of becoming target_unresolved.
    body = (
        '<section identifier="/us/pl/112/29/s25"><num value="25">SEC. 25. </num>'
        "<chapeau>"
        '<ref href="/us/usc/t35/s2/b/2">Section 2(b)(2) of title 35, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        "as follows:</chapeau>"
        '<paragraph identifier="/us/pl/112/29/s25/1" role="instruction">'
        '<num value="1">(1) </num><content>in subparagraph (E), by '
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>and</quotedText>” after the semicolon;</content></paragraph>"
        '<paragraph identifier="/us/pl/112/29/s25/2" role="instruction">'
        '<num value="2">(2) </num><content>in subparagraph (F), by '
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>and</quotedText>” after the semicolon; and</content></paragraph>"
        '<paragraph identifier="/us/pl/112/29/s25/3" role="instruction">'
        '<num value="3">(3) </num><content>by '
        '<amendingAction type="insert">adding</amendingAction> at the end the following:'
        '<quotedContent><subparagraph><num value="G">“(G) </num>'
        '<content>may prioritize important applications notwithstanding section 41;”'
        "</content></subparagraph></quotedContent>.</content></paragraph>"
        "</section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="35")
    by_id = {instr.instruction_id: instr for instr in report.instructions}

    strike_e = by_id["/us/pl/112/29/s25/1"]
    assert strike_e.instruction_status == "accepted"
    assert str(strike_e.target_address) == "title:35/section:2/subsection:b/paragraph:2/subparagraph:E"

    insert_f = by_id["/us/pl/112/29/s25/2"]
    assert insert_f.instruction_status == "accepted"
    assert str(insert_f.target_address) == "title:35/section:2/subsection:b/paragraph:2/subparagraph:F"
    # The inserted conjunction is a fresh word after the terminal semicolon;
    # preserve the enacted ``; and`` boundary rather than collapsing it to
    # ``;and``.
    assert _patch(insert_f).replacement == "; and"

    add_g = by_id["/us/pl/112/29/s25/3"]
    assert add_g.instruction_status == "accepted"
    assert add_g.finding is None
    assert add_g.witness_rule_id == RULE_ADD_AT_END
    assert str(add_g.target_address) == "title:35/section:2/subsection:b/paragraph:2"
    assert add_g.operation is not None
    assert str(add_g.operation.target) == "title:35/section:2/subsection:b/paragraph:2"
    assert add_g.operation.payload is not None
    assert add_g.operation.payload.text.startswith("(G) may prioritize")


def test_inherited_parent_target_beats_outer_section_fallback_ref():
    # AIA §3(g)(7): SEC. 3 contains an earlier title 15 definition reference, then
    # a later nested "Section 202(c) of title 35 ... is amended" instruction. Leaf
    # clauses with no own ref must inherit the nearest title 35 parent, not the
    # outer section's first USC reference.
    body = (
        '<section identifier="/us/pl/112/29/s3"><num value="3">SEC. 3. </num>'
        "<heading>First Inventor To File.</heading>"
        "<subsection><num value=\"l\">(l) </num><content>"
        "the term has the meaning given under "
        '<ref href="/us/usc/t15/s632">section 3 of the Small Business Act '
        "(15 U.S.C. 632)</ref>.</content></subsection>"
        "<subsection><num value=\"g\">(g) </num><heading>Conforming Amendments.</heading>"
        '<paragraph identifier="/us/pl/112/29/s3/g/7" role="instruction">'
        '<num value="7">(7) </num><chapeau>'
        '<ref href="/us/usc/t35/s202/c">Section 202(c) of title 35, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction>—</chapeau>'
        "<subparagraph><num value=\"A\">(A) </num><chapeau>in paragraph (2)—</chapeau>"
        '<clause identifier="/us/pl/112/29/s3/g/7/A/i" role="instruction">'
        '<num value="i">(i) </num><content>by '
        '<amendingAction type="replace">striking</amendingAction> '
        "“<quotedText>publication, on sale, or public use,</quotedText>” and all "
        "that follows through “<quotedText>obtained in the United States</quotedText>” "
        'and inserting “<quotedText>the 1-year period referred to in section 102(b) '
        "would end before the end of that 2-year period</quotedText>”;</content>"
        "</clause></subparagraph></paragraph></subsection></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="35")
    instr = next(
        instr
        for instr in report.instructions
        if instr.instruction_id == "/us/pl/112/29/s3/g/7/A/i"
    )

    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert str(instr.target_address) == "title:35/section:202/subsection:c/paragraph:2"
    assert instr.operation is not None
    assert str(instr.operation.target) == "title:35/section:202/subsection:c/paragraph:2"


def test_compound_redesignate_and_transferring_lowers_redesignate_prefix_only():
    # 'redesignating subsections (c), (e), and (g) as subsections (e), (g), and (c),
    # respectively, and by transferring subsection (e) so as to appear after
    # subsection (d);' — the redesignate pairs lower; the transfer clause is held
    # out. Source witness: PL 108-136 §115.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "subsections (c), (e), and (g) as subsections (e), (g), and (c), "
        "respectively, and by transferring subsection (e), as so redesignated, "
        "so as to appear after subsection (d); and"
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "redesignate"
    # The redesignate prefix lowered as 3 RENUMBER pairs.
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 3
    for op in ops:
        assert op.action is StructuralAction.RENUMBER
        assert op.witness_rule_id == RULE_REDESIGNATE_PAIRS
        assert RULE_REDESIGNATE_COMPOUND_HELD_OUT in op.provenance_tags
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_REDESIGNATE_COMPOUND_HELD_OUT


def test_redesignate_with_as_added_by_provenance_still_lowers():
    # 'redesignating paragraph (8), as added by section 221(a) of BIPA, as
    # paragraph (9); and' — the provenance parenthetical is stripped (along with
    # its trailing comma) so the destination regex's ``) as`` operand shape
    # matches. Source witness: PL 108-173 §621.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "paragraph (8), as added by section 221(a) of BIPA (114 Stat. 2763A-486), "
        "as paragraph (9); and"
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "redesignate"
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.RENUMBER
    assert str(instr.operation.target.leaf_label()) == "8"
    assert instr.operation.destination is not None
    assert str(instr.operation.destination.leaf_label()) == "9"
    # The 'as added by' middleware is silently stripped (not a strip-trail finding
    # — it's provenance, not a structural transformation).
    assert instr.finding is None
    assert RULE_REDESIGNATE_ORDINAL_DROPPED not in instr.operation.provenance_tags


def test_redesignate_with_bare_added_by_public_law_lineage_is_typed():
    # PL 114-10 §101(b)(2)(B)(ii)(I) omits the comma before the provenance
    # phrase: paragraph (7) added by section ... of Public Law ... as paragraph
    # (8). The bounded source citation is normalized, but its recovery remains
    # a strict-rejectable witness.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s1395w-4/m">Subsection (m) of section '
        '1395w–4 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="redesignate">redesignating</amendingAction> '
        'paragraph (7) added by section 10327(a) of Public Law 111–148 as paragraph '
        '(8);</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.instruction_status == "accepted"
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.RENUMBER
    assert str(instr.operation.target.leaf_label()) == "7"
    assert instr.operation.destination is not None
    assert str(instr.operation.destination.leaf_label()) == "8"
    assert instr.witness_rule_id == us_amendatory.RULE_REDESIGNATE
    assert RULE_REDESIGNATE_BARE_ADDED_BY in instr.operation.provenance_tags
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_REDESIGNATE_BARE_ADDED_BY


def test_redesignate_bare_added_by_unrecognized_citation_stays_residual():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'paragraph (7) added by section 10327(a) of an Act as paragraph (8);'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


def test_redesignate_repeated_singular_kind_pairs_lower_in_source_order():
    # PL 114-10 §501(a)(2) repeats ``clause`` before the second source label,
    # while the destination uses the ordinary plural pair form. The typed pair
    # family admits only this equal-kind two-member shape.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s501">Section 501 of title 42, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'clause (x), as added by section 2(a)(1) of the Social Security Number '
        'Protection Act of 2010, and clause (xi) as clauses (xi) and (xii), '
        'respectively;</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.witness_rule_id == RULE_REDESIGNATE_PAIRS
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 2
    assert [(str(op.target.leaf_label()), str(op.destination.leaf_label())) for op in ops if op.destination] == [
        ("x", "xi"),
        ("xi", "xii"),
    ]


def test_redesignate_repeated_kind_pairs_refuse_mixed_kind_second_operand():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s501">Section 501 of title 42, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'clause (x) and paragraph (xi) as clauses (xi) and (xii), respectively;'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


def test_redesignate_repeated_kind_pairs_refuse_compound_tail():
    # The suffix-free operand parser must not authorize the first pair when a
    # second semantic action follows the source redesignation.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s501">Section 501 of title 42, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'clause (x) and clause (xi) as clauses (xi) and (xii), respectively; and '
        'by moving clause (xii) to immediately follow clause (x);</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_10_bare_added_by_redesignation_lowers():
    # Canonical witness: PL 114-10 §101(b)(2)(B)(ii)(I), 42 U.S.C.
    # §1395w-4(m)(7) -> (8).
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 10)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="42")
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s101/b/2/B/ii/I")
    )
    assert instr.instruction_status == "accepted"
    assert instr.operation is not None
    assert instr.witness_rule_id == us_amendatory.RULE_REDESIGNATE
    assert RULE_REDESIGNATE_BARE_ADDED_BY in instr.operation.provenance_tags
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_REDESIGNATE_BARE_ADDED_BY
    assert str(instr.operation.target) == "title:42/section:1395w–4/subsection:m/paragraph:7"
    assert instr.operation.destination is not None
    assert str(instr.operation.destination) == "title:42/section:1395w–4/subsection:m/paragraph:8"


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_10_repeated_singular_kind_pairs_lower():
    # Canonical witness: PL 114-10 §501(a)(2), 42 U.S.C. §5106a.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 10)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="42")
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s501/a/2")
    )
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.witness_rule_id == RULE_REDESIGNATE_PAIRS
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 2
    assert [(str(op.target.leaf_label()), str(op.destination.leaf_label())) for op in ops if op.destination] == [
        ("x", "xi"),
        ("xi", "xii"),
    ]


def test_redesignate_pairs_with_in_order_filler_lowers_normally():
    # 'redesignating paragraphs (2) and (3) in order as paragraphs (3) and (4); and'
    # — the 'in order' filler is stripped before the PAIRS regex matches.
    # Source witness: PL 108-136 §103.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "paragraphs (2) and (3) in order as paragraphs (3) and (4); and"
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "redesignate"
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 2
    for op in ops:
        assert op.action is StructuralAction.RENUMBER
        assert op.witness_rule_id == RULE_REDESIGNATE_PAIRS
    labels = sorted(
        (str(op.target.leaf_label()), str(op.destination.leaf_label() if op.destination else "")) for op in ops
    )
    assert labels == [("2", "3"), ("3", "4")]


def test_redesignate_pairs_accepts_comma_before_as():
    # Real-corpus shape: the source list closes with "(t), as" before the
    # destination list. The comma is punctuation between the two typed operand
    # lists, not an ownership boundary.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t20/s1091">Section 1091 of title 20, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "subsections (o), (p), (s), and (t), as subsections (n), (o), (q), and "
        "(r), respectively; and"
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="20").instructions[0]
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.witness_rule_id == RULE_REDESIGNATE_PAIRS
    ops = (instr.operation, *instr.extra_operations)
    assert [
        (str(op.target), str(op.destination))
        for op in ops
    ] == [
        ("title:20/section:1091/subsection:o", "title:20/section:1091/subsection:n"),
        ("title:20/section:1091/subsection:p", "title:20/section:1091/subsection:o"),
        ("title:20/section:1091/subsection:s", "title:20/section:1091/subsection:q"),
        ("title:20/section:1091/subsection:t", "title:20/section:1091/subsection:r"),
    ]


def test_redesignate_pairs_with_as_so_amended_parenthetical_lowers_normally():
    # 'redesignating paragraphs (2) and (3) (as so amended) as paragraphs (3) and (4);
    # and' — the '(as so amended)' parenthetical naming prior-amendment state is
    # stripped before the PAIRS regex matches.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "paragraphs (2) and (3) (as so amended) as paragraphs (3) and (4); and"
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "redesignate"
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 2
    for op in ops:
        assert op.witness_rule_id == RULE_REDESIGNATE_PAIRS


def test_redesignate_pairs_with_of_paragraph_intervening_lowers_normally():
    # 'redesignating clauses (i), (ii), and (iii) of paragraph (1) as
    # subparagraphs (A), (B), and (C), respectively' — the 'of paragraph (1)'
    # parent-context reference is stripped; the parent is encoded by the resolved
    # target. Source witness: PL 108-136 §2255.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "clauses (i), (ii), and (iii) of paragraph (1) as subparagraphs (A), "
        "(B), and (C), respectively."
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "redesignate"
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 3
    for op in ops:
        assert op.witness_rule_id == RULE_REDESIGNATE_PAIRS
    pairs = sorted(
        (str(op.target.leaf_label()), str(op.destination.leaf_label() if op.destination else "")) for op in ops
    )
    assert pairs == [("i", "A"), ("ii", "B"), ("iii", "C")]


def test_redesignate_pairs_with_bare_lineage_marker_keeps_explicit_parent_scope():
    # The source target is the enclosing section, while ``of paragraph (3)``
    # owns the operand parent.  The bare lineage marker blocks the generic pair
    # parser, so the contextual lane must carry paragraph (3) into every address.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'clauses (i) and (ii) of paragraph (3), as so redesignated, as '
        'subparagraphs (A) and (B), respectively.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert [
        (str(op.target), str(op.destination))
        for op in ops
    ] == [
        (
            "title:11/section:101/paragraph:3/clause:i",
            "title:11/section:101/paragraph:3/subparagraph:A",
        ),
        (
            "title:11/section:101/paragraph:3/clause:ii",
            "title:11/section:101/paragraph:3/subparagraph:B",
        ),
    ]
    assert all(
        RULE_REDESIGNATE_EXPLICIT_PARENT_CONTEXT in op.provenance_tags
        for op in ops
    )


def test_redesignate_range_with_explicit_parent_scope_keeps_roman_children_nested():
    # A range under one explicit parent is deterministic; the context lane
    # preserves paragraph (2) before the existing bounded roman→alpha mapper.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'clauses (i) through (iv) of paragraph (2), as so redesignated, as '
        'subparagraphs (A) through (D), respectively.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert [
        (str(op.target), str(op.destination))
        for op in ops
    ] == [
        (
            "title:11/section:101/paragraph:2/clause:iv",
            "title:11/section:101/paragraph:2/subparagraph:D",
        ),
        (
            "title:11/section:101/paragraph:2/clause:iii",
            "title:11/section:101/paragraph:2/subparagraph:C",
        ),
        (
            "title:11/section:101/paragraph:2/clause:ii",
            "title:11/section:101/paragraph:2/subparagraph:B",
        ),
        (
            "title:11/section:101/paragraph:2/clause:i",
            "title:11/section:101/paragraph:2/subparagraph:A",
        ),
    ]
    assert all(
        RULE_REDESIGNATE_EXPLICIT_PARENT_CONTEXT in op.provenance_tags
        for op in ops
    )


def test_redesignate_pairs_with_in_parent_scope_keeps_subsection_nested():
    # ``in subsection (a)`` is the location-word variant of the same explicit
    # singular parent family; the source target remains the enclosing section.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subparagraphs (A) and (B) in subsection (a) as paragraphs (1) and (2), '
        'respectively.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert [
        (str(op.target), str(op.destination))
        for op in ops
    ] == [
        (
            "title:11/section:101/subsection:a/subparagraph:A",
            "title:11/section:101/subsection:a/paragraph:1",
        ),
        (
            "title:11/section:101/subsection:a/subparagraph:B",
            "title:11/section:101/subsection:a/paragraph:2",
        ),
    ]
    assert all(
        RULE_REDESIGNATE_EXPLICIT_PARENT_CONTEXT in op.provenance_tags
        for op in ops
    )


def test_redesignate_multiple_parent_contexts_remains_unresolved():
    # A plural parent without the explicit ``(as so redesignated)`` pairwise
    # witness remains unresolved; the parser must not choose a cross-product or
    # infer parent alignment from list cardinality alone.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'clauses (i) and (ii) of paragraphs (1) and (2), as so redesignated, as '
        'subparagraphs (A) and (B), respectively.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


def test_redesignate_equal_lists_with_pairwise_parent_marker_lower():
    # The explicit parenthetical proves that clauses and parents are paired in
    # source order: clause (i) belongs to paragraph (1), and clause (ii) to
    # paragraph (2), with each destination nested under its own parent.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s3206">Section 3206 of title 10, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "clauses (i) and (ii) of paragraphs (1) and (2) (as so redesignated) as "
        "subparagraphs (A) and (B), respectively; and"
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert [
        (str(op.target), str(op.destination)) for op in ops
    ] == [
        (
            "title:10/section:3206/paragraph:1/clause:i",
            "title:10/section:3206/paragraph:1/subparagraph:A",
        ),
        (
            "title:10/section:3206/paragraph:2/clause:ii",
            "title:10/section:3206/paragraph:2/subparagraph:B",
        ),
    ]
    assert all(
        op.witness_rule_id == RULE_REDESIGNATE_PAIRED_PARENT_CONTEXT
        for op in ops
    )


def test_redesignate_pairwise_parent_marker_refuses_mismatched_lists():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s3206">Section 3206 of title 10, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "clauses (i) and (ii) of paragraphs (1) and (2) (as so redesignated) as "
        "subparagraphs (A), (B), and (C), respectively; and"
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


def test_redesignate_each_parent_expands_child_pairs_under_every_parent():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s4377/c">Section 4377(c) of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is '
        'amended</amendingAction> by '
        '<amendingAction type="redesignate">redesignating</amendingAction> '
        "subclauses (I) and (II) of each of subparagraphs (A) and (C) as clauses "
        "(i) and (ii), respectively;"
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert [
        (str(op.target), str(op.destination)) for op in ops
    ] == [
        (
            "title:10/section:4377/subsection:c/subparagraph:A/subclause:I",
            "title:10/section:4377/subsection:c/subparagraph:A/clause:i",
        ),
        (
            "title:10/section:4377/subsection:c/subparagraph:A/subclause:II",
            "title:10/section:4377/subsection:c/subparagraph:A/clause:ii",
        ),
        (
            "title:10/section:4377/subsection:c/subparagraph:C/subclause:I",
            "title:10/section:4377/subsection:c/subparagraph:C/clause:i",
        ),
        (
            "title:10/section:4377/subsection:c/subparagraph:C/subclause:II",
            "title:10/section:4377/subsection:c/subparagraph:C/clause:ii",
        ),
    ]
    assert all(
        op.witness_rule_id == RULE_REDESIGNATE_EACH_PARENT_CONTEXT for op in ops
    )


def test_redesignate_each_parent_refuses_mismatched_child_destination_lists():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s4377/c">Section 4377(c) of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is '
        'amended</amendingAction> by '
        '<amendingAction type="redesignate">redesignating</amendingAction> '
        "subclauses (I) and (II) of each of subparagraphs (A) and (C) as clauses "
        "(i), (ii), and (iii), respectively;"
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


def test_redesignate_operand_relating_descriptors_are_not_labels():
    # ``(relating to ...)`` parentheticals identify the source members but do
    # not alter the labels owned by the pair parser.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsections (k) (relating to limitations on subcontracting) and (l) '
        '(relating to definitions) as subsections (l) and (m), respectively.'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert [
        (str(op.target.leaf_label()), str(op.destination.leaf_label() if op.destination else ""))
        for op in ops
    ] == [("k", "l"), ("l", "m")]
    assert all(
        RULE_REDESIGNATE_OPERAND_DESCRIPTOR in op.provenance_tags
        for op in ops
    )


def test_redesignate_singular_relating_descriptor_lowers_to_renumber():
    # Real-corpus shape: a single source subsection carries a bounded
    # ``(relating to ...)`` descriptor plus an ``as added by`` lineage marker.
    # The descriptor identifies the source unit but is not a second operand.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s1395w-104">Section 1395w–104 of title 42, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsection (m) (relating to program integrity transparency measures), as '
        'added by section 6063(c) of the Substance Use-Disorder Prevention that '
        'Promotes Opioid Recovery and Treatment for Patients and Communities Act '
        '(Public Law 115–271), as subsection (n).'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.witness_rule_id == us_amendatory.RULE_REDESIGNATE
    assert str(instr.operation.target) == "title:42/section:1395w-104/subsection:m"
    assert str(instr.operation.destination) == "title:42/section:1395w-104/subsection:n"
    assert RULE_REDESIGNATE_OPERAND_DESCRIPTOR in instr.operation.provenance_tags


def test_redesignate_singular_following_descriptor_lowers_to_renumber():
    # PL 114-255 §2038(f)(1): the relative placement clause identifies which
    # subsection (h) is intended, but the explicit target path already owns its
    # legal address. Preserve the descriptor as provenance while lowering h→k.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s285t/h">Subsection (h) of section 285t '
        'of title 42, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="redesignate">redesignating</amendingAction> '
        'subsection (h), relating to interagency coordination, that follows '
        'subsection (j) as subsection (k); and</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.operation.witness_rule_id == us_amendatory.RULE_REDESIGNATE
    assert instr.operation.target == LegalAddress(
        path=(("title", "42"), ("section", "285t"), ("subsection", "h"))
    )
    assert instr.operation.destination == LegalAddress(
        path=(("title", "42"), ("section", "285t"), ("subsection", "k"))
    )
    assert RULE_REDESIGNATE_OPERAND_DESCRIPTOR in instr.operation.provenance_tags


def test_redesignate_unrecognized_following_descriptor_stays_residual():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s285t/h">Subsection (h) of section 285t '
        'of title 42, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="redesignate">redesignating</amendingAction> '
        'subsection (h), relating to interagency coordination, that is before '
        'subsection (j) as subsection (k); and</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_255_following_descriptor_redesignate_lowers():
    # Canonical witness: PL 114-255 §2038(f)(1), 42 U.S.C. §285t(h)→(k).
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 255)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="42")
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s2038/f/1")
    )
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.operation.destination is not None
    assert str(instr.operation.target) == "title:42/section:285t/subsection:h"
    assert str(instr.operation.destination) == "title:42/section:285t/subsection:k"
    assert RULE_REDESIGNATE_OPERAND_DESCRIPTOR in instr.operation.provenance_tags


def test_redesignate_unrecognized_parenthetical_descriptor_stays_residual():
    # Only the witnessed ``relating to`` descriptor family is normalized; a
    # nearby parenthetical with different semantics must not be erased to make
    # a pair parser succeed.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsections (k) (including limitations on subcontracting) and (l) '
        '(including definitions) as subsections (l) and (m), respectively.'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


def test_redesignate_range_with_adjusting_margins_suffix_lowers_normally():
    # 'redesignating subparagraphs (A) through (D) as clauses (a) through (d),
    # respectively, and adjusting the margins accordingly;' — the 'adjusting
    # the margins accordingly' formatting directive is stripped (parallel to
    # 'indenting appropriately'). The cross-kind ALPHA range (subparagraphs to
    # clauses) is enumerated by the existing single-letter alpha branch and
    # tagged RULE_REDESIGNATE_RANGE_CROSS_KIND because from_kind != to_kind.
    # Source witness: PL 109-59 §4141.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "subparagraphs (A) through (D) as clauses (a) through (d), respectively, "
        "and adjusting the margins accordingly;"
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "redesignate"
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 4
    for op in ops:
        assert op.witness_rule_id == RULE_REDESIGNATE_RANGE_CROSS_KIND


def test_redesignate_range_with_conforming_margins_suffix_lowers_normally():
    # PL 116-92 §§861/870 use ``conforming the margins accordingly`` for the
    # same presentation-only tail. The existing range parser owns the labels;
    # only the formatting suffix is discarded.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "subparagraphs (A) through (D) as clauses (a) through (d), respectively, "
        "and conforming the margins accordingly;"
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.action == "redesignate"
    assert instr.operation is not None
    assert instr.finding is None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 4
    assert all(op.witness_rule_id == RULE_REDESIGNATE_RANGE_CROSS_KIND for op in ops)

    parenthesized = body.replace(
        "and conforming the margins accordingly;",
        "(and conforming the margins accordingly); and",
    )
    parenthesized_instr = lower_plaw_amendatory(
        _synthetic_plaw(parenthesized)
    ).instructions[0]
    assert parenthesized_instr.operation is not None
    assert parenthesized_instr.finding is None
    assert len((parenthesized_instr.operation, *parenthesized_instr.extra_operations)) == 4


@pytest.mark.parametrize(
    "layout_tail",
    (
        "and moving those subparagraphs two ems to the right;",
        "and realigning those subparagraphs 4 ems from the left margin;",
        "and realigning those subparagraphs flush to the left margin.",
        "and moving such paragraphs, as so redesignated, 2 ems to the left.",
        "and by moving such subparagraphs, as so redesignated, 2 ems to the right;",
        "(and by moving the subclauses 2 ems to the right);",
        "and realigning the margins accordingly;",
        "and realigning the margin of each such subparagraph two ems to the left;",
        "and realigning the left margin of such paragraphs, as so redesignated, "
        "two ems to the left;",
    ),
)
def test_redesignate_terminal_layout_tail_lowers_normally(layout_tail: str):
    # Terminal em/margin directions are OLRC presentation instructions, not
    # label operands. They are stripped only after the pronoun-led named-unit
    # group, leaving the existing range/pair recognizers authoritative.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "paragraphs (1) through (4) as subparagraphs (A) through (D), respectively, "
        f"{layout_tail}"
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.instruction_status == us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 4
    assert all(op.witness_rule_id == RULE_REDESIGNATE_RANGE_CROSS_KIND for op in ops)


def test_redesignate_layout_normalizer_does_not_swallow_semantic_move_tail():
    # A specifically named unit followed by ``and inserting`` is a compound
    # semantic clause, not the terminal pronoun-led presentation directive.
    raw = (
        "by redesignating paragraphs (1) through (4) as subparagraphs (A) through "
        "(D), respectively, and realigning paragraph (2) 2 ems to the right and "
        "inserting the following new text"
    )
    assert us_amendatory._strip_indenting_suffix(raw) == raw
    by_semantic_raw = raw.replace(
        "and realigning paragraph (2)",
        "and by moving paragraph (2)",
    )
    assert us_amendatory._strip_indenting_suffix(by_semantic_raw) == by_semantic_raw
    conforming_raw = (
        "by redesignating paragraphs (1) through (4) as subparagraphs (A) through "
        "(D), respectively, and conforming the margins accordingly and inserting "
        "the following new text"
    )
    assert us_amendatory._strip_indenting_suffix(conforming_raw) == conforming_raw


def test_redesignate_layout_normalizer_keeps_realigning_margin_semantic_tail_visible():
    # The presentation-only normalizer owns a bare margins directive, not a
    # specifically named unit. A semantic move must remain intact for its own
    # parser/finding lane.
    semantic = (
        "by redesignating paragraphs (1) through (4) as subparagraphs (A) through "
        "(D), respectively, and realigning paragraph (2) 2 ems to the right"
    )
    assert us_amendatory._strip_indenting_suffix(semantic) == semantic


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_92_conforming_margins_redesignations_lower():
    # Canonical witnesses: PL 116-92 §§861(b)(2)(A)(iii) and 870(b)(1).
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 92)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="10")
    matches = [
        item
        for item in report.instructions
        if "conforming the margins accordingly" in item.raw_text
    ]
    assert len(matches) == 2
    for instr in matches:
        assert instr.operation is not None
        assert instr.witness_rule_id != us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID
        assert instr.finding is None or instr.finding.rule_id != us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_328_realigning_margin_redesignations_lower():
    # Canonical witnesses: PL 114-328 §§952(c)(4)(B)(ii) and
    # 1246(d)(1)(B)(i).
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 328)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="10")
    matches = [
        item
        for item in report.instructions
        if "realigning" in item.raw_text
        and (
            "left margin of such paragraphs" in item.raw_text
            or "margin of each such subparagraph" in item.raw_text
        )
    ]
    assert len(matches) == 2
    for instr in matches:
        assert instr.operation is not None
        assert instr.finding is None
        expected_rule = (
            RULE_REDESIGNATE_RANGE_CROSS_KIND
            if "left margin of such paragraphs" in instr.raw_text
            else us_amendatory.RULE_REDESIGNATE_RANGE_ROMAN
        )
        assert instr.witness_rule_id == expected_rule


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_328_destination_connector_comma_is_typed():
    # Canonical witness: PL 114-328 §922(c)(2)(A).
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 328)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="10")
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s922/c/2/A")
    )
    assert instr.instruction_status == "accepted"
    assert instr.operation is not None
    assert instr.witness_rule_id == RULE_REDESIGNATE_RANGE_COMMA
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_REDESIGNATE_RANGE_COMMA
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 6
    assert [str(op.target.leaf_label()) for op in ops] == list("kjihgf")
    assert [str(op.destination.leaf_label()) for op in ops if op.destination] == list("lkjihg")


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_255_realigning_margins_redesignation_lower():
    # Canonical witnesses: PL 114-255 §8001(b)(1) and (b)(2).
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 255)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="42")
    matches = [
        item
        for item in report.instructions
        if "realigning the margins accordingly" in item.raw_text
    ]
    assert len(matches) == 2
    for instr in matches:
        assert instr.operation is not None
        assert instr.finding is None
        assert instr.witness_rule_id == RULE_REDESIGNATE_RANGE_CROSS_KIND


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_92_s3506_comma_range_redesignation_lowers():
    # Canonical witness: PL 116-92 §3506(d)(2)(B). The comma before ``as`` is
    # presentation punctuation; the source still proves one contiguous range.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 92)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="46")
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s3506/d/2/B")
    )
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 10
    assert all(op.witness_rule_id == RULE_REDESIGNATE_RANGE for op in ops)


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_27_by_moving_lineage_tails_lower():
    # Canonical witnesses: PL 114-27 §§502(1)(A), 506(1), and 506(2). The
    # non-parenthesized ``and by moving such ..., as so redesignated`` tails are
    # presentation-only; the explicit cross-kind ranges remain typed RENUMBERs.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 27)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-27",
        enacted="2015-05-22",
        proof_title="19",
    )
    expected = {
        "/s502/1/A": (4, RULE_REDESIGNATE_RANGE_CROSS_KIND),
        "/s506/1": (2, RULE_REDESIGNATE_PAIRS),
        "/s506/2": (2, RULE_REDESIGNATE_PAIRS),
    }
    for suffix, (expected_count, expected_rule) in expected.items():
        instr = next(item for item in report.instructions if item.instruction_id.endswith(suffix))
        assert instr.instruction_status == us_amendatory.USInstructionStatus.ACCEPTED
        assert instr.finding is None
        assert instr.operation is not None
        ops = (instr.operation, *instr.extra_operations)
        assert len(ops) == expected_count
        assert all(op.witness_rule_id == expected_rule for op in ops)


def test_real_pl116_283_excerpt_lowers_redesignate_with_moving_tail():
    # Exact USLM excerpt from PL 116-283 §1206(a)(5)(B). The source's ``moving
    # such subparagraphs two ems`` tail is presentation-only; the four structural
    # cross-kind RENUMBERs remain source-authorized and auditable.
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s1206a5B.xml"),
        proof_title="10",
    )
    instr = next(
        i for i in report.instructions if i.instruction_id.endswith("/s1206/a/5/B")
    )
    assert instr.instruction_status == us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 4
    assert all(op.witness_rule_id == RULE_REDESIGNATE_RANGE_CROSS_KIND for op in ops)
    assert {str(op.target) for op in ops} == {
        "title:10/section:344/subsection:e/paragraph:1",
        "title:10/section:344/subsection:e/paragraph:2",
        "title:10/section:344/subsection:e/paragraph:3",
        "title:10/section:344/subsection:e/paragraph:4",
    }


def test_real_pl116_283_excerpt_lowers_redesignation_without_respectively_comma():
    # Exact USLM excerpt from PL 116-283 §8502(a)(2)(A). The source omits the
    # comma before ``respectively`` in an otherwise ordinary alpha range; the
    # list-order marker remains explicit and lowers to five RENUMBERs.
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s8502a2A.xml"),
        proof_title="33",
    )
    instr = next(
        i for i in report.instructions if i.instruction_id.endswith("/s8502/a/2/A")
    )
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id in {
        us_amendatory.NONPOSITIVE_CODE_PLACEMENT_NOT_WRITE_TARGET_RULE_ID,
        us_amendatory.TARGET_UNRESOLVED_FINDING_RULE_ID,
    }
    assert not any(
        op.target.path[:2] == (("title", "33"), ("section", "1902"))
        for op in report.operations()
    )


def test_real_pl116_283_excerpt_lowers_explicit_parent_redesignation_scope():
    # Exact USLM excerpt from PL 116-283 §1806(b)(3)(D).  The source target is
    # section 2302, but ``of paragraph (3)`` owns the child parent for both
    # redesignation pairs.
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s1806b3D.xml"),
        proof_title="10",
    )
    instr = next(
        i for i in report.instructions if i.instruction_id.endswith("/s1806/b/3/D")
    )
    assert instr.instruction_status == us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert [
        (str(op.target), str(op.destination))
        for op in ops
    ] == [
        (
            "title:10/section:2302/paragraph:3/clause:i",
            "title:10/section:2302/paragraph:3/subparagraph:A",
        ),
        (
            "title:10/section:2302/paragraph:3/clause:ii",
            "title:10/section:2302/paragraph:3/subparagraph:B",
        ),
    ]
    assert all(
        RULE_REDESIGNATE_EXPLICIT_PARENT_CONTEXT in op.provenance_tags
        for op in ops
    )


def test_real_pl116_283_excerpt_lowers_compound_redesignation_chain():
    # Exact USLM excerpt from PL 116-283 §1811(d)(4)(D)(iii)(II).  The second
    # pair list is nested under the first destination ``subparagraph (A)``;
    # both stages remain four source-faithful RENUMBER operations.
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s1811d4DiiiII.xml"),
        proof_title="10",
    )
    instr = next(
        i for i in report.instructions if i.instruction_id.endswith("/s1811/d/4/D/iii/II")
    )
    assert instr.instruction_status == us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 4
    assert [
        (str(op.target), str(op.destination)) for op in ops
    ] == [
        (
            "title:10/section:2304/paragraph:1/clause:i",
            "title:10/section:2304/paragraph:1/subparagraph:A",
        ),
        (
            "title:10/section:2304/paragraph:1/clause:ii",
            "title:10/section:2304/paragraph:1/subparagraph:B",
        ),
        (
            "title:10/section:2304/paragraph:1/subparagraph:A/subclause:I",
            "title:10/section:2304/paragraph:1/subparagraph:A/clause:i",
        ),
        (
            "title:10/section:2304/paragraph:1/subparagraph:A/subclause:II",
            "title:10/section:2304/paragraph:1/subparagraph:A/clause:ii",
        ),
    ]
    assert all(op.witness_rule_id == RULE_REDESIGNATE_COMPOUND_CHAIN for op in ops)


def test_pl110_406_excerpt_lowers_nested_redesignation_compound():
    # Exact source-language witness from PL 110-406 §7: the first operand is
    # written as ``subsection (b)(1)`` even though the resolved USC address is
    # subsection ``(b)`` / paragraph ``(1)``.  The second stage explicitly refers
    # to the newly named subsection, so its source children are rooted at the
    # first destination rather than guessed from the before-tree sibling order.
    body = (
        '<section identifier="/us/pl/110/406/s7"><num value="7">SEC. 7. </num>'
        '<chapeau><ref href="/us/usc/t11/s104">Section 104 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>—'
        '</chapeau><paragraph id="/us/pl/110/406/s7/p2"><num value="2">(2) </num>'
        '<content>by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsection (b)(1) as subsection (a) and subparagraphs (A) and (B) of that '
        'subsection as paragraphs (1) and (2), respectively;</content></paragraph>'
        '</section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.instruction_status == us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert [
        (str(op.target), str(op.destination)) for op in ops
    ] == [
        (
            "title:11/section:104/subsection:b/paragraph:1",
            "title:11/section:104/subsection:a",
        ),
        (
            "title:11/section:104/subsection:a/subparagraph:A",
            "title:11/section:104/subsection:a/paragraph:1",
        ),
        (
            "title:11/section:104/subsection:a/subparagraph:B",
            "title:11/section:104/subsection:a/paragraph:2",
        ),
    ]
    assert all(op.witness_rule_id == RULE_REDESIGNATE_NESTED_COMPOUND for op in ops)


def test_nested_redesignation_compound_requires_exact_inner_target_path():
    # Unequal child/destination lists are not broadened to a partial mapping.
    # The nested grammar remains a typed residual instead of silently moving a
    # sibling paragraph.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<chapeau><ref href="/us/usc/t11/s104/b/2">Section 104 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>—'
        '</chapeau><paragraph id="/us/pl/116/900/s1/p2"><num value="2">(2) </num>'
        '<content>by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsection (b)(1) as subsection (a) and subparagraphs (A) and (B) of that '
        'subsection as paragraphs (1), respectively;</content></paragraph>'
        '</section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.instruction_status == us_amendatory.USInstructionStatus.UNSUPPORTED


def test_pl110_406_excerpt_lowers_nested_redesignation_single_operands():
    # The same PL 110-406 chain also carries standalone nested operands.  Their
    # source labels are two levels deep, while each destination is the enclosing
    # subsection; both must remain typed RENUMBER operations rather than falling
    # into the generic unrecognized-redesignation residual.
    body = (
        '<section identifier="/us/pl/110/406/s7"><num value="7">SEC. 7. </num>'
        '<chapeau><ref href="/us/usc/t11/s104">Section 104 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>—'
        '</chapeau><paragraph id="/us/pl/110/406/s7/p3"><num value="3">(3) </num>'
        '<content>by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsection (b)(2) as subsection (b);</content></paragraph>'
        '<paragraph id="/us/pl/110/406/s7/p4"><num value="4">(4) </num>'
        '<content>by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsection (b)(3) as subsection (c);</content></paragraph>'
        '</section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instructions = {
        str(instruction.target_address): instruction
        for instruction in report.instructions
    }
    assert set(instructions) == {
        "title:11/section:104/subsection:b/paragraph:2",
        "title:11/section:104/subsection:b/paragraph:3",
    }
    operations = []
    for key in sorted(instructions):
        operation = instructions[key].operation
        assert operation is not None
        operations.append(operation)
    assert [
        (str(operation.target), str(operation.destination))
        for operation in operations
    ] == [
        (
            "title:11/section:104/subsection:b/paragraph:2",
            "title:11/section:104/subsection:b",
        ),
        (
            "title:11/section:104/subsection:b/paragraph:3",
            "title:11/section:104/subsection:c",
        ),
    ]
    assert all(
        instruction.instruction_status == us_amendatory.USInstructionStatus.ACCEPTED
        and instruction.finding is None
        and instruction.operation is not None
        and instruction.operation.witness_rule_id == RULE_REDESIGNATE_NESTED_COMPOUND
        for instruction in instructions.values()
    )


def test_real_pl116_283_excerpt_lowers_pairwise_parent_redesignation():
    # Exact USLM excerpt from PL 116-283 §1811(e)(4)(C).  The enacted
    # ``(as so redesignated)`` marker proves pairwise parent alignment.
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s1811e4C.xml"),
        proof_title="10",
    )
    instr = next(
        i for i in report.instructions if i.instruction_id.endswith("/s1811/e/4/C")
    )
    assert instr.instruction_status == us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert [
        (str(op.target), str(op.destination)) for op in ops
    ] == [
        (
            "title:10/section:3206/paragraph:1/clause:i",
            "title:10/section:3206/paragraph:1/subparagraph:A",
        ),
        (
            "title:10/section:3206/paragraph:2/clause:ii",
            "title:10/section:3206/paragraph:2/subparagraph:B",
        ),
    ]
    assert all(
        op.witness_rule_id == RULE_REDESIGNATE_PAIRED_PARENT_CONTEXT
        for op in ops
    )


@pytest.mark.parametrize(
    ("instruction_suffix", "parents"),
    (
        ("/s1850/k/6/B", ("A", "C")),
        ("/s1850/k/7/C", ("A", "B")),
    ),
)
def test_real_pl116_283_excerpt_lowers_each_parent_redesignation(
    instruction_suffix: str, parents: tuple[str, str]
):
    # Exact USLM excerpts from PL 116-283 §1850(k)(6)(B)/(7)(C).  ``each of``
    # authorizes the same child pair under every named parent.
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s1850k6B7C.xml"),
        proof_title="10",
    )
    instr = next(
        i for i in report.instructions if i.instruction_id.endswith(instruction_suffix)
    )
    assert instr.instruction_status == us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 4
    expected = [
        (
            f"title:10/section:4377/subsection:c/subparagraph:{parent}/subclause:{child}",
            f"title:10/section:4377/subsection:c/subparagraph:{parent}/clause:{destination}",
        )
        for parent in parents
        for child, destination in (("I", "i"), ("II", "ii"))
    ]
    assert [(str(op.target), str(op.destination)) for op in ops] == expected
    assert all(
        op.witness_rule_id == RULE_REDESIGNATE_EACH_PARENT_CONTEXT for op in ops
    )


def test_real_pl116_283_excerpt_lowers_operand_descriptor_redesignation():
    # Exact USLM excerpt from PL 116-283 §862(b)(1)(C).  The parenthetical
    # descriptions disambiguate subsections (k)/(l) but are not operands.
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s862b1C.xml"),
        proof_title="38",
    )
    instr = next(
        i for i in report.instructions if i.instruction_id.endswith("/s862/b/1/C")
    )
    assert instr.instruction_status == us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert [
        (str(op.target), str(op.destination))
        for op in ops
    ] == [
        ("title:38/section:8127/subsection:k", "title:38/section:8127/subsection:l"),
        ("title:38/section:8127/subsection:l", "title:38/section:8127/subsection:m"),
    ]
    assert all(
        RULE_REDESIGNATE_OPERAND_DESCRIPTOR in op.provenance_tags
        for op in ops
    )


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_260_singular_operand_descriptor_redesignation_lowers():
    # Real residual witness: PL 116-260 §6063(c) lineage annotation around
    # 42 U.S.C. §1395w–104 subsection (m) -> (n).
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 260)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-260",
        enacted="2020-12-27",
        proof_title="42",
    )
    instr = next(
        item
        for item in report.instructions
        if str(item.target_address) == "title:42/section:1395w–104"
        and item.action == "redesignate"
    )
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.witness_rule_id == us_amendatory.RULE_REDESIGNATE
    assert str(instr.operation.target) == "title:42/section:1395w–104/subsection:m"
    assert str(instr.operation.destination) == "title:42/section:1395w–104/subsection:n"
    assert RULE_REDESIGNATE_OPERAND_DESCRIPTOR in instr.operation.provenance_tags


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_260_digit_to_roman_redesignation_range_lowers():
    # Real residual witness: PL 116-260 §9001(B) maps paragraphs (1)-(4) of
    # 42 U.S.C. §16391(c) to clauses (i)-(iv), with a trailing formatting tail.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 260)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-260",
        enacted="2020-12-27",
        proof_title="42",
    )
    instr = next(
        item
        for item in report.instructions
        if str(item.target_address) == "title:42/section:16391/subsection:c"
        and item.action == "redesignate"
    )
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.witness_rule_id == RULE_REDESIGNATE_RANGE_CROSS_KIND
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 4
    assert [
        (str(op.target), str(op.destination))
        for op in ops
    ] == [
        (
            "title:42/section:16391/subsection:c/paragraph:4",
            "title:42/section:16391/subsection:c/clause:iv",
        ),
        (
            "title:42/section:16391/subsection:c/paragraph:3",
            "title:42/section:16391/subsection:c/clause:iii",
        ),
        (
            "title:42/section:16391/subsection:c/paragraph:2",
            "title:42/section:16391/subsection:c/clause:ii",
        ),
        (
            "title:42/section:16391/subsection:c/paragraph:1",
            "title:42/section:16391/subsection:c/clause:i",
        ),
    ]
    assert all(op.witness_rule_id == RULE_REDESIGNATE_RANGE_CROSS_KIND for op in ops)


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_260_comma_before_as_redesignation_lowers():
    # Real residual witness: PL 116-260's 20 U.S.C. 1091 redesignation uses a
    # comma between the source and destination operand lists.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 260)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-260",
        enacted="2020-12-27",
        proof_title="20",
    )
    instr = next(
        item
        for item in report.instructions
        if str(item.target_address) == "title:20/section:1091"
        and item.action == "redesignate"
    )
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.witness_rule_id == RULE_REDESIGNATE_PAIRS
    ops = (instr.operation, *instr.extra_operations)
    assert [
        (str(op.target), str(op.destination))
        for op in ops
    ] == [
        ("title:20/section:1091/subsection:o", "title:20/section:1091/subsection:n"),
        ("title:20/section:1091/subsection:p", "title:20/section:1091/subsection:o"),
        ("title:20/section:1091/subsection:s", "title:20/section:1091/subsection:q"),
        ("title:20/section:1091/subsection:t", "title:20/section:1091/subsection:r"),
    ]


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_260_insert_first_redesignate_compound_lowers():
    # Real residual witness: PL 116-260 §9004 inserts subsection (e) after
    # 42 U.S.C. §16396(d) and redesignates (f)/(g) to (g)/(h) in one chapeau.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 260)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-260",
        enacted="2020-12-27",
        proof_title="42",
    )
    instr = next(
        item
        for item in report.instructions
        if str(item.target_address) == "title:42/section:16396"
        and item.action == "redesignate"
    )
    assert instr.witness_rule_id == RULE_INSERT_REDESIGNATE_COMPOUND
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_INSERT_REDESIGNATE_COMPOUND
    insert = instr.operation
    assert insert is not None
    ops = (insert, *instr.extra_operations)
    assert len(ops) == 3
    assert str(ops[0].target) == "title:42/section:16396/subsection:e"
    assert str(ops[0].anchor) == "title:42/section:16396/subsection:d"
    assert str(ops[1].target) == "title:42/section:16396/subsection:g"
    assert str(ops[1].destination) == "title:42/section:16396/subsection:h"
    assert str(ops[2].target) == "title:42/section:16396/subsection:f"
    assert str(ops[2].destination) == "title:42/section:16396/subsection:g"
    assert all(
        RULE_INSERT_REDESIGNATE_COMPOUND in op.provenance_tags
        for op in ops
    )


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_260_typed_end_placement_families_lower():
    # Real PL 116-260 witnesses: §204(1)(B) adds a quoted block at the section
    # tail, §284(a)(1)(A) appends an inline sentence to clause (iii), §2005(4)
    # appends a typed paragraph to subsection (d), and §107(d)(3)(D) appends a
    # terminal period to paragraph (2).
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 260)
    finally:
        archive.close()
    assert blob is not None

    add_report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-260",
        enacted="2020-12-27",
        proof_title="15",
    )
    add = next(
        item
        for item in add_report.instructions
        if item.instruction_id.endswith("/dN/tII/stA/ch1/schI/s204/1/B")
    )
    assert add.action == "add_at_end"
    assert add.witness_rule_id == RULE_ADD_AT_END
    assert add.finding is None
    assert add.operation is not None
    assert str(add.operation.target) == "title:15/section:9024/subsection:c"

    inline_report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-260",
        enacted="2020-12-27",
        proof_title="26",
    )
    inline = next(
        item
        for item in inline_report.instructions
        if item.instruction_id.endswith("/dN/tII/stB/s284/a/1/A")
    )
    assert inline.action == "insert_after"
    assert inline.witness_rule_id == RULE_INSERT_AT_END_SUBUNIT
    assert inline.finding is None
    assert inline.operation is not None
    assert str(inline.operation.target).endswith("/subparagraph:d/clause:iii")
    assert inline.operation.anchor == inline.operation.target
    assert inline.operation.payload is not None
    assert inline.operation.payload.text.startswith("Under such terms")

    structured_report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-260",
        enacted="2020-12-27",
        proof_title="42",
    )
    structured = next(
        item
        for item in structured_report.instructions
        if item.instruction_id.endswith("/dZ/tII/s2005/4")
    )
    assert structured.action == "insert_after"
    assert structured.witness_rule_id == RULE_INSERT_AT_END_SUBUNIT
    assert structured.operation is not None
    assert str(structured.operation.target) == "title:42/section:16279/subsection:d"
    assert structured.operation.payload is not None
    assert structured.operation.payload.children
    assert structured.operation.payload.children[0].label == "4"

    punct_report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-260",
        enacted="2020-12-27",
        proof_title="15",
    )
    punct = next(
        item
        for item in punct_report.instructions
        if item.instruction_id.endswith("/dQ/tII/stB/s225/b/1")
    )
    assert punct.action == "strike_insert_end_punct"
    assert punct.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    assert punct.finding is None
    assert punct.operation is not None
    assert str(punct.operation.target) == "title:15/section:1064/paragraph:5"
    assert punct.operation.text_patch is not None
    assert punct.operation.text_patch.selector.match_text == ":"
    assert punct.operation.text_patch.replacement == "."

    add_punct_report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-260",
        enacted="2020-12-27",
        proof_title="49",
    )
    add_punct = next(
        item
        for item in add_punct_report.instructions
        if item.instruction_id.endswith("/dV/tI/s107/d/3/D")
    )
    assert add_punct.action == "add_at_end"
    assert add_punct.witness_rule_id == RULE_ADD_AT_END_PUNCT
    assert add_punct.finding is None
    assert add_punct.operation is not None
    assert str(add_punct.operation.target) == "title:49/section:44740/subsection:c/paragraph:2"
    assert add_punct.operation.text_patch is not None
    assert add_punct.operation.text_patch.kind is TextPatchKindEnum.APPEND
    assert add_punct.operation.text_patch.selector.match_text == "TEXT_END"
    assert add_punct.operation.text_patch.replacement == "."

    tail_report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-260",
        enacted="2020-12-27",
        proof_title="33",
    )
    tail_expectations = {
        "/dAA/tI/s115/a": "title:33/section:701b–11/subsection:a",
        "/dAA/tI/s161/a/1/B": "title:33/section:2231/subsection:a/paragraph:2",
    }
    for suffix, expected_target in tail_expectations.items():
        tail = next(
            item
            for item in tail_report.instructions
            if item.instruction_id.endswith(suffix)
        )
        assert tail.action == "strike_insert"
        assert tail.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT
        assert tail.finding is None
        assert tail.operation is not None
        assert str(tail.operation.target) == expected_target
        assert tail.operation.text_patch is not None
        assert tail.operation.text_patch.selector.end_match_text == "."
        assert tail.operation.text_patch.replacement

    heading_report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-260",
        enacted="2020-12-27",
        proof_title="42",
    )
    heading = next(
        item
        for item in heading_report.instructions
        if item.instruction_id.endswith("/dZ/tIII/stA/s3002/f/1/A")
    )
    assert heading.action == "strike_insert"
    assert heading.operation is None
    assert heading.finding is not None
    assert heading.finding.rule_id == HEADING_STRIKE_FINDING_RULE_ID

    dV_strikes = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-260",
        enacted="2020-12-27",
        proof_title="49",
    )
    chapter_item = next(
        item
        for item in dV_strikes.instructions
        if item.instruction_id.endswith("/dV/tI/s107/d/2/A")
    )
    assert chapter_item.operation is None
    assert chapter_item.finding is not None
    assert chapter_item.finding.rule_id == CHAPTER_ANALYSIS_STRIKE_FINDING_RULE_ID
    heading_period = next(
        item
        for item in dV_strikes.instructions
        if item.instruction_id.endswith("/dV/tI/s107/d/3/A")
    )
    assert heading_period.operation is None
    assert heading_period.finding is not None
    assert heading_period.finding.rule_id == HEADING_STRIKE_FINDING_RULE_ID

    sentence_strike = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-260",
        enacted="2020-12-27",
        proof_title="42",
    )
    numeric_sentence = next(
        item
        for item in sentence_strike.instructions
        if item.instruction_id.endswith("/dCC/tIII/s302/1/A/ii")
    )
    assert numeric_sentence.operation is None
    assert numeric_sentence.finding is not None
    assert numeric_sentence.finding.rule_id == SENTENCE_STRIKE_FINDING_RULE_ID

    # The same real PL 116-260 stream contains three previously generic
    # missing-operand residuals.  They now retain their source-owned family:
    # two sentence-relative insertions and one dashed section-anchor insert.
    sentence_insert_report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-260",
        enacted="2020-12-27",
        proof_title="42",
    )
    sentence_insert_expectations = {
        "/dCC/tI/stB/s122/a/3": SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID,
        "/dCC/tI/stB/s125/d/2": SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID,
        "/dBB/tI/s113/a": DASHED_SECTION_INSERT_FINDING_RULE_ID,
    }
    for suffix, expected_rule_id in sentence_insert_expectations.items():
        residual = next(
            item
            for item in sentence_insert_report.instructions
            if item.instruction_id.endswith(suffix)
        )
        assert residual.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
        assert residual.operation is None
        assert residual.finding is not None
        assert residual.finding.rule_id == expected_rule_id

    strike_tail_report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-260",
        enacted="2020-12-27",
        proof_title="15",
    )
    strike_tail = next(
        item
        for item in strike_tail_report.instructions
        if item.instruction_id.endswith("/dN/tIII/s329/a/1/C/i")
    )
    assert strike_tail.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert strike_tail.operation is None
    assert strike_tail.finding is not None
    assert strike_tail.finding.rule_id == STRIKE_AFTER_PUNCTUATION_TAIL_FINDING_RULE_ID


def test_real_pl116_283_excerpt_lowers_singular_redesignation_with_lineage_marker():
    # Exact USLM excerpt from PL 116-283 §1716(a)(1)(D). The Act paragraph
    # redesignation is not written onto 6 U.S.C. 659. The action family stays
    # redesignation; there is no Act-keyed tree to receive a RENUMBER.
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s1716a1D.xml"),
        proof_title="6",
    )
    instr = next(
        i for i in report.instructions if i.instruction_id.endswith("/s1716/a/1/D")
    )
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id in {
        us_amendatory.NONPOSITIVE_CODE_PLACEMENT_NOT_WRITE_TARGET_RULE_ID,
        us_amendatory.TARGET_UNRESOLVED_FINDING_RULE_ID,
    }
    assert not any(
        op.action is StructuralAction.RENUMBER
        and op.target.path[:2] == (("title", "6"), ("section", "659"))
        for op in report.operations()
    )


def test_real_pl116_283_heading_amendment_ignores_historical_redesignated_context():
    # Exact USLM excerpt from PL 116-283 §1836(c). ``redesignated`` describes
    # the section's prior lineage; the operative action is amend-to-read, not a
    # RENUMBER of section 3861.
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s1836c.xml"),
        proof_title="10",
    )
    instr = next(
        i for i in report.instructions if i.instruction_id.endswith("/s1836/c")
    )
    assert instr.action == "amend_to_read"
    # The heading payload is not a complete section body. Preserve the exact
    # section target and hold the heading-only surgery rather than erasing the
    # section's surviving body through a whole-node REPLACE.
    assert instr.instruction_status == us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.finding is not None
    assert instr.finding.rule_id == HEADING_REPLACE_FINDING_RULE_ID
    assert instr.operation is None
    assert str(instr.target_address) == "title:10/section:3861"


def test_historical_redesignated_context_does_not_hijack_add_at_end_family():
    # ``redesignated`` is a lineage qualifier; the typed ``add`` action owns
    # this instruction and must not be routed into the redesignation parser.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s4811">Section 4811 of title 10, United '
        'States Code</ref>, as transferred and redesignated by subsection (b), '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="add">adding</amendingAction> at the end the following '
        'new subsection:<quotedContent><subsection><num value="c">“(c) </num>'
        '<content>Guidance.</content></subsection></quotedContent>.</content>'
        '</section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.action == "add_at_end"
    assert instr.witness_rule_id == RULE_ADD_AT_END
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.INSERT


def test_redesignate_with_as_so_redesignated_by_provenance_lowers_normally():
    # 'redesignating paragraph (8), as so redesignated by section 221, as
    # paragraph (9)' — the 'as so redesignated by X' provenance parenthetical
    # (with 'so' intervening) is stripped (along with the trailing comma).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        "paragraph (8), as so redesignated by section 221, as paragraph (9); and"
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "redesignate"
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.RENUMBER
    assert str(instr.operation.target.leaf_label()) == "8"
    assert instr.operation.destination is not None
    assert str(instr.operation.destination.leaf_label()) == "9"
    assert instr.finding is None


def test_effective_date_scope_resolves_at_named_kind_and_marks_covered_ops_pending():
    # A section-level "Effective Date" paragraph naming "subsections (a) through (e)"
    # with a conditional trigger ("take effect on the date Administrator submits...")
    # should mark the covered amendatory leaves as pending, not immediate.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<heading>Title 11 amendment.</heading>'
        '<subsection identifier="/us/pl/116/900/s1/a" role="instruction">'
        '<num value="a">(a)</num><content><ref href="/us/usc/t11/s503/b">Section 503(b) '
        'of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="add">adding</amendingAction> at the end the following: '
        '<quotedContent><paragraph class="indentUp0"><num value="10">“(10) temporary."'
        '</num></paragraph></quotedContent>.</content></subsection>'
        '<subsection identifier="/us/pl/116/900/s1/f" role="instruction">'
        '<num value="f">(f)</num><heading>Effective Date.</heading>'
        '<paragraph identifier="/us/pl/116/900/s1/f/1" style="-uslm-lc:I658122">'
        '<num value="1">(1)</num><heading>Effective date.</heading>'
        '<chapeau>The amendments made by subsections (a) through (e) shall—</chapeau>'
        '<subparagraph identifier="/us/pl/116/900/s1/f/1/A">'
        '<num value="A">(A)</num><content>take effect on the date on which the '
        'Administrator submits a written determination that the requirements are met; and'
        '</content></subparagraph>'
        '<subparagraph identifier="/us/pl/116/900/s1/f/1/B">'
        '<num value="B">(B)</num><content>apply to cases commenced on or after that date.'
        '</content></subparagraph>'
        '</paragraph></subsection>'
        '</section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    ops = report.operations()
    assert len(ops) == 1
    op = ops[0]
    assert op.source is not None
    assert op.source.legal_status is PENDING_CONDITION_STATUS


def test_applicability_at_enactment_does_not_defer_amendatory_text() -> None:
    # PL 115-72 §1005's real shape: an ``Effective Date`` heading describes
    # which bankruptcy cases the amendment applies to, keyed to enactment, but
    # does not postpone the text change itself.  The parser must keep the op
    # commenced and emit the named source observation.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/a" role="instruction">'
        '<num value="a">(a)</num><content><ref href="/us/usc/t11/s503">Section 503 '
        'of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new</quotedText>”.</content></subsection>'
        '<subsection identifier="/us/pl/116/900/s1/b">'
        '<num value="b">(b)</num><heading>Effective Date.</heading>'
        '<content>The amendments made by this section shall apply to any case '
        'pending on the date of enactment of this Act and any case that commences '
        'on or after the date of enactment of this Act.</content></subsection>'
        '</section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    assert len(report.operations()) == 1
    op = report.operations()[0]
    assert op.source is not None
    assert op.source.effective == ""
    assert op.source.legal_status is not PENDING_CONDITION_STATUS
    assert APPLICABILITY_AT_ENACTMENT_RULE_ID in op.provenance_tags
    assert any(
        finding.rule_id == APPLICABILITY_AT_ENACTMENT_RULE_ID
        for finding in report.findings
    )


def test_future_applicability_without_enactment_witness_stays_pending() -> None:
    # A future application date is not the enactment rule.  Keep the old
    # conservative pending disposition until a typed date parser owns it.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/a" role="instruction">'
        '<num value="a">(a)</num><content><ref href="/us/usc/t11/s503">Section 503 '
        'of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new</quotedText>”.</content></subsection>'
        '<subsection identifier="/us/pl/116/900/s1/b">'
        '<num value="b">(b)</num><heading>Effective Date.</heading>'
        '<content>The amendments made by this section shall apply to cases '
        'commenced on or after January 1, 2027.</content></subsection>'
        '</section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    op = report.operations()[0]
    assert op.source is not None
    assert op.source.legal_status is PENDING_CONDITION_STATUS
    assert APPLICABILITY_AT_ENACTMENT_RULE_ID not in op.provenance_tags


def test_application_beginning_scope_parses_typed_commencement_date() -> None:
    # Some Public Laws use an ``Application`` sibling instead of an ``Effective
    # Date`` heading: the amendments themselves ``shall apply ... beginning on``
    # a fixed date.  This is a commencement scope, not a case-applicability
    # shortcut, and must reach the typed operation source metadata.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/a" role="instruction">'
        '<num value="a">(a)</num><content><ref href="/us/usc/t11/s503">Section 503 '
        'of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new</quotedText>”.</content></subsection>'
        '<subsection identifier="/us/pl/116/900/s1/b">'
        '<num value="b">(b)</num><heading>Application.</heading>'
        '<content>The amendments made by this section shall apply with respect '
        'to the provision of health care under this Act beginning on January 1, '
        '2027.</content></subsection>'
        '</section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    assert len(report.operations()) == 1
    op = report.operations()[0]
    assert op.source is not None
    assert op.source.effective == "2027-01-01"
    assert RULE_APPLICATION_BEGINNING_SCOPE in op.provenance_tags
    assert any(
        finding.rule_id == RULE_APPLICATION_BEGINNING_SCOPE
        for finding in report.findings
    )

    # A beginning-on clause owned by a neighboring subsection cannot leak onto
    # an amendment in subsection (a); the typed subsection scope remains local.
    neighboring_body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/a" role="instruction">'
        '<num value="a">(a)</num><content><ref href="/us/usc/t11/s504">Section 504 '
        'of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new</quotedText>”.</content></subsection>'
        '<subsection identifier="/us/pl/116/900/s1/b">'
        '<num value="b">(b)</num><heading>Application.</heading>'
        '<content>The amendments made by this subsection shall apply beginning '
        'on January 1, 2027.</content></subsection>'
        '</section>'
    )
    neighboring = lower_plaw_amendatory(_synthetic_plaw(neighboring_body))
    neighboring_op = neighboring.operations()[0]
    assert neighboring_op.source is not None
    assert neighboring_op.source.effective == ""
    assert RULE_APPLICATION_BEGINNING_SCOPE not in neighboring_op.provenance_tags


def test_local_effective_date_reference_stays_pending_with_typed_provenance():
    # A branch whose chapeau delegates commencement to a sibling subsection carries
    # a temporal condition, but this parser waist does not own the sibling-date
    # resolution. Preserve the condition as a pending operation instead of silently
    # treating it as enacted immediately.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/j">'
        '<num value="j">(j)</num>'
        '<paragraph identifier="/us/pl/116/900/s1/j/1">'
        '<num value="1">(1)</num>'
        '<chapeau>Effective on the effective date specified in subsection (a)(1)—</chapeau>'
        '<subparagraph identifier="/us/pl/116/900/s1/j/1/B" role="instruction">'
        '<num value="B">(B)</num><content><ref href="/us/usc/t10/s142">'
        'section 142 of such title</ref> is amended by '
        '<amendingAction type="delete">striking</amendingAction> subsection (c).'
        '</content></subparagraph></paragraph></subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    ops = report.operations()
    assert len(ops) == 1
    op = ops[0]
    assert op.source is not None
    assert op.source.effective == ""
    assert op.source.legal_status is PENDING_CONDITION_STATUS
    assert LOCAL_EFFECTIVE_DATE_REFERENCE_RULE_ID in op.provenance_tags


def test_effective_date_scope_does_not_leak_across_subsections_at_different_levels():
    # A temporal subparagraph under subsection (f)(1)(B) naming "subparagraph (A)" must
    # not mark an unrelated subsection (a) amendment as pending just because both have
    # a container whose lowercased label sorts within [a, a] (#83).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<heading>Leak test.</heading>'
        '<subsection identifier="/us/pl/116/900/s1/a" role="instruction">'
        '<num value="a">(a)</num><content><ref href="/us/usc/t11/s101">Section 101 '
        'of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> “<quotedText>old</quotedText>” '
        'and <amendingAction type="insert">inserting</amendingAction> “<quotedText>new</quotedText>”.'
        '</content></subsection>'
        '<subsection identifier="/us/pl/116/900/s1/f" role="instruction">'
        '<num value="f">(f)</num><heading>Effective Date.</heading>'
        '<paragraph identifier="/us/pl/116/900/s1/f/1" style="-uslm-lc:I658122">'
        '<num value="1">(1)</num><heading>Effective date.</heading>'
        '<subparagraph identifier="/us/pl/116/900/s1/f/1/A">'
        '<num value="A">(A)</num><content>Some technical note.</content></subparagraph>'
        '<subparagraph identifier="/us/pl/116/900/s1/f/1/B">'
        '<num value="B">(B)</num><content>The amendment made by subparagraph (A) shall '
        'take effect on the date that is 1 year after the date of enactment of this Act.'
        '</content></subparagraph>'
        '</paragraph></subsection>'
        '</section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    ops = report.operations()
    assert len(ops) == 1
    op = ops[0]
    assert op.target.path == (("title", "11"), ("section", "101"))
    assert op.source is not None
    assert op.source.legal_status is not PENDING_CONDITION_STATUS

    # SBRA-style conforming amendment: a parent paragraph names the target section
    # with an em-dash list terminator ("(4) in section 322—"), an intermediate
    # paragraph names the subsection, and the leaf carries the real edit. The dash
    # terminator must be recognised, the title inherited from the title-only
    # chapeau, and the intermediate anchor must refine to the sub-section.
    body = (
        '<section identifier="/us/pl/116/900/s4"><num value="4">SEC. 4. </num>'
        "<heading>Conforming amendments</heading>"
        '<subsection identifier="/us/pl/116/900/s4/a" role="instruction">'
        '<num value="a">(a)</num><heading>Title 11.</heading>'
        "<content>Title 11, United States Code, is amended—</content>"
        '<paragraph identifier="/us/pl/116/900/s4/a/4">'
        '<num value="4">(4)</num> in section 322—'
        '<paragraph identifier="/us/pl/116/900/s4/a/4/A">'
        '<num value="A">(A)</num> in subsection (a)—'
        '<subparagraph identifier="/us/pl/116/900/s4/a/4/A/i">'
        '<num value="i">(i)</num> by <amendingAction type="delete">striking</amendingAction>'
        " “<quotedText>old text</quotedText>”."
        "</subparagraph></paragraph></paragraph></subsection></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    accepted = [i for i in report.instructions if i.instruction_status == "accepted"]
    assert len(accepted) == 1, report
    instr = accepted[0]
    assert instr.target_address == LegalAddress(path=(("title", "11"), ("section", "322"), ("subsection", "a")))


def test_effective_as_of_after_enactment_resolves_and_is_witnessed():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/a" role="instruction">'
        '<num value="a">(a)</num><content><ref href="/us/usc/t10/s2282">Section '
        '2282 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>”.</content></subsection>'
        '<subsection identifier="/us/pl/116/900/s1/b">'
        '<num value="b">(b)</num><heading>Effective Date.</heading>'
        '<content>The amendments made by this section shall be effective as of '
        'the date that is 270 days after the date of the enactment of this Act.'
        '</content></subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    operations = report.operations()
    assert len(operations) == 1
    operation = operations[0]
    assert operation.source is not None
    assert operation.source.effective == "2020-09-27"
    assert RULE_EFFECTIVE_AS_OF_AFTER_ENACTMENT in operation.provenance_tags
    assert any(
        finding.rule_id == RULE_EFFECTIVE_AS_OF_AFTER_ENACTMENT
        for finding in report.findings
    )

    ordinary_spelling = body.replace("effective as of", "take effect on")
    ordinary = lower_plaw_amendatory(
        _synthetic_plaw(ordinary_spelling), proof_title="10"
    )
    ordinary_operation = ordinary.operations()[0]
    assert ordinary_operation.source is not None
    assert ordinary_operation.source.effective == "2020-09-27"
    assert RULE_EFFECTIVE_AS_OF_AFTER_ENACTMENT not in ordinary_operation.provenance_tags
    assert not any(
        finding.rule_id == RULE_EFFECTIVE_AS_OF_AFTER_ENACTMENT
        for finding in ordinary.findings
    )


def test_codification_body_join_uses_exact_underlying_public_law_range() -> None:
    source_body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/ch16">Chapter 16 of title 10, United States '
        "Code</ref>, as added by subsection (a)(3), "
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after section 349 '
        ', as transferred and redesignated by subsection (j), a new section 350 '
        "consisting of—(A) a heading as follows: “§ 350. Inter-European Air Forces "
        "Academy”; and (B) a text consisting of the text of subsections (a) through "
        "(f) of section 1268 of the Carl Levin Act (Public Law 113–291; 128 Stat. "
        '3585; 10 U.S.C. 9411 note).<quotedContent><section><num value="350">'
        '“§ 350. Inter-European Air Forces Academy”</num></section></quotedContent>'
        "</content></section>"
    )
    underlying_body = (
        '<section identifier="/us/pl/113/291/s1268"><num value="1268">SEC. 1268. '
        "</num>"
        '<subsection><num value="a">(a) </num><content>Alpha body.</content></subsection>'
        '<subsection><num value="b">(b) </num><content>Beta body.</content></subsection>'
        '<subsection><num value="c">(c) </num><content>Gamma body.</content></subsection>'
        '<subsection><num value="d">(d) </num><content>Delta body.</content></subsection>'
        '<subsection><num value="e">(e) </num><content>Epsilon body.</content></subsection>'
        '<subsection><num value="f">(f) </num><content>Zeta body.</content></subsection>'
        '<subsection><num value="g">(g) </num><content>Not copied.</content></subsection>'
        '</section>'
    )
    source = _synthetic_plaw(source_body)
    references = extract_codification_text_references(source)
    assert len(references) == 1
    reference = references[0]
    assert reference.source_instruction_id == "/us/pl/116/900/s1"
    assert reference.new_section == "350"
    assert reference.underlying_statute_id == "PL 113-291"
    assert (reference.first_subsection, reference.last_subsection) == ("a", "f")

    payload = build_codification_body_payload(
        reference,
        source_statute_id="PL 116-900",
        underlying_data=_synthetic_plaw(underlying_body),
    )
    assert payload is not None
    assert isinstance(payload, USCodificationBodyPayload)
    assert payload.payload_section == "350"
    assert [child.label for child in payload.payload.children[0].children] == [
        "a",
        "b",
        "c",
        "d",
        "e",
        "f",
    ]
    assert "Not copied." not in payload.payload.text

    report = lower_plaw_amendatory(
        source,
        statute_id="PL 116-900",
        proof_title="10",
        codification_body_payloads={reference.source_instruction_id: payload},
    )
    instruction = report.instructions[0]
    assert instruction.operation is not None
    assert instruction.witness_rule_id == RULE_INSERT_NODE_AFTER_CONSISTING
    operation = instruction.operation
    assert operation.payload is not None
    assert operation.payload.children[0].text == payload.payload.children[0].text
    assert RULE_CODIFICATION_TEXT_FROM_UNDERLYING_ACT in operation.provenance_tags
    assert instruction.finding is not None
    assert instruction.finding.rule_id == RULE_CODIFICATION_TEXT_FROM_UNDERLYING_ACT


def test_codification_body_join_without_exact_underlying_payload_stays_residual() -> None:
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/ch16">Chapter 16 of title 10, United States '
        "Code</ref> is amended by <amendingAction type=\"insert\">inserting"
        '</amendingAction> after section 349 a new section 350 consisting of—'
        '(A) a heading as follows: “§ 350. Inter-European Air Forces Academy”; and '
        '(B) a text consisting of the text of subsections (a) through (f) of section '
        '1268 of the Carl Levin Act (Public Law 113–291; 128 Stat. 3585).</content>'
        '</section>'
    )
    report = lower_plaw_amendatory(
        _synthetic_plaw(body),
        statute_id="PL 116-900",
        proof_title="10",
    )
    instruction = report.instructions[0]
    assert instruction.operation is None
    assert instruction.witness_rule_id == (
        CODIFICATION_TEXT_FROM_UNDERLYING_ACT_UNAVAILABLE_FINDING_RULE_ID
    )
    assert instruction.finding is not None
    assert instruction.finding.rule_id == (
        CODIFICATION_TEXT_FROM_UNDERLYING_ACT_UNAVAILABLE_FINDING_RULE_ID
    )


def test_section_level_effective_date_scope_handles_date_of_the_enactment():
    # A sibling "Effective Date" paragraph that names the whole section (`"this
    # section"`) rather than a subsection/paragraph range still attaches a concrete
    # future effective date to every amendatory leaf.  The drafting phrase "the date
    # of the enactment" has an optional extra "the" before "enactment".
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<heading>Amendment.</heading>"
        '<subsection identifier="/us/pl/116/900/s1/a" role="instruction">'
        '<num value="a">(a)</num>'
        '<content><ref href="/us/usc/t11/s503">Section 503 of title 11</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>”.</content></subsection>'
        '<subsection identifier="/us/pl/116/900/s1/b" role="instruction">'
        '<num value="b">(b)</num><heading>Effective Date.</heading>'
        '<content>The amendments made by this section shall take effect on the date '
        'that is 1 year after the date of the enactment of this Act.</content>'
        "</subsection></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    ops = report.operations()
    assert len(ops) == 1
    op = ops[0]
    assert op.source is not None
    assert op.source.effective == "2021-01-01"
    assert op.source.legal_status is not PENDING_CONDITION_STATUS
    assert LOCAL_EFFECTIVE_DATE_REFERENCE_RULE_ID not in op.provenance_tags


def test_subsection_local_effective_date_scope_covers_only_amendatory_descendants():
    """A ``this subsection`` date must defer its own subsection's amendments."""
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/d">'
        '<num value="d">(d)</num><heading>Defense Contract Audit Agency.</heading>'
        '<paragraph identifier="/us/pl/116/900/s1/d/1" role="instruction">'
        '<num value="1">(1)</num><content><ref href="/us/usc/t10/s2313a">'
        'Section 2313a of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old text</quotedText>”.</content></paragraph>'
        '<paragraph identifier="/us/pl/116/900/s1/d/2">'
        '<num value="2">(2)</num><heading>Effective date.</heading>'
        '<content>The amendments made by this subsection shall take effect on '
        'October 1, 2018.</content></paragraph>'
        '</subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    ops = report.operations()
    assert len(ops) == 1
    op = ops[0]
    assert op.source is not None
    assert op.source.effective == "2018-10-01"
    assert op.source.legal_status is not PENDING_CONDITION_STATUS
    assert RULE_SIBLING_SUBSECTION_EFFECTIVE_SCOPE in op.provenance_tags


def test_subsection_local_effective_date_scope_does_not_cross_subsections():
    """A subsection-local date cannot defer a neighboring subsection's amendment."""
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/a">'
        '<num value="a">(a)</num><content><ref href="/us/usc/t10/s2300">'
        'Section 2300 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old a</quotedText>”.</content></subsection>'
        '<subsection identifier="/us/pl/116/900/s1/d">'
        '<num value="d">(d)</num><heading>Effective date.</heading>'
        '<paragraph identifier="/us/pl/116/900/s1/d/1">'
        '<num value="1">(1)</num><content>The amendments made by this subsection '
        'shall take effect on October 1, 2018.</content></paragraph>'
        '</subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    op = report.operations()[0]
    assert op.target.path == (("title", "10"), ("section", "2300"))
    assert op.source is not None
    assert op.source.effective == ""
    assert RULE_SIBLING_SUBSECTION_EFFECTIVE_SCOPE not in op.provenance_tags


def test_section_level_effective_date_scope_does_not_cross_sections():
    # An "Effective Date" paragraph inside one PLAW section must not attach a future
    # effective date to amendatory leaves in a different section of the same law.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<heading>Immediate.</heading>"
        '<subsection identifier="/us/pl/116/900/s1/a" role="instruction">'
        '<num value="a">(a)</num>'
        '<content><ref href="/us/usc/t11/s503">Section 503 of title 11</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>now</quotedText>”.</content></subsection></section>'
        '<section identifier="/us/pl/116/900/s2"><num value="2">SEC. 2. </num>'
        "<heading>Deferred.</heading>"
        '<subsection identifier="/us/pl/116/900/s2/a" role="instruction">'
        '<num value="a">(a)</num>'
        '<content><ref href="/us/usc/t11/s506">Section 506 of title 11</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>later</quotedText>”.</content></subsection>'
        '<subsection identifier="/us/pl/116/900/s2/b" role="instruction">'
        '<num value="b">(b)</num><heading>Effective Date.</heading>'
        '<content>The amendments made by this section shall take effect on the date '
        'that is 1 year after the date of the enactment of this Act.</content>'
        "</subsection></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    ops = report.operations()
    assert len(ops) == 2
    by_section = {op.target.path[1][1]: op for op in ops}
    assert by_section["503"].source is not None
    assert by_section["503"].source.effective == ""
    assert by_section["506"].source is not None
    assert by_section["506"].source.effective == "2021-01-01"


def test_part_level_effective_date_scope_covers_only_the_enclosing_part():
    # PL 117-81 §539C is a non-amendatory sibling section inside Part 1.  Its
    # "amendments made by this part" declaration governs §533's §801 changes,
    # even though the amendatory section itself carries no effective-date chapeau.
    # A neighboring Part 2 amendment must not inherit the Part 1 scope.
    body = (
        '<part identifier="/us/pl/116/900/s1/pt1"><num value="1">PART 1—</num>'
        '<section identifier="/us/pl/116/900/s1/pt1/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s801">Section 801 of title 10</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>”.</content></section>'
        '<section identifier="/us/pl/116/900/s1/pt1/s2"><num value="2">SEC. 2. </num>'
        '<heading>Effective Date.</heading><content>The amendments made by this part '
        'shall take effect on the date that is two years after the date of the enactment '
        'of this Act.</content></section></part>'
        '<part identifier="/us/pl/116/900/s1/pt2"><num value="2">PART 2—</num>'
        '<section identifier="/us/pl/116/900/s1/pt2/s3"><num value="3">SEC. 3. </num>'
        '<content><ref href="/us/usc/t10/s802">Section 802 of title 10</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>”.</content></section></part>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    by_section = {op.target.path[1][1]: op for op in report.operations()}
    assert by_section["801"].source is not None
    assert by_section["801"].source.effective == "2022-01-01"
    assert by_section["802"].source is not None
    assert by_section["802"].source.effective == ""


def test_unknown_cardinal_effective_period_stays_pending():
    # The parser owns a closed cardinal vocabulary.  A source phrase outside it
    # remains a typed pending condition; it must not be guessed as an immediate
    # date merely because it resembles the supported drafting family.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s801">Section 801 of title 10</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>”.</content>'
        '<subsection identifier="/us/pl/116/900/s1/a"><num value="a">(a)</num>'
        '<heading>Effective Date.</heading><content>The amendments made by this '
        'section shall take effect on the date that is several years after the date '
        'of the enactment of this Act.</content></subsection></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    assert not report.operations()
    findings = [instruction.finding for instruction in report.instructions]
    assert any(
        finding is not None
        and "several years" in finding.raw_text
        for finding in findings
    )


def test_cardinal_sunset_period_is_parsed():
    text = (
        "Sunset: effective on the date that is one year after the date of "
        "the enactment of this Act."
    )
    assert us_amendatory._parse_sunset_expiry(text, "2024-01-01") == "2025-01-01"


def test_plaw_metadata_title_fallback_resolves_bare_section_target():
    # When the converter omits the sidenote classification ref and the instruction text
    # names only "Section 315(b)" (no "of title N"), the PLAW's own short-title
    # preamble supplies the title if it names exactly one USC title.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<heading>Extension.</heading>"
        '<content>Section 315(b) <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>September 30, 2016</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>September 30, 2017</quotedText>”.</content></section>'
    )
    report = lower_plaw_amendatory(
        _synthetic_plaw_with_title("To amend title 38, United States Code, ...", body)
    )
    ops = report.operations()
    assert len(ops) == 1
    op = ops[0]
    assert op.target.path == (
        ("title", "38"),
        ("section", "315"),
        ("subsection", "b"),
    )
    assert op.source is not None
    assert op.source.effective == ""
    assert TARGET_TITLE_FROM_PLAW_METADATA in op.provenance_tags


def test_classification_table_fallback_resolves_bare_section_target() -> None:
    # Guard-liveness for the OLRC PL-section -> USC lane: when a converter drops
    # both the USC href and title from a bare "Section N" head, the typed
    # ClassificationIndex may supply the target. The lowerer must preserve the
    # source lane in provenance rather than infer a title from a sibling.
    from lawvm.us_federal.classification_tables import (
        ClassificationEntry,
        ClassificationIndex,
    )

    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>Section 7 is amended by "
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>”.</content></section>'
    )
    classification = ClassificationIndex(
        [
            ClassificationEntry(
                pl_congress=116,
                pl_number=900,
                pl_section="1",
                usc_title=18,
                usc_section="777",
            )
        ]
    )
    report = lower_plaw_amendatory(
        _synthetic_plaw(body),
        statute_id="PL 116-900",
        proof_title="18",
        classification_index=classification,
    )
    instr = report.instructions[0]
    assert instr.instruction_status == "accepted"
    assert instr.target_address == LegalAddress(
        path=(("title", "18"), ("section", "777"))
    )
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.operation.target == instr.target_address
    assert "target_resolution:classification_table" in instr.operation.provenance_tags


def test_classification_table_nonpositive_landing_is_not_a_write() -> None:
    from lawvm.us_federal.classification_tables import (
        ClassificationEntry,
        ClassificationIndex,
    )

    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>Section 7 is amended by "
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>”.</content></section>'
    )
    classification = ClassificationIndex(
        [ClassificationEntry(116, 900, "1", 15, "777")]
    )
    report = lower_plaw_amendatory(
        _synthetic_plaw(body),
        statute_id="PL 116-900",
        proof_title="15",
        classification_index=classification,
    )
    instr = report.instructions[0]
    assert instr.target_address is None
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == (
        us_amendatory.NONPOSITIVE_CODE_PLACEMENT_NOT_WRITE_TARGET_RULE_ID
    )


def test_classification_table_ambiguity_stays_unresolved() -> None:
    # A conflicting OLRC row set is not a license for dict/list order to choose a
    # target. The resolver returns no address and the full lowerer keeps the
    # instruction as the existing typed target residual.
    from lawvm.us_federal.classification_tables import (
        ClassificationEntry,
        ClassificationIndex,
    )

    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>Section 7 is amended by "
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>”.</content></section>'
    )
    classification = ClassificationIndex(
        [
            ClassificationEntry(116, 900, "1", 15, "777"),
            ClassificationEntry(116, 900, "1", 15, "778"),
        ]
    )
    report = lower_plaw_amendatory(
        _synthetic_plaw(body),
        statute_id="PL 116-900",
        proof_title="15",
        classification_index=classification,
    )
    instr = report.instructions[0]
    assert instr.instruction_status == "unsupported"
    assert instr.target_address is None
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == TARGET_UNRESOLVED_FINDING_RULE_ID


def test_plaw_metadata_title_fallback_ignored_when_preamble_names_multiple_titles():
    # A PLAW that amends more than one title cannot safely supply a unique title.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<heading>Amendment.</heading>"
        '<content>Section 315(b) <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>”.</content></section>'
    )
    report = lower_plaw_amendatory(
        _synthetic_plaw_with_title(
            "To amend titles 11, 38, and 42, United States Code, ...", body
        )
    )
    assert report.operations() == ()
    assert any(
        instr.finding is not None
        and instr.finding.rule_id == TARGET_UNRESOLVED_FINDING_RULE_ID
        for instr in report.instructions
    )


def test_plaw_metadata_title_fallback_does_not_override_explicit_title():
    # An explicit "of title 11" must win over a PLAW preamble that names title 38.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<heading>Amendment.</heading>"
        '<content>Section 503(b) of title 11 <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>”.</content></section>'
    )
    report = lower_plaw_amendatory(
        _synthetic_plaw_with_title("To amend title 38, United States Code, ...", body)
    )
    ops = report.operations()
    assert len(ops) == 1
    assert ops[0].target.path[:2] == (("title", "11"), ("section", "503"))
    assert TARGET_TITLE_FROM_PLAW_METADATA not in ops[0].provenance_tags


def test_lower_plaw_amendatory_propagates_xml_parse_error_not_silent_title_scope_fallback():
    # AGENTS.md §1.10 guard-liveness: a Public Law whose USLM body is malformed XML
    # MUST surface the parse failure loudly, not silently default the
    # metadata-title fallback to "" and proceed with a bogus OP set.
    # _plaw_usc_title_scope previously trapped ET.ParseError and returned "",
    # dead code (lower_plaw_amendatory's own ET.fromstring already raised before
    # the helper was reached).  The refactor passes the already-parsed root so the
    # catch path is gone; this test drives a known-violating input through the
    # FULL production entry point and asserts the ParseError propagates rather
    # than be swallowed into a silent "" metadata scope.
    malformed = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<uslm xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        b"<congress>116</congress><docNumber>999</docNumber>"
        b"<approvedDate>2024-01-01</approvedDate></meta>"
        b'<main><section identifier="/us/pl/116/999/s1"><num value="1">SEC. 1. </num>'
        b'<content>Section 315(b) '
        b'<amendingAction type="amend">is amended</amendingAction> by '
        b'<amendingAction type="delete">striking</amendingAction> '
        # Unterminated quotedText + missing </content></section></main></uslm>:
        # ET.fromstring raises ParseError; lower_plaw_amendatory must NOT have a
        # silent fallback that yields an empty metadata-title scope and proceeds.
        b'"old".'
    )
    with pytest.raises(ET.ParseError):
        lower_plaw_amendatory(malformed, statute_id="PL 116-999", enacted="2024-01-01")




def test_plaw_metadata_title_fallback_withheld_when_law_names_another_title():
    # A PLAW that amends more than one title is unsafe for preamble-based title
    # inference. The explicit "of title 5" reference here means the bare
    # "Section 315(b)" in the same law must NOT be silently hijacked onto the
    # preamble's title 38; it stays unresolved and the law-level conflict is
    # recorded.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content>Section 7703(d)(2) of title 5 <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>”.</content></section>'
        '<section identifier="/us/pl/116/900/s2"><num value="2">SEC. 2. </num>'
        '<content>Section 315(b) <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>”.</content></section>'
    )
    report = lower_plaw_amendatory(
        _synthetic_plaw_with_title("To amend title 38, United States Code, ...", body)
    )
    # The explicit title-5 instruction resolves; the bare section target does not.
    assert any(
        instr.target_address is not None
        and instr.target_address.path[0] == ("title", "5")
        for instr in report.instructions
    )
    bare = next(
        instr
        for instr in report.instructions
        if "Section 315(b)" in instr.raw_text
    )
    assert bare.target_address is None
    assert any(
        f.rule_id == PLAW_METADATA_SCOPE_CONFLICT_RULE_ID for f in report.findings
    )


def test_sibling_anchors_do_not_leak_into_ancestor_target_resolution():
    # When resolving an intermediate ancestor's own section, sibling units must not
    # donate their <ref> or prose targets to that ancestor. Without sibling exclusion
    # the first <ref> encountered in document order (the sibling's /us/usc/t11/s521)
    # would hijack the parent scope onto section 521.
    body = (
        '<section identifier="/us/pl/116/900/s4"><num value="4">SEC. 4. </num>'
        "<heading>Conforming amendments</heading>"
        '<subsection identifier="/us/pl/116/900/s4/a" role="instruction">'
        '<num value="a">(a)</num><heading>Title 11.</heading>'
        "<content>Title 11, United States Code, is amended—</content>"
        '<paragraph identifier="/us/pl/116/900/s4/a/4">'
        '<num value="4">(4)</num> in section 322—'
        '<paragraph identifier="/us/pl/116/900/s4/a/4/A">'
        '<num value="A">(A)</num> in subsection (a)—'
        '<subparagraph identifier="/us/pl/116/900/s4/a/4/A/i">'
        '<num value="i">(i)</num> by <amendingAction type="delete">striking</amendingAction>'
        " “<quotedText>A</quotedText>”."
        "</subparagraph></paragraph>"
        '<paragraph identifier="/us/pl/116/900/s4/a/4/B">'
        '<num value="B">(B)</num> in subsection (b), '
        '<ref href="/us/usc/t11/s521">section 521 of title 11</ref>, '
        'by <amendingAction type="delete">striking</amendingAction>'
        " “<quotedText>B</quotedText>”."
        "</paragraph></paragraph></subsection></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    accepted = [i for i in report.instructions if i.instruction_status == "accepted"]
    # The leaf under (A) must target section 322(a), not be hijacked by sibling (B)'s ref.
    instr_a = next(i for i in accepted if i.instruction_id.endswith("/4/A/i"))
    assert instr_a.target_address == LegalAddress(path=(("title", "11"), ("section", "322"), ("subsection", "a")))
    # Sibling (B) carries its own absolute <ref> to section 521; without the
    # sibling-leak fix its <ref> would steal paragraph (4)'s scope for leaf A.
    instr_b = next(i for i in accepted if i.instruction_id.endswith("/4/B"))
    assert instr_b.target_address == LegalAddress(path=(("title", "11"), ("section", "521")))


# ---------------------------------------------------------------------------
# Real positive-title recovery over the canonical archive (archive-gated, no network)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_title28_pl115_141_title_only_inheritance_reaches_agreement() -> None:
    # End-to-end recovery (28:1871, 2016->2018, PL 115-141): the section chapeau
    # amends a whole title with no section of its own, and the leaf names its section
    # in relative prose ("in section 1871(b), … by striking '$40' and inserting
    # '$50'"). The bare title threaded from the chapeau lets the leaf resolve to
    # 28:1871(b) and the strike/insert materializes in AGREEMENT with the published
    # Code — a section that was a missing_source target-resolution gap before the
    # title-only inheritance. Confirms the recovered op reaches a genuine agreement
    # (not just that it lowers).
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=28,
            before_year=2016,
            after_year=2018,
            plaw_locators={"PL 115-141": plaw_locator(115, 141)},
        )
    finally:
        archive.close()

    assert "28:1871" in report.oracle_changed_sections
    assert "28:1871" in report.claimed_sections
    row = next(r for r in report.rows if r.section_key == "28:1871")
    assert row.row_status == "agree"
    # The target resolver now retains the typed paragraph leaf rather than
    # widening the source's subsection patch to its parent.
    assert row.target_address == "title:28/section:1871/subsection:b/paragraph:1"
    assert row.match_text == "$40"
    assert row.replacement == "$50"
    assert report.effect_execution_authorization is False


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl117_263_section553_preserves_explicit_subunit_scope() -> None:
    # Real-corpus witness: PL 117-263 §553 repeats the same source-language
    # family for 10 U.S.C. §§7448, 8459, and 9448.  Before this parser, each
    # singular ``Subsection (X)``/``Paragraph (5) of subsection (a)`` edit was
    # lowered at whole-section scope, causing payload replacement and sibling
    # loss during the Title 10 2020→2022 replay.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 117, 263)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, statute_id="PL 117-263", proof_title="10")
    expected = {
        "/us/pl/117/263/dA/tV/stF/s553/a/1": "title:10/section:7448/subsection:a/paragraph:5",
        "/us/pl/117/263/dA/tV/stF/s553/a/2": "title:10/section:7448/subsection:b",
        "/us/pl/117/263/dA/tV/stF/s553/a/3/A": "title:10/section:7448/subsection:c",
        "/us/pl/117/263/dA/tV/stF/s553/a/4/A": "title:10/section:7448/subsection:d",
        "/us/pl/117/263/dA/tV/stF/s553/a/5": "title:10/section:7448/subsection:f",
        "/us/pl/117/263/dA/tV/stF/s553/b/1": "title:10/section:8459/subsection:a/paragraph:5",
        "/us/pl/117/263/dA/tV/stF/s553/c/1": "title:10/section:9448/subsection:a/paragraph:5",
    }
    by_id = {i.instruction_id: i for i in report.instructions}
    for instruction_id, target in expected.items():
        instr = by_id[instruction_id]
        assert str(instr.target_address) == target
        ops = ((instr.operation,) if instr.operation is not None else ()) + instr.extra_operations
        assert ops
        assert all(RULE_EXPLICIT_SUBUNIT_SCOPE in op.provenance_tags for op in ops)


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl117_103_section605_preserves_nonpositive_subsection_scope() -> None:
    # Real-corpus witness: PL 117-103 §605(a)(1) says ``by amending subsection
    # (b) to read as follows`` for 42 U.S.C. §11302.  Title 42 takes the
    # non-positive Act-section routing lane; the child operand must survive that
    # routing and prevent a whole-section replacement from erasing siblings.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 117, 103)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, statute_id="PL 117-103", proof_title="42")
    instruction = next(
        item for item in report.instructions if item.instruction_id.endswith("/s605/a/1")
    )
    expected = LegalAddress(
        path=(
            ("title", "42"),
            ("section", "11302"),
            ("subsection", "b"),
        )
    )
    assert instruction.target_address == expected
    assert instruction.operation is not None
    assert instruction.operation.action is StructuralAction.REPLACE
    assert instruction.operation.target == expected
    assert RULE_EXPLICIT_SUBUNIT_SCOPE in instruction.operation.provenance_tags


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl117_263_insert_after_subsection_carries_new_sibling_target() -> None:
    # Real-corpus witness: PL 117-263 §545(a)(3) inserts new subsection (c) after
    # subsection (b) of the newly created 10 U.S.C. §1044f.  The placement anchor
    # is subsection (b), but the mutation target is the new sibling (c).  Keeping
    # the target at the host section caused this op to collide with the section
    # insert from PL 117-81 §532(a), silently composing two unrelated nodes at the
    # same section scope.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 117, 263)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, statute_id="PL 117-263", proof_title="10")
    instruction = next(
        item for item in report.instructions if item.instruction_id.endswith("/s545/a/3")
    )
    assert instruction.operation is not None
    op = instruction.operation
    assert op.anchor == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "1044f"),
            ("subsection", "b"),
        )
    )
    assert op.target == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "1044f"),
            ("subsection", "c"),
        )
    )
    assert RULE_INSERT_NODE_EXPLICIT_SUBUNIT_SCOPE in op.provenance_tags


def test_precise_text_strike_with_subsection_letter_d_keeps_full_path():
    # A precise text strike on a subsection whose single-letter label is also a Roman
    # numeral (e.g., 11 U.S.C. §522(d): ``d``) used to degrade to a whole-section match
    # because the ambiguity heuristic treated the label as a clause. The labels c/d/m
    # are ordinary USC subsection labels despite being Roman numerals; the strike must
    # keep the full subsection path so it applies to the right node.
    body = (
        '<section identifier="/us/pl/116/900/s4" role="instruction">'
        "<num>4.</num>"
        "<content>"
        '<ref href="/us/usc/t11/s522/d">Section 522(d) of title 11, '
        "United States Code</ref>, "
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>; and</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>;</quotedText>”."
        "</content>"
        "</section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    accepted = [i for i in report.instructions if i.instruction_status == "accepted"]
    assert len(accepted) == 1
    instr = accepted[0]
    assert instr.target_address == LegalAddress(path=(("title", "11"), ("section", "522"), ("subsection", "d")))
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == instr.target_address
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "; and"
    assert op.text_patch.replacement == ";"


# ---------------------------------------------------------------------------
# Terminal punctuation + structural-strike families (typed lowering / findings)
# ---------------------------------------------------------------------------


def _accepted_instr(report):
    accepted = [i for i in report.instructions if i.instruction_status == "accepted"]
    assert len(accepted) == 1
    return accepted[0]


def test_contextual_strike_insert_binds_selector_to_quoted_after_anchor():
    # PL 117-81 §1045(1) / 18 U.S.C. §1385: the first quoted operand is the
    # struck "or", the second is its explicit "Army" context, and the third
    # is the replacement phrase. The context must stay in the selector; using
    # only the first operand previously lowered this as "or" -> "Army".
    body = (
        '<section identifier="/us/pl/117/81/dA/tX/stE/s1045/a/1" role="instruction">'
        "<num>(1)</num><content>"
        '<ref href="/us/usc/t18/s1385">Section 1385 of title 18, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>or</quotedText>” after “<quotedText>Army</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>, the Navy, the Marine Corps,</quotedText>”."
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="18")
    )
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_CONTEXTUAL
    op = instr.operation
    assert op is not None
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "Army or"
    assert op.text_patch.replacement == "Army, the Navy, the Marine Corps,"
    assert RULE_STRIKE_INSERT_CONTEXTUAL in op.provenance_tags


def test_contextual_strike_binds_pure_strike_to_typed_before_anchor():
    """A pure ``strike X before Y`` keeps the context in its typed selector."""

    body = (
        '<section identifier="/us/pl/116/900/s1"><num>1.</num><content>'
        '<ref href="/us/usc/t99/s80">Section 80 of title 99, United States Code</ref>, '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>Regular</quotedText>” before '
        '“<quotedText>Space Force</quotedText>” each place it appears.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="99")
    )
    assert instr.witness_rule_id == RULE_STRIKE_CONTEXTUAL
    assert instr.operation is not None
    patch = instr.operation.text_patch
    assert patch is not None
    assert patch.selector.match_text == "Regular Space Force"
    assert patch.selector.occurrence == -1
    assert patch.replacement == "Space Force"
    assert RULE_STRIKE_CONTEXTUAL in instr.operation.provenance_tags


def test_contextual_strike_operand_mismatch_stays_typed_residual():
    """An extra quoted operand cannot fall through to a bare-token strike."""

    body = (
        '<section identifier="/us/pl/116/900/s1"><num>1.</num><content>'
        '<ref href="/us/usc/t99/s80">Section 80 of title 99, United States Code</ref>, '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>Regular</quotedText>” before '
        '“<quotedText>Space Force</quotedText>” and '
        '“<quotedText>unrelated</quotedText>”.'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="99")
    instr = report.instructions[0]
    assert instr.instruction_status == "unsupported"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == CONTEXTUAL_STRIKE_UNPARSED_FINDING_RULE_ID


def test_contextual_strike_insert_before_anchor_replaces_boundary_in_place():
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num><content>'
        '<ref href="/us/usc/t18/s1385">Section 1385 of title 18, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>old</quotedText>” before “<quotedText>anchor</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>new</quotedText>”."
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="18")
    )
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_CONTEXTUAL
    assert instr.operation is not None
    assert instr.operation.text_patch is not None
    assert instr.operation.text_patch.selector.match_text == "old anchor"
    assert instr.operation.text_patch.replacement == "new anchor"


def test_contextual_strike_insert_surface_mismatch_stays_in_generic_family():
    # A nearby shape with "after" attached to the INSERT clause is an ordinary
    # two-operand strike/insert, not the contextual boundary grammar. It must keep
    # the incumbent family and never widen the selector to a guessed context.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num><content>'
        '<ref href="/us/usc/t18/s1385">Section 1385 of title 18, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>or</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>and</quotedText>” after “<quotedText>Army</quotedText>”."
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="18")
    )
    assert instr.witness_rule_id == RULE_STRIKE_INSERT
    assert instr.operation is not None
    assert instr.operation.text_patch is not None
    assert instr.operation.text_patch.selector.match_text == "or"
    assert instr.operation.text_patch.replacement == "and"


def test_contextual_strike_insert_operand_mismatch_is_not_generic_fallback():
    # If the surface grammar matches but extraction carries an extra quoted
    # operand, the candidate is held as a named residual rather than silently
    # dropping the extra source unit and emitting a corrupt two-operand patch.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num><content>'
        '<ref href="/us/usc/t18/s1385">Section 1385 of title 18, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>or</quotedText>” after “<quotedText>Army</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>, the Navy, the Marine Corps,</quotedText>” and “"
        "<quotedText>unrelated</quotedText>”."
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="18")
    instr = report.instructions[0]
    assert instr.instruction_status == "unsupported"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == CONTEXTUAL_STRIKE_INSERT_UNPARSED_FINDING_RULE_ID


def test_strike_period_at_the_end_and_insert_quoted_end_punct_with_list_conjunction():
    # Nested-list leaves end with "; and" — punctuation regex must consume it.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the period at the end '
        'and <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>; and</quotedText>", and'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence == -1
    assert patch.replacement == "; and"


def test_strike_period_at_the_end_and_insert_quoted_end_punct():
    # Pattern A: "striking the period at the end and inserting '; and'".
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the period at the end '
        'and <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>; and</quotedText>".'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "strike_insert_end_punct"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence == -1
    assert patch.replacement == "; and"


def test_strike_period_insert_bare_colon_connector_lowers():
    # PL 116-94 §406(1) uses ``striking the period and inserting: “…”`` without
    # the optional ``the following`` connector. The colon is presentation syntax;
    # the terminal-period selector and quoted replacement remain typed.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t12/s635/f">Subsection (f) of section 635 of title 12, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="delete">striking</amendingAction> the period and '
        '<amendingAction type="insert">inserting</amendingAction>: '
        '“<quotedText>, and shall deny an application for assistance.</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="12"))
    assert instr.action == "strike_insert_end_punct"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence == -1
    assert patch.replacement == ", and shall deny an application for assistance."


def test_strike_period_at_the_end_accepts_long_quoted_insert():
    # The real PL 115-141 §203(i) insertion is 356 characters; keep a longer
    # synthetic witness so the bounded recognizer cannot regress to its old
    # 300-character cap and silently route the typed terminal patch to a
    # regex-miss residual.
    long_insert = (
        ", " + ("the report includes additional publication details " * 8)
        + "for publication."
    )
    assert len(long_insert) > 300
    body = (
        '<section identifier="/us/pl/115/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t2/s166/i">Section 166(i) of title 2, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the period at the end '
        'and <amendingAction type="insert">inserting</amendingAction> the following: '
        f'“<quotedText>{long_insert}</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="2"))
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence == -1
    assert patch.replacement == long_insert


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_94_s406_bare_colon_terminal_punct_lowers():
    # Canonical witness: PL 116-94 §406(1), whose insertion connector is a bare
    # colon immediately after ``inserting``.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 94)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="12")
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s406/1")
    )
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence == -1
    assert patch.replacement.startswith(", and shall deny an application")


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_long_terminal_punct_strike_insert_payloads_lower():
    # Real residual witnesses: PL 115-141 §203(i) (2 U.S.C. §166(i)) and
    # PL 116-260 §3210(a)(4) (39 U.S.C. §3210(a)(4)). Both have a typed
    # ``the following`` replacement longer than the old 300-character cap.
    from lawvm.us_federal.sources import read_plaw

    cases = (
        (
            115,
            141,
            "PL 115-141",
            "2018-03-23",
            "2",
            "title:2/section:166/subsection:i",
        ),
        (
            116,
            260,
            "PL 116-260",
            "2020-12-27",
            "39",
            "title:39/section:3210/subsection:a/paragraph:4",
        ),
    )
    archive = open_us_federal_farchive(readonly=True)
    try:
        for congress, number, statute_id, enacted, proof_title, target in cases:
            blob = read_plaw(archive, congress, number)
            assert blob is not None
            report = lower_plaw_amendatory(
                blob,
                statute_id=statute_id,
                enacted=enacted,
                proof_title=proof_title,
            )
            instr = next(
                item
                for item in report.instructions
                if str(item.target_address) == target
                and item.action == "strike_insert_end_punct"
            )
            assert instr.finding is None
            assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
            assert instr.operation is not None
            patch = instr.operation.text_patch
            assert patch is not None
            assert patch.selector.match_text == "."
            assert patch.selector.occurrence == -1
            assert patch.replacement is not None
            assert len(patch.replacement) > 300
    finally:
        archive.close()


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_328_section812_structured_end_punct_payload_lowers():
    # Real-corpus witness: PL 114-328 §812(b) / 10 U.S.C. §2330a replaces the
    # section's terminal period with a typed quotedContent block containing four
    # service-acquisition paragraphs.  The operation remains a terminal patch at
    # the section boundary, not a whole-section payload replacement.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 328)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-328",
        enacted="2016-12-23",
        proof_title="10",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s812/b")
    )
    assert instr.action == "strike_insert_end_punct"
    # The real subsection inherits its section ref from the preceding sibling;
    # that source-owned target recovery remains visible even though the typed
    # terminal patch is accepted.
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING
    assert instr.operation is not None
    assert instr.operation.target == LegalAddress(
        path=(("title", "10"), ("section", "2330a"))
    )
    patch = instr.operation.text_patch
    assert patch is not None
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence == -1
    assert patch.replacement is not None
    assert "Logistics management services." in patch.replacement


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_328_section416_explicit_roman_scope_keeps_paragraph_target():
    """PL 114-328 §416(2) must patch §115(i)(7), not the first section match."""
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 328)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-328",
        enacted="2016-12-23",
        proof_title="10",
    )
    instruction = next(
        item for item in report.instructions if item.instruction_id.endswith("/s416/2")
    )
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "115"),
            ("subsection", "i"),
            ("paragraph", "7"),
        )
    )
    assert instruction.target_address == expected
    assert instruction.operation is not None
    assert instruction.operation.target == expected
    assert RULE_ROMAN_SUBUNIT_EXPLICIT_SCOPE in instruction.operation.provenance_tags


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_92_section3012_titled_anchor_lowers_to_insert():
    # Real-corpus witness: PL 116-92 §3012(a) inserts new 10 U.S.C. §2890a
    # after section 2890 ``of such title``.  The source's typed subchapter ref
    # owns the placement container and the quoted section catchline owns the
    # created node identity.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 92)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-92",
        enacted="2019-12-20",
        proof_title="10",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s3012/a")
    )
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_NODE_AFTER
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.operation.anchor == LegalAddress(
        path=(
            ("title", "10"),
            ("subchapter", "V"),
            ("section", "2890"),
        )
    )
    assert instr.operation.target == LegalAddress(
        path=(("title", "10"), ("section", "2890a"))
    )
    assert instr.operation.payload is not None
    assert "Chief Housing Officer" in instr.operation.payload.text


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_94_s1411_direct_quote_node_insert_lowers():
    # Canonical witness: PL 114-94 §1411(a)(4) omits ``the following`` after
    # ``paragraph (8) (as so redesignated)—`` and carries the new paragraph (9)
    # as one typed quotedContent child.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 94)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-94",
        enacted="2015-11-25",
        proof_title="23",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s1411/a/4")
    )
    assert instr.action == "insert_after"
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.witness_rule_id == RULE_INSERT_NODE_AFTER
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.operation.anchor == LegalAddress(
        path=(
            ("title", "23"),
            ("section", "129"),
            ("subsection", "a"),
            ("paragraph", "8"),
        )
    )
    assert instr.operation.target == LegalAddress(
        path=(
            ("title", "23"),
            ("section", "129"),
            ("subsection", "a"),
            ("paragraph", "9"),
        )
    )
    assert instr.operation.payload is not None
    assert instr.operation.payload.text.startswith("(9) Equal access")


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_92_s7122_explicit_punctuation_occurrences_lower():
    # Real-corpus witness: PL 116-92 §7122(a)(3)(A) and (a)(4)(A) edit the
    # first and last occurrence of ``or`` in 22 U.S.C. §9214.  Both clauses use
    # the same typed punctuation-word family; only the source occurrence ordinal
    # differs.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 92)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-92",
        enacted="2019-12-20",
        proof_title="22",
    )
    first = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s7122/a/3/A")
    )
    last = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s7122/a/4/A")
    )
    for item in (first, last):
        assert item.action == "strike_insert_punct_word"
        assert item.witness_rule_id == RULE_STRIKE_INSERT_PUNCT_WORD
        assert item.finding is None
        assert item.operation is not None
        assert item.operation.target in {
            LegalAddress(path=(("title", "22"), ("section", "9214"), ("subsection", "d"))),
            LegalAddress(path=(("title", "22"), ("section", "9214"), ("subsection", "e"))),
        }
        patch = item.operation.text_patch
        assert patch is not None
        assert patch.selector.match_text == "or"
        assert patch.replacement == ","
        assert EXPLICIT_TEXT_OCCURRENCE_PROVENANCE in item.operation.provenance_tags
    assert first.operation is not None
    assert last.operation is not None
    first_patch = first.operation.text_patch
    last_patch = last.operation.text_patch
    assert first_patch is not None
    assert last_patch is not None
    assert first_patch.selector.occurrence == 0
    assert first_patch.selector.occurrence_mode == "Auto"
    assert last_patch.selector.occurrence == -1
    assert last_patch.selector.occurrence_mode == "Last"


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_92_s861_tail_punctuation_word_lowers():
    # Real-corpus witness: PL 116-92 §861(b)(1)(D), the subsection (f) tail
    # replacement in 10 U.S.C. §1724.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 92)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-92",
        enacted="2019-12-20",
        proof_title="10",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s861/b/1/D")
    )
    assert instr.action == "strike_insert"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_TAIL_PUNCT_WORD
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.operation.target == LegalAddress(
        path=(("title", "10"), ("section", "1724"), ("subsection", "f"))
    )
    patch = instr.operation.text_patch
    assert patch is not None
    assert patch.selector.match_text == ", including—"
    assert patch.replacement == "."


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_92_s1740_unquoted_anchor_insert_lowers():
    # Real-corpus witness: PL 116-92 §1740(b)(2) / 6 U.S.C. §347(c)(2)(B).
    # The source leaves ``review`` unquoted but carries the inserted phrase in
    # one typed quotedText operand.  The enclosing source reference resolves the
    # concrete subparagraph target while the phrase patch gets its dedicated
    # lowering witness.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 92)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-92",
        enacted="2019-12-20",
        proof_title="6",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s1740/b/2")
    )
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_AFTER_UNQUOTED_ANCHOR
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.operation.target == LegalAddress(
        path=(
            ("title", "6"),
            ("section", "347"),
            ("subsection", "c"),
            ("paragraph", "2"),
            ("subparagraph", "B"),
        )
    )
    patch = _patch(instr)
    assert patch.selector.match_text == "review"
    assert patch.replacement == (
        "review or for purposes of the quadrennial EMP and GMD risk assessment "
        "under section 320(d)(1)(E)"
    )


def test_strike_quoted_at_the_end_and_insert_new_end_punct():
    # Pattern B: "striking '; and' at the end and inserting ';'".
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>; and</quotedText>" at the end and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>;</quotedText>".'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "strike_insert_end_punct"
    patch = _patch(instr)
    assert patch.selector.match_text == "; and"
    assert patch.selector.occurrence == -1
    assert patch.replacement == ";"


def test_strike_period_at_end_of_named_subunit_lowers_to_end_punct():
    # The dominant un-lowered end-punct form: "striking the period at the end of
    # paragraph (2) and inserting '; and'". The anchor names a sub-unit whose
    # trailing period is edited; the regex needs an optional "of (paragraph|
    # subparagraph|clause|subclause) (label)" clause. Source witness: PL 108-136
    # §107 (the named-subunit form dominates the period-at-end family in the
    # 2026-06 un-lowered scan).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b)(2) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the period at the end '
        'of paragraph (2) and <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>; and</quotedText>".'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "strike_insert_end_punct"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence == -1
    assert patch.replacement == "; and"


def test_strike_period_at_end_of_named_subunit_nested_label_lowers_to_end_punct():
    # The same form with a NESTED target label: "of paragraph (3)(B)(ii)" — the
    # outer sub-unit carries its own parenthesised address chain. Widening the
    # label capture to accept `(N)(X)(Y)` chains keeps the form from mis-routing
    # to the generic strike_insert fallback (which would then emit
    # COMPOUND_STRIKE_INSERT / unlowered findings rather than the end-punct op).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b)(2) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the period at the end '
        'of paragraph (3)(B)(ii) and <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>; and</quotedText>".'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "strike_insert_end_punct"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT


def test_strike_semicolon_at_end_of_such_paragraph_lowers_to_end_punct():
    # PL 116-283 §1856(e)(3)(D): the single named paragraph is referenced as
    # ``such paragraph (6), as so redesignated`` rather than ``paragraph (6)``.
    # The qualifier is contextual; the terminal punctuation still belongs to
    # paragraph (6), and the secondary clause must not be discarded.
    body = (
        '<section identifier="/us/pl/116/283/s1856/e/3/D" role="instruction">'
        "<num>(D)</num><content>"
        '<ref href="/us/usc/t10/s4501/b">Section 4501(b) of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the semicolon at the end of '
        'such paragraph (6), as so redesignated, and '
        '<amendingAction type="insert">inserting</amendingAction> a period;'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(
            _synthetic_plaw(body),
            statute_id="PL 116-283",
            enacted="2021-01-01",
            proof_title="10",
        )
    )
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    assert instr.operation is not None
    assert instr.operation.target == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "4501"),
            ("subsection", "b"),
            ("paragraph", "6"),
        )
    )
    patch = _patch(instr)
    assert patch.selector.match_text == ";"
    assert patch.selector.occurrence == -1
    assert patch.selector.occurrence_mode == "Last"
    assert patch.replacement == "."

    section = UscSection(
        title=10,
        section="4501",
        heading="",
        address=usc_section_address(10, "4501"),
        statutory_text="(b) (6) The designated paragraph ends here; (7) Another paragraph.",
        source_credit_raw="",
        repealed=False,
        paragraphs=(
            UscStatutoryParagraph(indent_depth=0, css_class="", text="(b)"),
            UscStatutoryParagraph(
                indent_depth=1,
                css_class="",
                text="(6) The designated paragraph ends here;",
            ),
            UscStatutoryParagraph(
                indent_depth=1,
                css_class="",
                text="(7) Another paragraph.",
            ),
        ),
    )
    outcome = _materialize_one(
        instr.operation,
        section.statutory_text,
        before_section=section,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == "(b) (6) The designated paragraph ends here. (7) Another paragraph."


def test_strike_colon_at_end_of_named_paragraph_lowers_to_end_punct():
    # PL 116-260 §225 uses the same typed terminal-punctuation construction with
    # a colon as the old mark: ``striking the colon at the end of paragraph (5)``.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t15/s1064">Section 1064 of title 15, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the colon at the end of '
        'paragraph (5) and <amendingAction type="insert">inserting</amendingAction> a period;'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="15")
    )
    assert instr.action == "strike_insert_end_punct"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    assert instr.operation is not None
    assert instr.operation.target == LegalAddress(
        path=(("title", "15"), ("section", "1064"), ("paragraph", "5"))
    )
    patch = _patch(instr)
    assert patch.selector.match_text == ":"
    assert patch.selector.occurrence == -1
    assert patch.selector.occurrence_mode == "Last"
    assert patch.replacement == "."

    before = synthetic_usc_section(
        title=15,
        section="1064",
        text="(a) Intro. (5) The paragraph ends here:",
    )
    outcome = _materialize_one(
        instr.operation,
        before.statutory_text,
        before_section=before,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert (signal_rule_id, disposition) == ("", "")
    assert materialized.endswith("(5) The paragraph ends here.")

    # A nearby unsupported replacement word must remain a typed residual rather
    # than being widened into a punctuation operation.
    unsupported = lower_plaw_amendatory(
        _synthetic_plaw(
            body.replace(
                "inserting</amendingAction> a period",
                "inserting</amendingAction> an em dash",
            )
        ),
        proof_title="15",
    ).instructions[0]
    assert unsupported.operation is None
    assert unsupported.finding is not None
    assert unsupported.finding.rule_id == STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID


def test_end_punct_regex_does_not_eat_compound_insert_after_block():
    # NEGATIVE / guard-liveness: when the SAME text also carries an
    # "inserting after paragraph (N) the following new paragraph" compound
    # splice, the end-punct classifier MUST NOT match a sub-clause of it (the
    # regex trail is anchored at end-of-instruction via _STRUCTURAL_ACTION_TRAIL,
    # so the compound's trailing splice-block keeps the regex off). Source
    # witness: PL 117-58 §80603(b)(3) (26:6050I). Without the anchor, the
    # compound was mis-routed to strike_insert_end_punct and silently dropped
    # its block-insert half.
    body = (
        '<section identifier="/us/pl/117/58/s80603"><num value="80603">SEC. 80603. </num>'
        '<content><ref href="/us/usc/t11/s6050I">Section 6050I(d) of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>and</quotedText>” at the end of paragraph (1), by '
        '<amendingAction type="delete">striking</amendingAction> the period at the end '
        'of paragraph (2) and <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>, and</quotedText>”, and by '
        '<amendingAction type="insert">inserting</amendingAction> after paragraph (2) '
        'the following new paragraph:<quotedContent><paragraph><num value="3">“(3) </num>'
        "<content>any digital asset.”</content></paragraph></quotedContent>.</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    # The compound triggers COMPOUND_STRIKE_INSERT, never the end-punct family.
    assert instr.action == "strike_insert"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == COMPOUND_STRIKE_INSERT_FINDING_RULE_ID


def test_insert_before_period_at_the_end_lowers_to_terminal_text_replace():
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText> and section 507(d)</quotedText>" before the period at the end.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "insert_end_punct"
    assert instr.witness_rule_id == RULE_INSERT_END_PUNCT
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence == -1
    assert patch.selector.occurrence_mode == "Last"
    assert patch.replacement == " and section 507(d)."


def test_insert_at_end_before_period_prefix_lowers_to_terminal_text_replace():
    # Source-order terminal form: ``at the end before the period``.  The
    # punctuation remains the typed last-occurrence anchor; the quoted phrase
    # supplies the inserted text.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t5/s3321/c">Section 3321(c) of title 5, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> at the end before '
        'the period the following: “<quotedText>, or any individual covered by section '
        '1599e of title 10</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="5")
    )
    assert instr.action == "insert_end_punct"
    assert instr.witness_rule_id == RULE_INSERT_END_PUNCT_PREFIX
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence == -1
    assert patch.selector.occurrence_mode == "Last"
    assert patch.replacement == ", or any individual covered by section 1599e of title 10."


def test_insert_at_end_before_period_prefix_structural_payload_stays_residual():
    # NEGATIVE: a structural quotedContent block cannot be treated as phrase text
    # merely because the source-order terminal prefix matched.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t5/s3321/c">Section 3321(c) of title 5, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> at the end before '
        'the period the following: <quotedContent><paragraph><num value="1">“(1) '
        'Not a phrase payload.</num><content>Wrong lane.</content></paragraph>'
        '</quotedContent>.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(
        _synthetic_plaw(body), proof_title="5"
    ).instructions[0]
    assert instr.action == "insert_end_punct"
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == END_PUNCT_INSERT_NO_QUOTED_CAPTURE_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(), reason="canonical US archive is not configured"
)
def test_real_pl114_92_s1105_source_order_terminal_insert_lowers():
    # Real-corpus witness: PL 114-92 §1105(c)(1) / 5 U.S.C. §3321(c).
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 92)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-92",
        enacted="2015-11-25",
        proof_title="5",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s1105/c/1")
    )
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_INSERT_END_PUNCT_PREFIX
    assert instr.operation is not None
    assert instr.operation.target == LegalAddress(
        path=(("title", "5"), ("section", "3321"), ("subsection", "c"))
    )
    patch = _patch(instr)
    assert patch.replacement == ", or any individual covered by section 1599e of title 10."


def test_insert_following_before_period_at_the_end_lowers_to_terminal_text_replace():
    # Form E: the source puts ``the following`` before the terminal-punctuation
    # connector and the quoted operand after a colon.  This is the same typed
    # ``TEXT_REPLACE`` family as the existing before/after-period forms.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t42/s1181/c/3">Paragraph 3 of section 1181 of title 42, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="insert">inserting</amendingAction> the following '
        'before the period at the end: “<quotedText>to the extent necessary to preserve '
        'the evenly staggered terms of the Board.</quotedText>”;'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42")
    )
    assert instr.action == "insert_end_punct"
    assert instr.witness_rule_id == RULE_INSERT_END_PUNCT
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence == -1
    assert patch.replacement == (
        "to the extent necessary to preserve the evenly staggered terms of the Board.."
    )


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_94_following_before_period_lowers_to_terminal_text_replace():
    # Canonical witness: PL 116-94 §104(f)(2)(A)(ii), the exact source form that
    # uses ``inserting the following before the period at the end:``.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 94)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="5")
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s104/f/2/A/ii")
    )
    assert instr.action == "insert_end_punct"
    assert instr.witness_rule_id == RULE_INSERT_END_PUNCT
    assert instr.operation is not None
    assert instr.operation.text_patch is not None
    assert instr.operation.text_patch.selector.match_text == "."
    replacement = instr.operation.text_patch.replacement
    assert replacement is not None
    assert replacement.endswith("Board..")


def test_insert_after_comma_at_the_end_lowers_to_terminal_text_replace():
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText> including (i)</quotedText>" after the comma at the end.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "insert_end_punct"
    patch = _patch(instr)
    assert patch.selector.match_text == ","
    assert patch.replacement == ", including (i)"


def test_insert_after_terminal_semicolon_joins_word_operand_with_space():
    # PL 117-103 §1202(b)(2) / 18 U.S.C. §2242: the enacted instruction says
    # ``inserting "or" after the semicolon`` in paragraph (2)(B).  The
    # terminal punctuation is the anchor, but the inserted word is a fresh
    # token, so the lowered replacement must be ``; or`` rather than ``;or``.
    # The explicit paragraph/subparagraph scope is kept on the operation.
    body = (
        '<section identifier="/us/pl/117/103/dW/tX/s1202">'
        '<num value="1202">SEC. 1202. </num>'
        '<chapeau><ref href="/us/usc/t18/s2242">Section 2242 of title 18, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>—'
        '</chapeau>'
        '<paragraph identifier="/us/pl/117/103/dW/tX/s1202/2">'
        '<num value="2">(2) </num><content>in paragraph (2)(B), by '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>or</quotedText>” after the semicolon;</content>'
        '</paragraph></section>'
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="18")
    )
    assert instr.target_address == LegalAddress(
        path=(
            ("title", "18"),
            ("section", "2242"),
            ("paragraph", "2"),
            ("subparagraph", "B"),
        )
    )
    patch = _patch(instr)
    assert patch.selector.match_text == ";"
    assert patch.selector.occurrence == -1
    assert patch.selector.occurrence_mode == "Last"
    assert patch.replacement == "; or"


def test_insert_before_period_at_the_end_the_following_lowers_to_terminal_text_replace():
    # Form B: "inserting before the period at the end the following: '<X>'" —
    # the dominant Form B shape in the 2026-06-24 un-lowered insert_after family
    # (~2,010 rows). The inserted text is quoted AFTER the "before/after the
    # <punct>" connector. Source witness: PL 108-136#instr580 (vessel
    # environmental-remediation insert), PL 108-136#instr695 (14-day period).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> before the period '
        'at the end the following: '
        '“<quotedText> and section 507(d)</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "insert_end_punct"
    assert instr.witness_rule_id == RULE_INSERT_END_PUNCT
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence == -1
    assert patch.selector.occurrence_mode == "Last"
    assert patch.replacement == " and section 507(d)."


def test_insert_before_period_the_following_no_at_the_end_lowers():
    # Form B variant omitting "at the end" — the same drafting form but the
    # writer drops the explicit "at the end" suffix. The terminal-punct anchor
    # is still the named period at the end of the target node.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> before the period '
        'the following: '
        '“<quotedText>, and that has a population of 50,000 or more individuals</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "insert_end_punct"
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.replacement == ", and that has a population of 50,000 or more individuals."


def test_insert_before_semicolon_quoted_no_at_the_end_lowers():
    # Form C: "inserting before the semicolon '<X>'" — no "at the end", no "the
    # following:" connector; the inserted text appears directly after the
    # connector. Source witness: PL 108-136 (financial-repurchase nested-quote
    # form). The inner straight quotes are nested inside the curly outer pair.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> before the semicolon '
        '“<quotedText>(whether or not such transaction is a ‘repurchase agreement’).</quotedText>".'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "insert_end_punct"
    patch = _patch(instr)
    assert patch.selector.match_text == ";"
    assert patch.replacement == "(whether or not such transaction is a ‘repurchase agreement’).;"


def test_insert_long_quoted_before_period_lowers_with_extended_cap():
    # Form A with a longer inserted literal that the prior 20-char cap silently
    # blocked. Quoted extension to 400 chars handles the VAWA-style references
    # (", and (G) any assessments required under section 505B." — ~60 chars).
    long_ins = (
        ", and (G) any assessments required under section 505B of this title, "
        "including any related investigative costs identified by the Commission."
    )
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> '
        f'“<quotedText>{long_ins}</quotedText>" before the period at the end.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "insert_end_punct"
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.replacement == long_ins + "."


def test_insert_before_period_at_end_of_last_sentence_the_following_lowers():
    # Form D: "inserting before the period at the end of the last sentence the
    # following: '<X>'" — the draft names a sub-region whose terminal punctuation
    # is the anchor. Without the of-phrase branch, the connector can't reach
    # "the following:" past "the last sentence", and the instruction is silently
    # misrouted to the `insert_after_missing_operands` fallback. Source witness:
    # PL 108-136 §3003 (vessel environmental-remediation 14-day-period inserts,
    # 10 U.S.C. 2676(d) / 2803(b) / 2804(b) / 2805(b)(2)).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> before the period at the '
        'end of the last sentence the following: '
        '“<quotedText>, including related investigative costs</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "insert_end_punct"
    assert instr.witness_rule_id == RULE_INSERT_END_PUNCT
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence == -1
    assert patch.selector.occurrence_mode == "Last"
    assert patch.replacement == ", including related investigative costs."


def test_insert_before_semicolon_at_end_of_paragraph_n_the_following_lowers():
    # Form D variant: "at the end of paragraph (N)" — the named sub-region's
    # terminal punctuation is the anchor. Source witness: PL 108-173 §632
    # (Medicare subclause-list inserts, 42 U.S.C. 1395l(a)(1)).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> before the semicolon at the '
        'end of paragraph (2) the following: '
        '“<quotedText>, and any related exception</quotedText>”; and'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "insert_end_punct"
    patch = _patch(instr)
    assert patch.selector.match_text == ";"
    assert patch.replacement == ", and any related exception;"


def test_insert_before_terminal_semicolon_structural_payload_lowers():
    # Source-order structural witness: the nested smart quotes are USLM transport
    # wrappers, while the labelled quotedContent children own the inserted block.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t12/s5384/d/4">Paragraph (4) of subsection (d) of '
        'section 5384 of title 12, United States Code</ref>, '
        '<amendingAction type="insert">inserting</amendingAction> before the semicolon '
        'at the end the following: <quotedContent>'
        '<subparagraph><num value="A">“(A) </num><content>first condition; and</content>'
        '</subparagraph>'
        '<subparagraph><num value="B">“(B) </num><content>second condition.</content>'
        '</subparagraph>'
        '</quotedContent>.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="12")
    )
    assert instr.action == "insert_end_punct"
    assert instr.witness_rule_id == RULE_INSERT_END_PUNCT_STRUCTURAL
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.STRUCTURAL_QUOTE_MARKER_NORMALIZATION_FINDING_RULE_ID
    patch = _patch(instr)
    assert patch.selector.match_text == ";"
    assert patch.selector.occurrence == -1
    assert patch.replacement is not None
    assert patch.replacement.endswith(";")
    assert "(A) first condition; and" in patch.replacement
    assert "“(A)" not in patch.replacement


def test_insert_before_terminal_semicolon_structural_payload_requires_children():
    # NEGATIVE / guard-liveness: a quotedContent wrapper without typed structural
    # children cannot authorize a terminal patch merely from the surface prefix.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t12/s5384/d/4">Paragraph (4) of subsection (d) of '
        'section 5384 of title 12, United States Code</ref>, '
        '<amendingAction type="insert">inserting</amendingAction> before the semicolon '
        'at the end the following: <quotedContent>untyped phrase only</quotedContent>.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="12").instructions[0]
    assert instr.action == "insert_end_punct"
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == END_PUNCT_INSERT_NO_QUOTED_CAPTURE_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(), reason="canonical US archive is not configured"
)
def test_real_structural_terminal_semicolon_inserts_lower():
    # Canonical witnesses: PL 114-113 §706(b)(2) / 12 U.S.C. §5384(d)(4) and
    # PL 114-198 §503(b)(2)(B) / 42 U.S.C. §5106a(b)(2)(B)(iii).
    from lawvm.us_federal.sources import read_plaw

    cases = (
        (113, "2015-12-18", "12", "/s706/b/2", "(A)"),
        (198, "2015-12-18", "42", "/s503/b/2/B", "(I)"),
    )
    archive = open_us_federal_farchive(readonly=True)
    try:
        for number, enacted, proof_title, suffix, marker in cases:
            blob = read_plaw(archive, 114, number)
            assert blob is not None
            report = lower_plaw_amendatory(
                blob,
                statute_id=f"PL 114-{number}",
                enacted=enacted,
                proof_title=proof_title,
            )
            instr = next(
                item for item in report.instructions if item.instruction_id.endswith(suffix)
            )
            assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
            assert instr.operation is not None
            assert instr.witness_rule_id == RULE_INSERT_END_PUNCT_STRUCTURAL
            patch = _patch(instr)
            assert patch.selector.match_text == ";"
            assert patch.selector.occurrence == -1
            assert patch.replacement is not None
            assert marker in patch.replacement
            assert "“(" not in patch.replacement
    finally:
        archive.close()


def test_insert_before_period_at_end_extended_quote_over_400_chars_lowers():
    # Form B with a long inserted literal that the prior 400-char cap silently
    # blocked, dropping the instruction into the `insert_after_missing_operands`
    # bucket. Source witness: PL 108-173 §632 / PL 110-275 §125 / PL 111-148 §4107
    # (Medicare subclause-list inserts ~470 chars).
    long_ins = (
        ", except that the provision of this subsection shall not be construed to "
        "supersede any requirement under State law that provides a higher level of "
        "protection for the class of health care professionals or providers described "
        "in the plan, including any related investigative costs identified by the "
        "Secretary for purposes of determining whether the plan has met the requirement "
        "of this subsection and whether the plan continues to meet such requirement "
        "during each subsequent fiscal year for which the plan remains in effect"
    )
    assert len(long_ins) > 400  # guards against silent cap regression
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> before the period at the '
        f'end the following: “<quotedText>{long_ins}</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "insert_end_punct"
    assert instr.witness_rule_id == RULE_INSERT_END_PUNCT
    patch = _patch(instr)
    assert patch.selector.match_text == "."
    assert patch.selector.occurrence_mode == "Last"
    assert patch.replacement == long_ins + "."


def test_insert_after_node_with_comma_qualifier_lowers_to_insert_op():
    # The enacted prose qualifies the anchor label with a comma + parenthetical
    # clause: "inserting after subsection (c), as redesignated and transferred by
    # paragraph (1), the following new subsection (d)". Without the comma-clause
    # branch the regex matches the bare "(c)" but cannot reach "the following"
    # past the intervening qualifier, so the instruction is silently misrouted to
    # the `insert_after_missing_operands` fallback. Source witness: PL 108-136 §601
    # (10 U.S.C. 115 end-of-quarter strength-levels insert).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547">Section 547 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after subsection (c), '
        'as redesignated and transferred by paragraph (1), the following new '
        'subsection:<quotedContent><subsection><num value="d">“(d) </num>'
        "<content>End-of-quarter strength levels.”</content></subsection></quotedContent>."
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.witness_rule_id == RULE_INSERT_NODE_AFTER
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.INSERT
    assert op.anchor == LegalAddress(path=(("title", "11"), ("section", "547"), ("subsection", "c")))
    assert op.target == LegalAddress(
        path=(("title", "11"), ("section", "547"), ("subsection", "d"))
    )
    assert RULE_INSERT_NODE_EXPLICIT_SUBUNIT_SCOPE in op.provenance_tags
    assert op.payload is not None
    assert op.payload.text.startswith("(d) ")


def test_insert_after_quoted_content_payload_lowers_to_typed_phrase_patch():
    # The source has one quotedText anchor and carries the inserted phrase in a
    # quotedContent block. Both channels must agree before the lowerer emits a
    # TEXT_PATCH; the payload is not treated as an untyped second quote.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t5/s5313">Section 5313 of title 5, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after '
        '“<quotedText>Administrator of the Transportation Security Administration.</quotedText>” '
        'the following: <quotedContent>“Director, Cybersecurity and Infrastructure Security Agency.”</quotedContent>.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="5"))
    assert instr.witness_rule_id == RULE_INSERT_AFTER_QUOTED_CONTENT
    op = instr.operation
    assert op is not None
    patch = _patch(instr)
    assert patch.selector.match_text == "Administrator of the Transportation Security Administration."
    assert patch.replacement == (
        "Administrator of the Transportation Security Administration. "
        "Director, Cybersecurity and Infrastructure Security Agency."
    )
    assert RULE_INSERT_AFTER_QUOTED_CONTENT in op.provenance_tags

    section = synthetic_usc_section(
        title=5,
        section="5313",
        text="Administrator of the Transportation Security Administration. Existing next line.",
    )
    outcome = _materialize_one(op, section.statutory_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert (signal_rule_id, disposition) == ("", "")
    assert materialized.startswith(
        "Administrator of the Transportation Security Administration. "
        "Director, Cybersecurity and Infrastructure Security Agency."
    )


def test_insert_after_unquoted_anchor_lowers_to_typed_phrase_patch():
    # PL 116-92 §1740(b)(2) / 6 U.S.C. §347(c)(2)(B) leaves the old lexical
    # anchor unquoted: ``inserting after review the following “…”``.  The
    # quoted replacement is still extracted through the typed quotedText lane;
    # the narrow parser must prove both channels before emitting a patch.
    replacement = (
        "or for purposes of the quadrennial EMP and GMD risk assessment "
        "under section 320(d)(1)(E)"
    )
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t6/s347/c/2/B">Subparagraph (B) of paragraph (2) '
        'of subsection (c) of section 347 of title 6, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after review '
        'the following “<quotedText>'
        f"{replacement}"
        '</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="6")
    )
    assert instr.action == "insert_after"
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_INSERT_AFTER_UNQUOTED_ANCHOR
    op = instr.operation
    assert op is not None
    assert op.target == LegalAddress(
        path=(
            ("title", "6"),
            ("section", "347"),
            ("subsection", "c"),
            ("paragraph", "2"),
            ("subparagraph", "B"),
        )
    )
    patch = _patch(instr)
    assert patch.selector.match_text == "review"
    assert patch.replacement == f"review {replacement}"
    assert RULE_INSERT_AFTER_UNQUOTED_ANCHOR in op.provenance_tags

    section = synthetic_usc_section(
        title=6,
        section="347",
        text="(c) (2) (B) Existing review. (C) Existing sibling.",
    )
    outcome = _materialize_one(op, section.statutory_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert (signal_rule_id, disposition) == ("", "")
    assert f"review {replacement}" in materialized
    assert "Existing sibling" in materialized


def test_insert_after_unquoted_anchor_compound_tail_stays_held_out():
    # NEGATIVE: a second inline quote makes the instruction compound.  The
    # bounded surface route must not accept the first pair and silently drop
    # the trailing action; it remains the typed missing-operands residual.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t6/s347">Section 347 of title 6, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after review '
        'the following “<quotedText>new review phrase</quotedText>” and '
        '“<quotedText>unowned compound tail</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="6").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID
    assert instr.witness_rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_insert_before_unquoted_item_anchor_lowers_to_typed_phrase_patch():
    # PL 116-92 §902(93)(A) / 5 U.S.C. §5314 leaves the statutory list-item
    # description unquoted while carrying the new item in one quotedText value.
    replacement = "Under Secretary of Defense for Research and Engineering."
    anchor = "Under Secretary of Defense for Acquisition and Sustainment"
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t5/s5314">Section 5314 of title 5, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> before the item '
        'relating to the Under Secretary of Defense for Acquisition and Sustainment '
        'the following new item: “<quotedText>'
        f"{replacement}"
        '</quotedText>”.</content></section>'
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="5"))
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_BEFORE_UNQUOTED_ITEM_ANCHOR
    assert instr.finding is None
    op = instr.operation
    assert op is not None
    assert op.target == LegalAddress(path=(("title", "5"), ("section", "5314")))
    patch = _patch(instr)
    assert patch.selector.match_text == anchor
    assert patch.replacement == f"{replacement} {anchor}"
    assert RULE_INSERT_BEFORE_UNQUOTED_ITEM_ANCHOR in op.provenance_tags
    assert RULE_ITEM_RELATING_DETERMINER_NORMALIZED in op.provenance_tags

    section = synthetic_usc_section(
        title=5,
        section="5314",
        text=(
            "Level III applies: "
            f"{anchor}. Under Secretary of Defense for Policy. Existing sibling."
        ),
    )
    outcome = _materialize_one(op, section.statutory_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert (signal_rule_id, disposition) == ("", "")
    assert materialized.startswith(f"Level III applies: {replacement} {anchor}.")
    assert "Under Secretary of Defense for Policy. Existing sibling." in materialized


def test_insert_before_unquoted_item_anchor_compound_tail_stays_held_out():
    # NEGATIVE: an additional action after the quoted item cannot be silently
    # dropped by the phrase patch.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t5/s5314">Section 5314 of title 5, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> before the item '
        'relating to the Under Secretary of Defense for Acquisition and Sustainment '
        'the following new item: “<quotedText>New item.</quotedText>” and '
        'inserting “<quotedText>unowned tail</quotedText>”.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="5").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_insert_after_unquoted_item_anchor_lowers_to_typed_phrase_patch():
    # PL 114-113 §403(a)(1) / 2 U.S.C. §905(g)(1)(B) leaves the statutory
    # list-item description unquoted while carrying the new item in one typed
    # quotedContent value.
    anchor = "Retirement Pay and Medical Benefits for Commissioned Officers, Public Health Service"
    replacement = "September 11th Victim Compensation Fund (15–0340–0–1–754)."
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t2/s905/g/1/B">Subparagraph (B) of paragraph (1) of '
        'subsection (g) of section 905 of title 2, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after the item '
        'relating to the Retirement Pay and Medical Benefits for Commissioned Officers, '
        'Public Health Service the following: <quotedContent>'
        f'“{replacement}”'
        '</quotedContent>;</content></section>'
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="2"))
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_AFTER_UNQUOTED_ITEM_ANCHOR
    assert instr.finding is None
    op = instr.operation
    assert op is not None
    assert op.target == LegalAddress(
        path=(
            ("title", "2"),
            ("section", "905"),
            ("subsection", "g"),
            ("paragraph", "1"),
            ("subparagraph", "B"),
        )
    )
    patch = _patch(instr)
    assert patch.selector.match_text == anchor
    assert patch.replacement == f"{anchor} {replacement}"
    assert RULE_INSERT_AFTER_UNQUOTED_ITEM_ANCHOR in op.provenance_tags
    assert RULE_ITEM_RELATING_DETERMINER_NORMALIZED in op.provenance_tags


def test_insert_after_unquoted_item_anchor_mismatched_payload_stays_held_out():
    # NEGATIVE / guard-liveness: the typed replacement must equal the source
    # payload; a convenient phrase-only fallback cannot authorize the splice.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t2/s905/g/1/B">Subparagraph (B) of paragraph (1) '
        'of subsection (g) of section 905 of title 2, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after the item '
        'relating to the Retirement Pay and Medical Benefits for Commissioned Officers, '
        'Public Health Service the following: “Expected item.” '
        '<quotedContent>“Wrong item.”</quotedContent>.'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="2").instructions[0]
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.operation is None
    assert instr.witness_rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID
    assert instr.finding is not None
    assert instr.finding.rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_strike_unquoted_item_anchor_lowers_to_bounded_text_delete():
    # PL 116-92 §902(93)(B) uses the same prose-described statutory-list item
    # family in the strike direction.  The terminal punctuation is part of the
    # item boundary; an adjacent item must survive the delete.
    anchor = "Under Secretary of Defense for Research and Engineering"
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t5/s5313">Section 5313 of title 5, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the item relating to '
        f"{anchor}."
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="5"))
    assert instr.action == "strike"
    assert instr.witness_rule_id == RULE_STRIKE_UNQUOTED_ITEM_ANCHOR
    assert instr.finding is None
    op = instr.operation
    assert op is not None
    patch = _patch(instr)
    assert patch.kind is TextPatchKindEnum.DELETE
    assert patch.selector.match_text == f"{anchor}."
    assert patch.replacement is None
    assert RULE_STRIKE_UNQUOTED_ITEM_ANCHOR in op.provenance_tags

    section = synthetic_usc_section(
        title=5,
        section="5313",
        text=(
            "Chief Management Officer of the Department of Defense. "
            f"{anchor}. Deputy Secretary of Labor."
        ),
    )
    outcome = _materialize_one(op, section.statutory_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert (signal_rule_id, disposition) == ("", "")
    assert anchor not in materialized
    assert "Chief Management Officer of the Department of Defense." in materialized
    assert "Deputy Secretary of Labor." in materialized


def test_strike_unquoted_item_anchor_compound_tail_stays_held_out():
    # NEGATIVE: the bounded pure-strike grammar must not consume a first action
    # from a compound clause and silently discard the trailing insertion.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t5/s5313">Section 5313 of title 5, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the item relating to '
        'Under Secretary of Defense for Research and Engineering and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>unowned tail</quotedText>”.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="5").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id != RULE_STRIKE_UNQUOTED_ITEM_ANCHOR


def test_strike_unquoted_item_phrase_inside_quote_uses_ordinary_quoted_strike():
    # NEGATIVE / no payload smuggling: the words ``item relating to`` inside a
    # typed quoted operand are legal text, not the unquoted source construction.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t5/s5313">Section 5313 of title 5, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>item relating to Under Secretary of Defense for Research and Engineering.</quotedText>”.'
        '</content></section>'
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="5"))
    assert instr.witness_rule_id == RULE_STRIKE
    assert instr.finding is None
    assert instr.operation is not None
    assert _patch(instr).selector.match_text == (
        "item relating to Under Secretary of Defense for Research and Engineering."
    )


def test_conditional_no_force_scope_defers_sibling_item_mutations():
    # PL 116-92 §902(93)(A)–(C): the non-amendatory C sibling scopes both
    # amendatory leaves through the enclosing paragraph, not unrelated units.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<paragraph identifier="/us/pl/116/900/s1/p93"><num value="93">(93)</num>'
        '<subparagraph identifier="/us/pl/116/900/s1/p93/A" role="instruction">'
        '<num value="A">(A) </num><content>'
        '<ref href="/us/usc/t5/s5314">Section 5314 of title 5, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> before the item '
        'relating to the Under Secretary of Defense for Acquisition and Sustainment '
        'the following new item: “<quotedText>Under Secretary of Defense for Research and Engineering.'
        '</quotedText>”.</content></subparagraph>'
        '<subparagraph identifier="/us/pl/116/900/s1/p93/B" role="instruction">'
        '<num value="B">(B) </num><content>'
        '<ref href="/us/usc/t5/s5313">Section 5313 of title 5, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the item relating to '
        'the Under Secretary of Defense for Research and Engineering.'
        '</content></subparagraph>'
        '<subparagraph identifier="/us/pl/116/900/s1/p93/C">'
        '<num value="C">(C) </num><content>This paragraph shall have no force or effect '
        'until the next date on which the Congress confirms an individual to serve as '
        'the Under Secretary of Defense for Research and Engineering after the date '
        'of enactment of this Act.</content></subparagraph>'
        '</paragraph>'
        '<paragraph identifier="/us/pl/116/900/s1/p94"><num value="94">(94)</num>'
        '<subparagraph identifier="/us/pl/116/900/s1/p94/D" role="instruction">'
        '<num value="D">(D) </num><content>'
        '<ref href="/us/usc/t5/s5314">Section 5314 of title 5, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>unrelated phrase</quotedText>”.</content></subparagraph>'
        '</paragraph></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="5")
    for suffix, witness in (
        ("/p93/A", RULE_INSERT_BEFORE_UNQUOTED_ITEM_ANCHOR),
        ("/p93/B", RULE_STRIKE_UNQUOTED_ITEM_ANCHOR),
    ):
        instr = next(item for item in report.instructions if item.instruction_id.endswith(suffix))
        assert instr.witness_rule_id == witness
        assert instr.operation is not None
        assert instr.operation.source is not None
        assert instr.operation.source.effective == ""
        assert instr.operation.source.legal_status is PENDING_CONDITION_STATUS
        assert CONDITIONAL_NO_FORCE_EFFECT_SCOPE_RULE_ID in instr.operation.provenance_tags
        assert instr.finding is not None
        assert instr.finding.rule_id == CONDITIONAL_NO_FORCE_EFFECT_SCOPE_RULE_ID
    unrelated = next(
        item for item in report.instructions if item.instruction_id.endswith("/p94/D")
    )
    assert unrelated.operation is not None
    assert unrelated.operation.source is not None
    assert unrelated.operation.source.legal_status is COMMENCED_STATUS
    assert CONDITIONAL_NO_FORCE_EFFECT_SCOPE_RULE_ID not in unrelated.operation.provenance_tags


def test_insert_after_quoted_item_anchor_lowers_to_typed_phrase_patch():
    # PL 116-12 §1(a)(2) / 38 U.S.C. §7404(b) carries the old statutory-list
    # item in one typed quotedText and the new phrase in a childless
    # quotedContent block.  Both operands are source-owned; the phrase patch
    # must not fall into the generic two-quoted or missing-operands lanes.
    anchor = "Physician and surgeon grade."
    replacement = "Podiatrist grade."
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t38/s7404/b">Section 7404(b) of title 38, United States '
        "Code</ref> is amended by "
        '<amendingAction type="insert">inserting</amendingAction> after the item '
        'relating to “<quotedText>Physician and surgeon grade.</quotedText>” the '
        'following new item:<quotedContent>“Podiatrist grade.”</quotedContent>.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="38"))
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_AFTER_QUOTED_ITEM_ANCHOR
    assert instr.finding is None
    op = instr.operation
    assert op is not None
    assert op.target == LegalAddress(
        path=(("title", "38"), ("section", "7404"), ("subsection", "b"))
    )
    patch = _patch(instr)
    assert patch.selector.match_text == anchor
    assert patch.replacement == f"{anchor} {replacement}"
    assert RULE_INSERT_AFTER_QUOTED_ITEM_ANCHOR in op.provenance_tags

    before = synthetic_usc_section(
        title=38,
        section="7404",
        text="(b) Existing list: Physician and surgeon grade. Existing sibling.",
    )
    outcome = _materialize_one(op, before.statutory_text, before_section=before)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert (signal_rule_id, disposition) == ("", "")
    assert "Physician and surgeon grade. Podiatrist grade." in materialized
    assert "Existing sibling." in materialized


def test_insert_after_quoted_item_anchor_mismatched_payload_stays_held_out():
    # NEGATIVE / guard-liveness: the typed quotedContent text must agree with
    # its visible source capture; no phrase-only fallback may authorize it.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t38/s7404/b">Section 7404(b) of title 38, '
        'United States Code</ref> is amended by '
        '<amendingAction type="insert">inserting</amendingAction> after the item '
        'relating to “<quotedText>Physician and surgeon grade.</quotedText>” the '
        'following new item: “Expected item.” '
        '<quotedContent>“Different item.”</quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="38").instructions[0]
    assert instr.operation is None
    assert instr.witness_rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID
    assert instr.finding is not None
    assert instr.finding.rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_12_s1a2_quoted_item_anchor_lowers():
    # Corpus witness: PL 116-12 §1(a)(2) / 38 U.S.C. §7404(b) is the source
    # shape that motivated this rule.  Keep the archive-backed assertion at the
    # lowering seam so later replay changes cannot silently erase provenance.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 12)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-12",
        enacted="2019-03-15",
        proof_title="38",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s1/a/2")
    )
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.action == "insert_after"
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_INSERT_AFTER_QUOTED_ITEM_ANCHOR
    assert instr.operation is not None
    assert instr.operation.target == LegalAddress(
        path=(
            ("title", "38"),
            ("section", "7404"),
            ("subsection", "b"),
        )
    )
    patch = _patch(instr)
    assert patch.selector.match_text == "Physician and surgeon grade."
    assert patch.replacement == "Physician and surgeon grade. Podiatrist grade."


def test_insert_after_quoted_anchor_lowers_to_typed_phrase_patch():
    # The inserted phrase is the only typed quotedText operand; the source
    # anchor is a plain quoted span. Exact capture/payload agreement is required.
    anchor = "real estate investment trust"
    replacement = (
        "and for purposes of determining whether a real estate investment trust "
        "is a domestically controlled qualified investment entity under this subsection"
    )
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t26/s897/h/4/A">Subparagraph (A) of paragraph (4) '
        'of subsection (h) of section 897 of title 26, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> “<quotedText>'
        f"{replacement}"
        '</quotedText>” after “real estate investment trust”.</content></section>'
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="26"))
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_AFTER_QUOTED_ANCHOR
    assert instr.finding is None
    op = instr.operation
    assert op is not None
    assert op.target == LegalAddress(
        path=(
            ("title", "26"),
            ("section", "897"),
            ("subsection", "h"),
            ("paragraph", "4"),
            ("subparagraph", "A"),
        )
    )
    patch = _patch(instr)
    assert patch.selector.match_text == anchor
    assert patch.replacement == f"{anchor} {replacement}"
    assert RULE_INSERT_AFTER_QUOTED_ANCHOR in op.provenance_tags


def test_insert_after_quoted_anchor_compound_tail_stays_held_out():
    # NEGATIVE: a trailing action cannot be silently dropped after the first
    # quoted phrase pair.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t26/s897/h/4/A">Subparagraph (A) of paragraph (4) '
        'of subsection (h) of section 897 of title 26, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> “<quotedText>New text.</quotedText>” '
        'after “real estate investment trust” and inserting “<quotedText>tail</quotedText>”.'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="26").instructions[0]
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.operation is None
    assert instr.witness_rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID
    assert instr.finding is not None
    assert instr.finding.rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_92_s902_unquoted_item_insert_before_lowers():
    # Real-corpus witness: PL 116-92 §902(93)(A) / 5 U.S.C. §5314.
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        read_plaw,
        read_usc_annual,
    )
    from lawvm.us_federal.source_tree import parse_usc_title_document

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 92)
        before_blob = read_usc_annual(archive, 2018, 5)
    finally:
        archive.close()
    assert blob is not None
    assert before_blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-92",
        enacted="2019-12-20",
        proof_title="5",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s902/93/A")
    )
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_BEFORE_UNQUOTED_ITEM_ANCHOR
    assert instr.finding is not None
    assert instr.finding.rule_id == CONDITIONAL_NO_FORCE_EFFECT_SCOPE_RULE_ID
    assert instr.operation is not None
    assert instr.operation.source is not None
    assert instr.operation.source.legal_status is PENDING_CONDITION_STATUS
    assert CONDITIONAL_NO_FORCE_EFFECT_SCOPE_RULE_ID in instr.operation.provenance_tags
    assert instr.target_address == LegalAddress(
        path=(("title", "5"), ("section", "5314"))
    )
    patch = _patch(instr)
    assert patch.selector.match_text == (
        "Under Secretary of Defense for Acquisition and Sustainment"
    )
    assert patch.replacement == (
        "Under Secretary of Defense for Research and Engineering. "
        "Under Secretary of Defense for Acquisition and Sustainment"
    )
    assert RULE_ITEM_RELATING_DETERMINER_NORMALIZED in instr.operation.provenance_tags

    before_doc = parse_usc_title_document(before_blob, title=5, year="2018")
    before_section = before_doc.section_by_number("5314")
    assert before_section is not None
    outcome = _materialize_one(
        instr.operation,
        before_section.statutory_text,
        before_section=before_section,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert (signal_rule_id, disposition) == ("", "")
    assert (
        "Under Secretary of Defense for Research and Engineering. "
        "Under Secretary of Defense for Acquisition and Sustainment."
        in materialized
    )


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_92_s902_unquoted_item_strike_is_conditional_and_bounded():
    # Real-corpus witness: PL 116-92 §902(93)(B) / 5 U.S.C. §5313.  The
    # sibling (C) no-force note must defer the operation, while the text patch
    # itself remains an exact item-plus-punctuation deletion.
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        read_plaw,
        read_usc_annual,
    )
    from lawvm.us_federal.source_tree import parse_usc_title_document

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 92)
        before_blob = read_usc_annual(archive, 2018, 5)
    finally:
        archive.close()
    assert blob is not None
    assert before_blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-92",
        enacted="2019-12-20",
        proof_title="5",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s902/93/B")
    )
    assert instr.action == "strike"
    assert instr.witness_rule_id == RULE_STRIKE_UNQUOTED_ITEM_ANCHOR
    assert instr.finding is not None
    assert instr.finding.rule_id == CONDITIONAL_NO_FORCE_EFFECT_SCOPE_RULE_ID
    op = instr.operation
    assert op is not None
    assert op.source is not None
    assert op.source.effective == ""
    assert op.source.legal_status is PENDING_CONDITION_STATUS
    assert CONDITIONAL_NO_FORCE_EFFECT_SCOPE_RULE_ID in op.provenance_tags
    assert RULE_ITEM_RELATING_DETERMINER_NORMALIZED in op.provenance_tags
    patch = _patch(instr)
    assert patch.selector.match_text == (
        "Under Secretary of Defense for Research and Engineering."
    )

    before_doc = parse_usc_title_document(before_blob, title=5, year="2018")
    before_section = before_doc.section_by_number("5313")
    assert before_section is not None
    outcome = _materialize_one(op, before_section.statutory_text, before_section=before_section)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert (signal_rule_id, disposition) == ("", "")
    assert "Under Secretary of Defense for Research and Engineering." not in materialized
    assert "Chief Management Officer of the Department of Defense." in materialized


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_113_unquoted_item_insert_after_lowers():
    # Canonical witnesses: PL 114-113 §403(a)(1)–(3) / 2 U.S.C.
    # §905(g)(1)(B), where each new list item follows a prose-described item.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 113)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-113",
        enacted="2015-12-18",
        proof_title="2",
    )
    cases = (
        (
            "/s403/a/1",
            "Retirement Pay and Medical Benefits for Commissioned Officers, Public Health Service",
            False,
        ),
        ("/s403/a/2", "United States Secret Service, DC Annuity", False),
        ("/s403/a/3", "Voluntary Separation Incentive Fund", True),
    )
    for suffix, anchor, normalized in cases:
        instr = next(
            item for item in report.instructions if item.instruction_id.endswith(suffix)
        )
        assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
        assert instr.finding is not None
        assert instr.finding.rule_id == APPLICABILITY_AT_ENACTMENT_RULE_ID
        assert instr.witness_rule_id == RULE_INSERT_AFTER_UNQUOTED_ITEM_ANCHOR
        op = instr.operation
        assert op is not None
        patch = _patch(instr)
        assert patch.selector.match_text == anchor
        assert patch.replacement.startswith(f"{anchor} ")
        assert RULE_INSERT_AFTER_UNQUOTED_ITEM_ANCHOR in op.provenance_tags
        assert (RULE_ITEM_RELATING_DETERMINER_NORMALIZED in op.provenance_tags) is normalized


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_113_quoted_insert_after_plain_anchor_lowers():
    # Canonical witness: PL 114-113 §322(b)(2) / 26 U.S.C. §897(h)(4)(A)(ii).
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 113)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-113",
        enacted="2015-12-18",
        proof_title="26",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s322/b/2")
    )
    assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_INSERT_AFTER_QUOTED_ANCHOR
    op = instr.operation
    assert op is not None
    patch = _patch(instr)
    assert patch.selector.match_text == "real estate investment trust"
    assert patch.replacement.startswith("real estate investment trust ")
    assert RULE_INSERT_AFTER_QUOTED_ANCHOR in op.provenance_tags


def test_insert_after_qualified_quoted_content_payload_checks_leading_label():
    # PL 108-136 §601 uses ``the following new paragraph (1):`` after a quoted
    # phrase anchor. The qualifier is structural evidence, not a second prose
    # operand; the typed payload's leading label must agree before a TEXT_PATCH
    # is emitted.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t10/s2216/d">Section 2216(d) of title 10, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after '
        '“<quotedText>purposes:</quotedText>” the following new paragraph (1):'
        '<quotedContent><paragraph><num value="1">“(1) </num>'
        '<content>For paying the costs.</content></paragraph></quotedContent>.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10"))
    assert instr.witness_rule_id == RULE_INSERT_AFTER_QUOTED_CONTENT
    patch = _patch(instr)
    assert patch.selector.match_text == "purposes:"
    # The nested structural ``num`` carries its source curly-quote marker into
    # the phrase patch; this lowering assertion stays source-faithful while
    # proving the qualified label and payload text were admitted.
    assert patch.replacement is not None
    assert patch.replacement.startswith("purposes:")
    assert "(1) For paying the costs." in patch.replacement

    # A mismatched typed leading label stays a typed residual instead of
    # accepting the source qualifier as authority for a different sibling.
    mismatch = body.replace('value="1">“(1)', 'value="2">“(2)')
    rejected = lower_plaw_amendatory(
        _synthetic_plaw(mismatch), proof_title="10"
    ).instructions[0]
    assert rejected.operation is None
    assert rejected.finding is not None
    assert rejected.finding.rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID

    # A structural qualifier must not make a two-inline-quote phrase swap look
    # like a typed node insert; that unowned shape stays held out as well.
    inline_body = body.replace(
        '<quotedContent><paragraph><num value="1">“(1) </num>'
        '<content>For paying the costs.</content></paragraph></quotedContent>',
        '<quotedText>For paying the costs.</quotedText>',
    )
    inline = lower_plaw_amendatory(
        _synthetic_plaw(inline_body), proof_title="10"
    ).instructions[0]
    assert inline.operation is None
    assert inline.finding is not None
    assert inline.finding.rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl108_136_qualified_insert_after_payload_lowers():
    # Real-corpus witness: PL 108-136 §601 / #instr565 / 10 U.S.C. §2216(d).
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 108, 136)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 108-136",
        enacted="2003-11-24",
        proof_title="10",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("#instr565")
    )
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING
    assert instr.witness_rule_id == RULE_INSERT_AFTER_QUOTED_CONTENT
    assert instr.operation is not None
    assert RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING in instr.operation.provenance_tags
    assert instr.operation.target == LegalAddress(
        path=(("title", "10"), ("section", "2216"), ("subsection", "d"))
    )
    patch = instr.operation.text_patch
    assert patch is not None
    assert patch.selector.match_text == "purposes:"
    assert patch.replacement is not None
    assert "For paying the costs" in patch.replacement


def test_insert_before_quoted_content_payload_lowers_to_typed_phrase_patch():
    # PL 113-291 §594(b)(1)/(3) uses the inverse drafting order: the typed
    # quotedText is the anchor, while the new heading arrives in quotedContent
    # after ``the following``.  The publisher may also omit the serialization
    # space before ``the following``; the typed anchor/payload proof must still
    # own the replay patch.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t5/s5313">Section 5313 of title 5, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> before '
        '“<quotedText>Administrator of the Transportation Security Administration.</quotedText>” '
        'the following:<quotedContent>“(a) Heading.—”</quotedContent>.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="5"))
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_BEFORE_QUOTED_CONTENT
    assert instr.finding is None
    patch = _patch(instr)
    assert patch.selector.match_text == "Administrator of the Transportation Security Administration."
    assert patch.replacement == (
        "(a) Heading.—Administrator of the Transportation Security Administration."
    )

    section = synthetic_usc_section(
        title=5,
        section="5313",
        text="Administrator of the Transportation Security Administration. Existing next line.",
    )
    outcome = _materialize_one(instr.operation, section.statutory_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert (signal_rule_id, disposition) == ("", "")
    assert materialized.startswith(
        "(a) Heading.—Administrator of the Transportation Security Administration."
    )


def test_insert_before_quoted_content_payload_without_following_connector_stays_held_out():
    # NEGATIVE: the before-form still needs the explicit ``the following:``
    # connector. A nearby ``before ... and quotedContent`` shape remains a typed
    # residual rather than being widened into this family.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t5/s5313">Section 5313 of title 5, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> before '
        '“<quotedText>Anchor.</quotedText>” and '
        '<quotedContent>“New text.”</quotedContent>.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="5").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_insert_after_quoted_content_payload_without_following_connector_stays_held_out():
    # NEGATIVE: a nearby insert shape without the explicit "the following:"
    # connector is not absorbed by this payload family. This keeps the surface
    # regex a prefilter and leaves the unsupported operand arrangement visible.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t5/s5313">Section 5313 of title 5, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after '
        '“<quotedText>Different anchor.</quotedText>” and '
        '<quotedContent>“New text.”</quotedContent>.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="5").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_real_pl116_283_excerpt_lowers_insert_after_quoted_content_payload():
    # Exact USLM witness from PL 116-283 §9001(b)(1), 5 U.S.C. §5313.
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s9001b1.xml"), proof_title="5"
    )
    instr = report.instructions[0]
    assert instr.instruction_id.endswith("/s9001/b/1")
    assert instr.witness_rule_id == RULE_INSERT_AFTER_QUOTED_CONTENT
    assert instr.finding is None
    patch = _patch(instr)
    assert patch.selector.match_text.startswith("Administrator of the Transportation")
    assert "Director, Cybersecurity and Infrastructure Security Agency." in patch.replacement


def test_chapter_analysis_insert_lowers_to_typed_finding():
    # "Clerical Amendment.—The analysis for chapter N of title N... is amended by
    # inserting after the item relating to section N the following new item:" —
    # the enacted prose amends the USC CHAPTER TABLE OF SECTIONS (the analysis),
    # not a section body. LawVM has no chapter-analysis node, so the instruction
    # is held out as CHAPTER_ANALYSIS_INSERT_FINDING_RULE_ID rather than absorbed
    # into the generic `insert_after_missing_operands` fallback (which would erase
    # the structural reason: there is no section body to mutate). Source witness:
    # PL 108-21 §603 (18 U.S.C. chapter 110 analysis for §2252A → §2252B).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t18/c110">The analysis for chapter 110 of title 18, United '
        'States Code</ref>, is <amendingAction type="amend">amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after the item relating '
        'to section 2252A the following new item: '
        '“<quotedText>2252B. Misleading domain names on the Internet.</quotedText>”.'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    # Held out as a typed finding (not accepted as an op).
    assert instr.instruction_status != "accepted"
    assert instr.finding is not None
    assert instr.finding.rule_id == "us_amendatory_chapter_analysis_insert"
    # Critical: must NOT erode into the generic insert_after_missing_operands bucket,
    # which would hide the recognised structural reason behind a generic message.
    assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_chapter_analysis_insert_the_following_after_form_lowers_to_typed_finding():
    # Variant drafting order: "inserting the following after the item relating
    # to section N:" — the connector "the following" precedes the anchor. Same
    # family, same typed finding. Source witness: PL 108-293 §1(b) (14 U.S.C.
    # chapter 13 analysis for §516 → §517 travel-card-management row).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t14/c13">The chapter analysis for chapter 13 of title 14, '
        'United States Code</ref>, is <amendingAction type="amend">amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> the following after the '
        'item relating to section 516: '
        '“<quotedText>517. Travel card management.</quotedText>”.'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.instruction_status != "accepted"
    assert instr.finding is not None
    assert instr.finding.rule_id == "us_amendatory_chapter_analysis_insert"


def test_chapter_analysis_insert_related_to_variant_lowers_to_typed_finding():
    # The enacted table-of-sections spelling in PL 116-30 §2(b) is past tense:
    # ``the item related to section 3316``. It is still the same editorial
    # chapter-analysis object, so it must retain the dedicated residual rather
    # than eroding into generic insert-after missing-operands accounting.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t40/c33">The table of sections at the beginning of '
        'chapter 33 of title 40, United States Code</ref> is '
        '<amendingAction type="amend">amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after the item '
        'related to section 3316 the following new item: '
        '“<quotedText>3318. Lactation room in public buildings.</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="40").instructions[0]
    assert instr.instruction_status != "accepted"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == CHAPTER_ANALYSIS_INSERT_FINDING_RULE_ID
    assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_chapter_analysis_related_to_classifier_does_not_fire_inside_payload():
    # NEGATIVE: the same words inside an inserted statutory phrase are not an
    # editorial table anchor. The router must not let payload prose manufacture
    # a chapter-analysis residual.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547">Section 547 of title 11, United States Code</ref> '
        'is amended by <amendingAction type="insert">inserting</amendingAction> '
        '“item related to section 3316” after “existing anchor”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.finding is None or (
        instr.finding.rule_id != CHAPTER_ANALYSIS_INSERT_FINDING_RULE_ID
    )


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_30_related_to_chapter_analysis_insert_lowers_to_typed_finding():
    # Canonical source witness: PL 116-30 §2(b), the exact past-tense spelling
    # that previously fell into us_amendatory_insert_after_missing_operands.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 30)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, statute_id="PL 116-30", proof_title="40")
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s2/b")
    )
    assert instr.instruction_status == "unsupported"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == CHAPTER_ANALYSIS_INSERT_FINDING_RULE_ID


def test_chapter_analysis_redesignate_item_lowers_to_typed_finding():
    # Editorial table-of-sections row relabel: the source names no statutory
    # node, so this must not become a section/unit RENUMBER. Source witness:
    # PL 114-94 §11306(b)(2)(A).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t49/c249">The table of contents for chapter 249 of title '
        '49, United States Code</ref> is <amendingAction type="amend">amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> the item '
        'relating to section 24904 as relating to section 24903;'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="49").instructions[0]
    assert instr.action == "chapter_analysis_redesignate"
    assert instr.instruction_status == "unsupported"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == CHAPTER_ANALYSIS_REDESIGNATE_FINDING_RULE_ID
    assert instr.finding.rule_id != UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


def test_chapter_analysis_redesignate_classifier_does_not_fire_on_statutory_unit():
    # NEGATIVE: an ordinary subsection relabel is legal-state structure, not an
    # editorial table row, and remains owned by the canonical redesignation parser.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t49/s24904">Section 24904 of title 49, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsection (a) as subsection (b);</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="49").instructions[0]
    assert instr.action == "redesignate"
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.operation.witness_rule_id == us_amendatory.RULE_REDESIGNATE


def test_sentence_redesignate_lowers_to_typed_finding():
    # Sentence ordinals are editorial positions, not stable source labels. The
    # source names no addressable sentence subjects, so this structural family
    # must remain a typed residual rather than inventing three RENUMBER targets.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t19/s527">Section 527 of title 19, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> the '
        'three sentences as subparagraphs (A), (B), and (C), respectively, and '
        'indenting accordingly;</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="19").instructions[0]
    assert instr.action == "sentence_redesignate"
    assert instr.instruction_status == "unsupported"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SENTENCE_REDESIGNATE_FINDING_RULE_ID
    assert instr.finding.rule_id != UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


def test_sentence_redesignate_classifier_does_not_fire_on_labelled_range():
    # NEGATIVE: an explicitly labelled paragraph range remains owned by the
    # canonical cross-kind redesignation parser.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t19/s527">Section 527 of title 19, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        'paragraphs (1) through (3) as subparagraphs (A) through (C), respectively;'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="19").instructions[0]
    assert instr.action == "redesignate"
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.operation.witness_rule_id == RULE_REDESIGNATE_RANGE_CROSS_KIND


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_113_sentence_redesignate_lowers_to_typed_finding():
    # Archive witness: PL 114-113 §527(1). The three sentence subjects have no
    # stable labels for a LegalAddress, so the source lane remains unsupported.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 113)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-113",
        enacted="2015-12-18",
        proof_title="19",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s527/1")
    )
    assert instr.action == "sentence_redesignate"
    assert instr.instruction_status == "unsupported"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SENTENCE_REDESIGNATE_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_94_table_of_contents_redesignate_lowers_to_typed_finding():
    # Archive witness: PL 114-94 §11306(b)(2)(A). The chapter table row is an
    # editorial aggregate, so no statutory operation is emitted.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 94)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-94",
        enacted="2015-12-04",
        proof_title="49",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s11306/b/2/A")
    )
    assert instr.action == "chapter_analysis_redesignate"
    assert instr.instruction_status == "unsupported"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == CHAPTER_ANALYSIS_REDESIGNATE_FINDING_RULE_ID


def test_chapter_table_insert_lowers_to_typed_finding():
    # A title's TABLE OF CHAPTERS is an editorial aggregate, not a statutory
    # section node. Preserve the unsupported lane as its own finding instead of
    # treating the quoted chapter-list row as a section-body insertion. Source
    # witness: PL 116-283 §1081(a)(1) (title 10 table of chapters).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        # The chapter href is only a resolvable container witness for this
        # editorial aggregate; it must not become a statutory mutation target.
        '<ref href="/us/usc/t10/c203">The table of chapters at the beginning of subtitle A '
        'of title 10, United States Code</ref> is amended by '
        '<amendingAction type="insert">inserting</amendingAction> before the item '
        'relating to chapter 20 the following new item: '
        '“<quotedText>19. Cyber Matters 391.</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.instruction_status != "accepted"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == CHAPTER_TABLE_INSERT_FINDING_RULE_ID
    assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_real_pl116_283_excerpt_chapter_table_insert_lowers_to_typed_finding():
    # Real-style USLM witness from PL 116-283 §1081(a)(1). The chapter-list row
    # remains a typed residual because no statutory table-of-chapters node exists.
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s1081a1.xml"), proof_title="10"
    )
    instr = next(
        i for i in report.instructions if i.instruction_id.endswith("/s1081/a/1")
    )
    assert instr.instruction_status != "accepted"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == CHAPTER_TABLE_INSERT_FINDING_RULE_ID


def test_chapter_table_insert_classifier_does_not_fire_on_section_item_shape():
    # NEGATIVE: a nearby TABLE OF CHAPTERS phrase whose item anchor names a
    # section belongs to the existing chapter-analysis family, not this new
    # chapter-list residual. The surface classifier must not widen its scope.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/c203">The table of chapters at the beginning of title 10</ref> '
        'is amended by <amendingAction type="insert">inserting</amendingAction> before '
        'the item relating to section 20 the following new item: '
        '“<quotedText>20A. Nearby row.</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.finding is not None
    assert instr.finding.rule_id != CHAPTER_TABLE_INSERT_FINDING_RULE_ID


def test_subchapter_insert_lowers_to_typed_residual():
    # A whole-subchapter placement cannot be represented by the section/sub-unit
    # splice kernel. Source witness: PL 116-283 §8215(c)(2), which inserts a new
    # subchapter after subchapter I of title 10 chapter 82.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/c82">Chapter 82 of title 10, United States Code</ref> '
        'is amended by <amendingAction type="insert">inserting</amendingAction> after '
        'subchapter I the following new subchapter: '
        '“<quotedText>Subchapter II—Advanced matters.</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.instruction_status != "accepted"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SUBCHAPTER_INSERT_FINDING_RULE_ID
    assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_subpart_insert_lowers_to_typed_residual():
    # A whole-subpart placement has the same non-section representability
    # boundary. Source witness: PL 116-283 §1841(a)(1)(B), which inserts a new
    # subpart after subpart D of title 10 part V.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/ptV">Part V of title 10, United States Code</ref> '
        'is amended by <amendingAction type="insert">inserting</amendingAction> after '
        'subpart D the following new subpart: '
        '“<quotedText>Subpart E—Cyber matters.</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.instruction_status != "accepted"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SUBPART_INSERT_FINDING_RULE_ID
    assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_real_pl116_283_subchapter_insert_lowers_to_typed_residual():
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s8215c2.xml"), proof_title="10"
    )
    instr = next(
        i for i in report.instructions if i.instruction_id.endswith("/s8215/c/2")
    )
    assert instr.instruction_status != "accepted"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SUBCHAPTER_INSERT_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_283_bare_subchapter_redesignation_lowers():
    # Canonical witness: PL 116-283 §8215(c)(1), which renumbers subchapter II
    # to III under chapter 25 of title 14. The neighboring §8215(c)(2) fixture
    # remains a separate, editorial subchapter-insert residual.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 283)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="14")
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s8215/c/1")
    )
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.witness_rule_id == RULE_REDESIGNATE_SUBCHAPTER
    assert instr.operation.target == LegalAddress(
        path=(("title", "14"), ("chapter", "25"), ("subchapter", "II"))
    )
    assert instr.operation.destination == LegalAddress(
        path=(("title", "14"), ("chapter", "25"), ("subchapter", "III"))
    )


def test_real_pl116_283_subpart_insert_lowers_to_typed_residual():
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s1841a1B.xml"), proof_title="10"
    )
    instr = next(
        i for i in report.instructions if i.instruction_id.endswith("/s1841/a/1/B")
    )
    assert instr.instruction_status != "accepted"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SUBPART_INSERT_FINDING_RULE_ID


def test_structural_container_classifier_does_not_fire_on_section_node_insert():
    # NEGATIVE: an ordinary paragraph node insertion remains owned by the
    # existing node-splice family; the new container residual must not widen it.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref> '
        'is amended by <amendingAction type="insert">inserting</amendingAction> after '
        'paragraph (1) the following new paragraph: '
        '<quotedContent><paragraph><num value="2">“(2) New node.</num>'
        '<content>Body.</content></paragraph></quotedContent>.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_INSERT_NODE_AFTER


def test_unanchored_subsection_range_insert_lowers_to_typed_residual():
    # A child range without an explicit anchor must not become an add-at-end
    # append to the host section. Source witness: PL 116-283 §1055(b)(1)(B),
    # which inserts new subsections (a) through (e) into 10 U.S.C. §8932.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/s8932">Section 8932 of title 10, United States Code</ref> '
        'is amended by <amendingAction type="insert">inserting</amendingAction> the '
        'following new subsections (a) through (e): '
        '<quotedContent><subsection><num value="a">“(a) First.</num>'
        '<content>First body.</content></subsection></quotedContent>.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.instruction_status != "accepted"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SUBSECTION_RANGE_INSERT_FINDING_RULE_ID


def test_real_pl116_283_unanchored_subsection_range_insert_lowers_to_typed_residual():
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s1055b1B.xml"), proof_title="10"
    )
    instr = next(
        i for i in report.instructions if i.instruction_id.endswith("/s1055/b/1/B")
    )
    assert instr.instruction_status != "accepted"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SUBSECTION_RANGE_INSERT_FINDING_RULE_ID


def test_unanchored_subsection_range_payload_direction_word_does_not_hijack_family():
    # A direction word in the quoted child body is enacted payload, not an
    # ``insert after`` anchor.  The classifier must keep the source on the
    # registered unanchored-range residual rather than routing it through the
    # generic missing-operands bucket.  This mirrors the canonical PL 116-283
    # §1055(b)(1)(B) payload, which says ``the day before`` inside subsection (b).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/s8932">Section 8932 of title 10, United States Code</ref> '
        'is amended by <amendingAction type="insert">inserting</amendingAction> the '
        'following new subsections (a) through (e): '
        '<quotedContent><subsection><num value="a">“(a) First.</num>'
        '<content>Continue the program in existence on the day before enactment.</content>'
        '</subsection></quotedContent>.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.action == "add_at_end"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SUBSECTION_RANGE_INSERT_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_283_archive_unanchored_subsection_range_keeps_typed_family():
    # Canonical archive witness: the full PL 116-283 payload contains several
    # ``before`` words inside the quoted subsections.  Those words must not
    # change the action family or erase the existing typed residual.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 283)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="10")
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s1055/b/1/B")
    )
    assert instr.action == "add_at_end"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SUBSECTION_RANGE_INSERT_FINDING_RULE_ID


def test_unanchored_subsection_range_classifier_does_not_fire_on_single_subsection():
    # NEGATIVE: a single new subsection is not the unanchored range family; the
    # range classifier must not widen to every subsection insert.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/s8932">Section 8932 of title 10, United States Code</ref> '
        'is amended by <amendingAction type="insert">inserting</amendingAction> the '
        'following new subsection (a): '
        '<quotedContent><subsection><num value="a">“(a) First.</num>'
        '<content>First body.</content></subsection></quotedContent>.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.finding is None or (
        instr.finding.rule_id != SUBSECTION_RANGE_INSERT_FINDING_RULE_ID
    )


def test_nested_anchor_new_section_insert_normalizes_to_host_section_insert():
    # The nested paragraph/subsection wording identifies where the new section is
    # placed, while the typed §4502 catchline identifies the created node. Once the
    # source host and payload prove those two subjects, the lowerer admits a typed
    # section INSERT but keeps a strict-rejectable finding for the normalization.
    # Source witness: PL 116-283 §1856(d).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/s4501">Section 4501 of title 10, United States Code</ref> '
        'is amended by <amendingAction type="insert">inserting</amendingAction> after '
        'paragraph (1) of subsection (a) of section 4501, as transferred and '
        'redesignated by subsection (c), the following new section: '
        '<quotedContent><section><num value="4502">“§ 4502. New matter.</num>'
        '<content>Text.</content></section></quotedContent>.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.instruction_status == "accepted"
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_INSERT_NESTED_SECTION_AFTER_HOST
    assert instr.witness_rule_id == RULE_INSERT_NESTED_SECTION_AFTER_HOST
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.INSERT
    assert op.anchor == LegalAddress(path=(("title", "10"), ("section", "4501")))
    assert op.target == LegalAddress(path=(("title", "10"), ("section", "4502")))
    assert op.payload is not None
    assert op.payload.text.lstrip("“").startswith("§ 4502.")
    assert RULE_INSERT_NESTED_SECTION_AFTER_HOST in op.provenance_tags


def test_real_pl116_283_nested_anchor_new_section_insert_lowers_to_host_section_insert():
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s1856d.xml"), proof_title="10"
    )
    instr = next(
        i for i in report.instructions if i.instruction_id.endswith("/s1856/d")
    )
    assert instr.instruction_status == "accepted"
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_INSERT_NESTED_SECTION_AFTER_HOST
    assert instr.witness_rule_id == RULE_INSERT_NESTED_SECTION_AFTER_HOST
    assert instr.operation is not None
    assert instr.operation.anchor == LegalAddress(
        path=(("title", "10"), ("section", "4501"))
    )
    assert instr.operation.target == LegalAddress(
        path=(("title", "10"), ("section", "4502"))
    )
    assert instr.operation.payload is not None
    assert instr.operation.payload.text.lstrip("“").startswith("§ 4502.")


def test_nested_anchor_new_section_insert_rejects_host_target_mismatch():
    # NEGATIVE / no target hijacking: the nested prose names §4501, but the typed
    # source ref resolves §4500. The proof gate must preserve the residual rather
    # than retargeting the operation to the convenient prose match.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/s4500">Section 4500 of title 10, United States Code</ref> '
        'is amended by <amendingAction type="insert">inserting</amendingAction> after '
        'paragraph (1) of subsection (a) of section 4501 of title 10 the following new section: '
        '<quotedContent><section><num value="4502">“§ 4502. New matter.</num>'
        '<content>Text.</content></section></quotedContent>.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.instruction_status != "accepted"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == NESTED_SECTION_INSERT_FINDING_RULE_ID


def test_nested_anchor_classifier_does_not_fire_on_flat_section_anchor():
    # NEGATIVE: a flat section-anchor insert is handled by the existing
    # table/node families; the nested-anchor residual must not widen to it.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/c203">Chapter 203 of title 10, United States Code</ref> '
        'is amended by <amendingAction type="insert">inserting</amendingAction> after '
        'section 3062 the following new section: '
        '<quotedContent><section><num value="3063">“§ 3063. New matter.</num>'
        '<content>Text.</content></section></quotedContent>.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.finding is None or (
        instr.finding.rule_id != NESTED_SECTION_INSERT_FINDING_RULE_ID
    )


def test_insert_punct_word_anchor_lowers_comma_after_quoted_to_phrase_swap():
    # "by inserting a comma after '<X>'" — a phrase-swap whose INSERTED operand
    # is a punctuation WORD (not a quoted literal). The first quoted text is the
    # anchor; the punctuation char is joined after it. Source witness: PL 108-173
    # §1813 ("by inserting a comma after '1813'") and PL 108-193 §1 ("by
    # inserting a comma after 'fraud'"). Without the punct-word recognizer the
    # instruction silently falls to `us_amendatory_insert_after_missing_operands`
    # (only one quoted operand; no two-quoted swap available).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> a comma after '
        '“<quotedText>1813</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.witness_rule_id == RULE_INSERT_PUNCT_WORD_ANCHOR
    patch = _patch(instr)
    assert patch.selector.match_text == "1813"
    assert patch.selector.occurrence == 0
    assert patch.replacement == "1813,"


def test_insert_punct_word_anchor_em_dash_after_quoted_lowers():
    # "by inserting an em dash after 'X'" — the inserted operand is the WORD
    # "an em dash", mapping to the U+2014 character. Source witness: PL 108-136
    # §1251 ("by inserting an em dash after 'NATIONAL SECURITY SPACE FUND'")
    # and similar forms across the NDAA amendatory stream. Verifies the broader
    # operand vocabulary (em dash, closing parenthesis, closing quotation mark).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> an em dash after '
        '“<quotedText>NATIONAL SECURITY SPACE FUND</quotedText>”; and'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.witness_rule_id == RULE_INSERT_PUNCT_WORD_ANCHOR
    patch = _patch(instr)
    assert patch.selector.match_text == "NATIONAL SECURITY SPACE FUND"
    assert patch.replacement == "NATIONAL SECURITY SPACE FUND\u2014"


def test_insert_punct_word_anchor_before_quoted_lowers_to_insert_before():
    # "by inserting a closing parenthesis before 'X'" — BEFORE direction variant.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> a closing parenthesis before '
        '“<quotedText>2008</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.witness_rule_id == RULE_INSERT_PUNCT_WORD_ANCHOR
    patch = _patch(instr)
    assert patch.selector.match_text == "2008"
    assert patch.replacement == ")2008"

    section = synthetic_usc_section(
        title=11,
        section="547",
        text="(b) The 2008 program applies.",
    )
    outcome = _materialize_one(
        instr.operation,
        section.statutory_text,
        before_section=section,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == "(b) The )2008 program applies."


def test_compound_punct_word_children_lower_in_source_order_as_one_group():
    # PL 115-72 §1005(b)(1)(B)(i) carries two direct item children under one
    # subclause.  Each child owns its own typed quotedText anchor and comma
    # insertion; the parent must not be treated as a two-quoted phrase swap.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction">'
        '<num value="1">SEC. 1. </num><content>'
        '<ref href="/us/usc/t11/s1228/b/1/B/i">Section 1228(b)(1)(B)(i) of title 11, '
        'United States Code</ref> is amended by '
        '<amendingAction type="amend">amending</amendingAction>—</content>'
        '<subclause identifier="/us/pl/116/900/s1/I"><num value="I">(I) </num>'
        '<chapeau>in the matter preceding paragraph (1)—</chapeau>'
        '<item identifier="/us/pl/116/900/s1/I/aa"><num value="aa">(aa) </num>'
        '<content>by <amendingAction type="insert">inserting</amendingAction> a comma '
        'after “<quotedText>all debts provided for by the plan</quotedText>”; and</content>'
        '</item><item identifier="/us/pl/116/900/s1/I/bb"><num value="bb">(bb) </num>'
        '<content>by <amendingAction type="insert">inserting</amendingAction> a comma '
        'after “<quotedText>allowed under section 503 of this title</quotedText>”.</content>'
        '</item></subclause></section>'
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.witness_rule_id == RULE_COMPOUND_PUNCTUATION_INSERT
    assert instr.action == "insert_after"
    ops = tuple(op for op in (instr.operation, *instr.extra_operations) if op is not None)
    assert len(ops) == 2
    assert [op.op_id.rsplit("#", 1)[-1] for op in ops] == ["aa", "bb"]
    assert [op.text_patch.selector.match_text for op in ops if op.text_patch is not None] == [
        "all debts provided for by the plan",
        "allowed under section 503 of this title",
    ]
    assert [op.text_patch.replacement for op in ops if op.text_patch is not None] == [
        "all debts provided for by the plan,",
        "allowed under section 503 of this title,",
    ]
    assert len({op.group_id for op in ops}) == 1
    assert all(RULE_COMPOUND_PUNCTUATION_INSERT in op.provenance_tags for op in ops)


def test_compound_punct_word_children_hold_out_mixed_action_family():
    # Negative: one sibling is a strike, not a typed punctuation insertion.
    # The candidate remains visible as a named residual; the generic two-operand
    # branch must not reinterpret the siblings as one phrase replacement.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction">'
        '<num value="1">SEC. 1. </num><content>'
        '<ref href="/us/usc/t11/s1228">Section 1228 of title 11</ref> is amended by '
        '<amendingAction type="amend">amending</amendingAction>—</content>'
        '<subclause identifier="/us/pl/116/900/s1/I"><num value="I">(I) </num>'
        '<item identifier="/us/pl/116/900/s1/I/aa"><num value="aa">(aa) </num>'
        '<content>by <amendingAction type="insert">inserting</amendingAction> a comma '
        'after “<quotedText>alpha</quotedText>”; and</content></item>'
        '<item identifier="/us/pl/116/900/s1/I/bb"><num value="bb">(bb) </num>'
        '<content>by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>beta</quotedText>”.</content></item></subclause></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == COMPOUND_PUNCTUATION_INSERT_FINDING_RULE_ID


def test_insert_node_after_section_with_paren_qualifier_lowers_to_insert_op():
    # "inserting after section 5 (11 U.S.C. 2103a) the following: <block>" — the
    # parenthetical qualifier between the anchor label and "the following"
    # previously blocked the regex and the instruction silently fell to
    # `us_amendatory_insert_after_missing_operands`. The qualifier is now
    # tolerated as a single parenthesised group. Source witness: PL 108-148
    # §302 (11 U.S.C. 2103a → new §2103b Watershed Forestry Assistance Program).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s2103a">Section 5 of the Cooperative Forestry '
        'Assistance Act of 1978 (11 U.S.C. 2103a)</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="insert">inserting</amendingAction> after section 5 '
        '(11 U.S.C. 2103a) the following:'
        '<quotedContent><section><num value="6">“SEC. 6. WATERSHED FORESTRY ASSISTANCE '
        'PROGRAM.</num><content>(a) Definition of Nonindustrial Private Forest Land.—In '
        "this section, the term 'nonindustrial private forest land' means...</content>"
        '</section></quotedContent>.</content></section>'
    )
    report = lower_plaw_amendatory(
        _synthetic_plaw_with_title("To amend title 11, United States Code, ...", body)
    )
    instr = report.instructions[0]
    # Critical: must lower to a typed INSERT op (RULE_INSERT_NODE_AFTER), not
    # fall into the generic insert_after_missing_operands bucket.
    assert instr.witness_rule_id == RULE_INSERT_NODE_AFTER
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.INSERT
    # Anchor: target IS section 2103a itself (the parent of section 5 in title:16).
    # When address.path[-1][0] == "section" (here: s2103a), the anchor_addr is
    # the resolved target (the section being inserted after), NOT
    # ``title:11/section:2103a/section:5`` (which would nest a section inside a section).
    assert op.anchor == LegalAddress(path=(("title", "11"), ("section", "2103a")))


def test_insert_node_after_section_of_such_title_lowers_to_anchored_insert():
    # PL 116-92 §§3012–3022 use the relative title qualifier between the
    # section anchor and ``the following new section``.  The qualifier is
    # source context only; the typed ref and quotedContent catchline still own
    # the anchor and the created section identity.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/ch169/schV">Subchapter V of chapter 169 '
        'of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after section 2890 '
        'of such title, as added by section 3011, the following new section:'
        '<quotedContent><section><num value="2890a">“§ 2890a. Chief Housing Officer</num>'
        '<content>A new section.</content></section></quotedContent>.</content></section>'
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(
            _synthetic_plaw_with_title(
                "To amend title 10, United States Code, and for other purposes.",
                body,
            ),
            proof_title="10",
        )
    )
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_NODE_AFTER
    assert instr.operation is not None
    assert instr.operation.anchor == LegalAddress(
        path=(
            ("title", "10"),
            ("subchapter", "V"),
            ("section", "2890"),
        )
    )
    assert instr.operation.target == LegalAddress(
        path=(("title", "10"), ("section", "2890a"))
    )
    assert instr.operation.payload is not None
    assert "Chief Housing Officer" in instr.operation.payload.text


def test_insert_node_after_section_of_such_title_without_payload_stays_residual():
    # The surface qualifier alone must not authorize a node insertion.  Without
    # the typed quotedContent payload the existing missing-operands finding is
    # retained, even though the bounded node-anchor recognizer matches.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/ch169/schV">Subchapter V of chapter 169 '
        'of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after section 2890 '
        'of such title, as added by section 3011, the following new section: '
        '“§ 2890a. Chief Housing Officer”.</content></section>'
    )
    instr = lower_plaw_amendatory(
        _synthetic_plaw_with_title(
            "To amend title 10, United States Code, and for other purposes.",
            body,
        ),
        proof_title="10",
    ).instructions[0]
    assert instr.operation is None
    assert instr.instruction_status == us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.witness_rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID
    assert instr.finding is not None
    assert instr.finding.rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_insert_node_after_consisting_of_lowers_to_anchored_section_insert():
    # ``after section 713 a new section 714 consisting of`` carries both
    # sibling labels in the chapeau.  The typed section payload must agree with
    # the created label before the operation crosses the legal-state waist.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/ch41">Chapter 41 of title 10, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="insert">inserting</amendingAction> after section 713 '
        'a new section 714 consisting of—'
        '<quotedContent><section><num value="714">“§ 714. Senior leaders</num>'
        '<content>(a) Protection authority.</content></section></quotedContent>.</content>'
        '</section>'
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(
            _synthetic_plaw_with_title(
                "To amend title 10, United States Code, and for other purposes.",
                body,
            ),
            proof_title="10",
        )
    )
    assert instr.action == "insert_after"
    assert instr.witness_rule_id == RULE_INSERT_NODE_AFTER_CONSISTING
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.INSERT
    assert op.anchor == LegalAddress(
        path=(("title", "10"), ("chapter", "41"), ("section", "713"))
    )
    assert op.target == LegalAddress(
        path=(("title", "10"), ("chapter", "41"), ("section", "714"))
    )
    assert op.payload is not None
    assert op.payload.children[0].label == "714"
    assert RULE_INSERT_NODE_AFTER_CONSISTING in op.provenance_tags


def test_insert_node_after_consisting_of_requires_matching_payload_label():
    # NEGATIVE / guard-liveness: the source-created label and typed payload
    # catchline disagree, so the chapeau is retained as a residual rather than
    # minting a section with an invented identity.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/ch41">Chapter 41 of title 10, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="insert">inserting</amendingAction> after section 713 '
        'a new section 714 consisting of—'
        '<quotedContent><section><num value="715">“§ 715. Wrong section</num>'
        '<content>(a) Protection authority.</content></section></quotedContent>.</content>'
        '</section>'
    )
    instr = lower_plaw_amendatory(
        _synthetic_plaw_with_title(
            "To amend title 10, United States Code, and for other purposes.",
            body,
        ),
        proof_title="10",
    ).instructions[0]
    assert instr.action == "insert_after"
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.operation is None
    assert instr.witness_rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID
    assert instr.finding is not None
    assert instr.finding.rule_id == INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_insert_node_after_consisting_prefilter_does_not_cross_generic_payload():
    # NEGATIVE / route guard: a normal ``the following`` section insert whose
    # body merely mentions the words ``a new section ... consisting of`` stays
    # with the ordinary node-insert family; the split prefilters may not reach
    # through the generic payload and reclassify it.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/ch41">Chapter 41 of title 10, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="insert">inserting</amendingAction> after section 713 '
        'the following new section:'
        '<quotedContent><section><num value="714">“§ 714. Senior leaders</num>'
        '<content>The heading describes a new section 715 consisting of a separate '
        'example.</content></section></quotedContent>.</content>'
        '</section>'
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(
            _synthetic_plaw_with_title(
                "To amend title 10, United States Code, and for other purposes.",
                body,
            ),
            proof_title="10",
        )
    )
    assert instr.witness_rule_id == RULE_INSERT_NODE_AFTER


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_328_consisting_of_section_inserts_lower():
    # Canonical witnesses: PL 114-328 §§952(c)(1), 1241(k)(1), and 1251(a),
    # which place new title-10 sections after explicit section siblings.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 328)
        assert blob is not None
        codification_payloads: dict[str, USCodificationBodyPayload] = {}
        for reference in extract_codification_text_references(blob):
            congress, number = reference.underlying_statute_id.removeprefix(
                "PL "
            ).split("-", 1)
            underlying_blob = read_plaw(archive, int(congress), int(number))
            assert underlying_blob is not None
            payload = build_codification_body_payload(
                reference,
                source_statute_id="PL 114-328",
                underlying_data=underlying_blob,
            )
            assert payload is not None
            codification_payloads[reference.source_instruction_id] = payload
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-328",
        enacted="2016-12-23",
        proof_title="10",
        codification_body_payloads=codification_payloads,
    )
    cases = (
        ("/s952/c/1", "41", "713", "714"),
        ("/s1241/k/1", "16", "349", "350"),
        ("/s1251/a", "16", "385", "386"),
    )
    for suffix, chapter, anchor, new in cases:
        instr = next(
            item for item in report.instructions if item.instruction_id.endswith(suffix)
        )
        assert instr.instruction_status is us_amendatory.USInstructionStatus.ACCEPTED
        if suffix == "/s1241/k/1":
            # This new section's body is a typed join from the cited PL 113-291
            # subsection range; the accepted operation retains that evidence.
            assert instr.finding is not None
            assert instr.finding.rule_id == RULE_CODIFICATION_TEXT_FROM_UNDERLYING_ACT
        else:
            assert instr.finding is None
        assert instr.witness_rule_id == RULE_INSERT_NODE_AFTER_CONSISTING
        op = instr.operation
        assert op is not None
        assert op.anchor == LegalAddress(
            path=(("title", "10"), ("chapter", chapter), ("section", anchor))
        )
        assert op.target == LegalAddress(
            path=(("title", "10"), ("chapter", chapter), ("section", new))
        )


def test_insert_node_before_section_with_redesignated_paren_qualifier_lowers():
    # "by inserting before section N (as so redesignated and transferred under
    # subsection (1)) the following: <block>" — BEFORE direction with a
    # parenthetical redesignation-and-transfer qualifier that contains NESTED
    # parens ("subsection (1)"). The qualifier AND the nested parens must be
    # tolerated so the regex reaches "the following". Source witness: PL 108-375
    # §1074 (Defense Base Closure and Realignment Act — section redesignation
    # before which a new section is spliced).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/s2482">Section 2482 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> before section 2482 '
        '(as so redesignated and transferred under subsection (1)) the following new '
        'section:<quotedContent><section><num value="2481">“§ 2481. Existence of defense '
        'commissary system and exchange stores system</num><content>(a) In General.—The '
        'Secretary of Defense shall operate a defense commissary system.</content>'
        '</section></quotedContent>.</content></section>'
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(
            _synthetic_plaw_with_title("To amend title 10, United States Code, ...", body),
            proof_title="10",
        )
    )
    # The new BEFORE direction is recorded in a distinct rule id so the audit
    # trail preserves the enacted directional intent.
    assert instr.witness_rule_id == RULE_INSERT_NODE_BEFORE
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.INSERT
    assert op.anchor == LegalAddress(path=(("title", "10"), ("section", "2482")))
    # The new section's address is derived from the payload's catchline.
    assert op.target == LegalAddress(path=(("title", "10"), ("section", "2481")))


def test_insert_node_before_subsection_lowers_to_insert_op():
    # "by inserting before paragraph (2) (as so redesignated) the following new
    # paragraph: <block>" — BEFORE direction at SUB-SECTION granularity. The
    # compiler carries the explicit anchor and direction into a typed INSERT;
    # the dry-run prepends the payload to the located anchor span. Source witness:
    # PL 108-285 §507 (Doug Bereuter Single Family Housing Loan Guarantee Act
    # insert), with the same drafting shape also present in PL 116-283 §347(a)(3).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> before paragraph (2) '
        '(as so redesignated) the following new paragraph:'
        '<quotedContent><paragraph><num value="1">“(1) Short title.</num>'
        "<content>This subsection may be cited as the 'X Act'.</content>"
        '</paragraph></quotedContent>; and</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_INSERT_NODE_BEFORE
    assert instr.operation is not None
    assert instr.operation.anchor == LegalAddress(
        path=(
            ("title", "11"),
            ("section", "547"),
            ("subsection", "b"),
            ("paragraph", "2"),
        )
    )


def test_real_pl116_283_excerpt_lowers_insert_before_subsection_payload():
    # Exact USLM witness from PL 116-283 §347(a)(3), 10 U.S.C. §118. The source
    # inserts new subsections (a)–(c) before the existing subsection (d); the
    # operation must retain that directional anchor rather than becoming a
    # generic missing-operands residual.
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s347a3.xml"), proof_title="10"
    )
    instr = next(
        i for i in report.instructions if i.instruction_id.endswith("/s347/a/3")
    )
    assert instr.instruction_status == "accepted"
    assert instr.witness_rule_id == RULE_INSERT_NODE_BEFORE
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.operation.anchor == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "118"),
            ("subsection", "d"),
        )
    )
    assert instr.operation.payload is not None
    assert instr.operation.payload.text.startswith("(a)")


def test_insert_after_table_of_sections_lowers_to_catchline_targeted_section_insert():
    # The table is an editorial placement anchor, but the quoted payload names a
    # statutory section. Preserve both facts: the chapter remains ``anchor`` and
    # the payload catchline owns the new section target. Source witness: PL 116-283
    # §1807(b)(1), chapter 203 of title 10.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/c203">Chapter 203 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after the table of '
        'sections the following new section:'
        '<quotedContent><section><num value="3062">“§ 3062. </num>'
        '<heading>Regulations</heading><content>“The Secretary shall prescribe '
        'regulations to carry out this chapter.</content></section>”</quotedContent>.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(
            _synthetic_plaw_with_title("To amend title 10, United States Code", body),
            proof_title="10",
        )
    )
    assert instr.witness_rule_id == RULE_INSERT_AFTER_TABLE_OF_SECTIONS
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.INSERT
    assert op.anchor == LegalAddress(path=(("title", "10"), ("chapter", "203")))
    assert op.target == LegalAddress(path=(("title", "10"), ("section", "3062")))
    outcome = _materialize_one(op, "", before_section=synthetic_usc_section(
        title=10, section="3062", text=""
    ))
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == "The Secretary shall prescribe regulations to carry out this chapter."


def test_real_pl116_283_excerpt_lowers_insert_after_table_of_sections():
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s1807b1.xml"), proof_title="10"
    )
    instr = next(
        i for i in report.instructions if i.instruction_id.endswith("/s1807/b/1")
    )
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_INSERT_AFTER_TABLE_OF_SECTIONS
    assert instr.operation is not None
    assert instr.operation.anchor == LegalAddress(
        path=(("title", "10"), ("chapter", "203"))
    )
    assert instr.operation.target == LegalAddress(
        path=(("title", "10"), ("section", "3062"))
    )


def test_insert_after_table_of_sections_without_catchline_stays_typed_residual():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/c203">Chapter 203 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after the table of '
        'sections the following new section:'
        '<quotedContent><section><heading>Missing catchline</heading>'
        '<content>The destination is not enacted by this payload.</content>'
        '</section></quotedContent>.</content></section>'
    )
    report = lower_plaw_amendatory(
        _synthetic_plaw_with_title("To amend title 10, United States Code", body),
        proof_title="10",
    )
    instr = report.instructions[0]
    assert instr.instruction_status != "accepted"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == (
        INSERT_AFTER_TABLE_OF_SECTIONS_MISSING_CATCHLINE_FINDING_RULE_ID
    )
    assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_sentence_anchor_insert_lowers_to_typed_finding():
    # "by inserting after the first sentence the following: '<X>'" — the anchor
    # is a SENTENCE by ordinal name. A sentence's offset in the rendered text
    # is editorial (AGENTS.md §2.1); LawVM cannot deterministically locate a
    # sentence boundary from prose alone. The instruction is held out as
    # `SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID` rather than guessed into a
    # phrase-swap op. Source witness: PL 108-173 §1813 (Medicare subclause-list
    # inserts, 42 U.S.C. 1395l(a)(1)) and 60+ similar instructions across the
    # NDAA amendatory stream.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after the first sentence '
        'the following: “<quotedText>, including related investigative costs</quotedText>”.'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.instruction_status != "accepted"
    assert instr.finding is not None
    assert instr.finding.rule_id == SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID
    # Critical: must NOT erode into the generic insert_after_missing_operands
    # bucket, which would hide the recognized structural reason behind a generic
    # message.
    assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_sentence_anchor_insert_in_paragraph_lowers_to_typed_finding():
    # "by inserting after the first sentence in paragraph (2) the following new
    # paragraph: <block>" — same family, with the "in paragraph (N)" qualifier.
    # Source witness: PL 108-136 §1001 (10 U.S.C. 2884 contract-guarantee
    # inserts).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after the first sentence '
        'in paragraph (2) the following new paragraph: '
        '<quotedContent><paragraph><num value="3">“(3) New paragraph.</num>'
        "<content>Body text of the new paragraph.</content>"
        '</paragraph></quotedContent>; and</content></section>'
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.finding is not None
    assert instr.finding.rule_id == SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID


def test_sentence_anchor_insert_with_leading_following_stays_typed_finding():
    # PL 116-94 §104(f)(2)(B) places ``the following`` before the sentence
    # anchor.  The source still names a rendered sentence boundary, so this is
    # a typed residual, not a guessed phrase patch.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t42/s1181/c/3">Paragraph 3 of section 1181 of title 42, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="insert">inserting</amendingAction> the following '
        'after the first sentence: “<quotedText>Any member appointed to fill a vacancy.'
        '</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.instruction_status != "accepted"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID
    assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_94_leading_following_sentence_insert_stays_typed_finding():
    # Canonical witness: PL 116-94 §104(f)(2)(B), whose payload itself contains
    # additional ``before``/``after`` words that must not change the sentence
    # boundary classification.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 94)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="5")
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s104/f/2/B")
    )
    assert instr.instruction_status != "accepted"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID
    assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_sentence_position_between_sentences_insert_lowers_to_typed_finding():
    # "inserting between the third and fourth sentences the following: '<X>'" —
    # the anchor is a sentence interval by ordinal name. LawVM cannot faithfully
    # locate that interval at section-text granularity, so it must remain a typed
    # sentence-anchor insert finding rather than erode into the generic
    # insert_after_missing_operands bucket. Source witness: AIA §2(k)(1) on
    # 35 U.S.C. §32.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t35/s32">Section 32 of title 35, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> between the third '
        "and fourth sentences the following: "
        "“<quotedText>A proceeding under this section shall be commenced timely.</quotedText>”."
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="35")
    instr = report.instructions[0]
    assert instr.instruction_status != "accepted"
    assert instr.finding is not None
    assert instr.finding.rule_id == SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID
    assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_sentence_scoped_punct_word_insert_lowers_to_typed_finding():
    # PL 117-58 §11525(i) / 23 U.S.C. §140(a): "in the third sentence, by
    # inserting a comma after 'Secretary'." The operands are otherwise complete
    # enough for the punct-word phrase-swap recognizer, but the source scope is a
    # sentence ordinal. Do not lower it as a section-level first "Secretary"
    # replacement.
    body = (
        '<section identifier="/us/pl/117/58/dA/tI/stE/s11525/i" role="instruction">'
        "<num>(i)</num><content>"
        '<ref href="/us/usc/t23/s140/a">Section 140(a) of title 23, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction>, in the third sentence, by '
        '<amendingAction type="insert">inserting</amendingAction> a comma after '
        "“<quotedText>Secretary</quotedText>”."
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23")
    instr = report.instructions[0]

    assert instr.instruction_status != "accepted"
    assert instr.finding is not None
    assert instr.finding.rule_id == SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID
    assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID
    assert not report.operations()


def test_noncanonical_sentence_anchor_insert_forms_stay_typed_findings():
    # Real PL 116-260 witnesses use both noncanonical orders:
    # ``inserting the following third sentence following such second sentence``
    # and ``inserting before the period at the end of the first sentence``.
    # Neither sentence boundary is a typed section-text selector, so both must
    # remain on the existing sentence-anchor residual instead of the generic
    # missing-operands lane.
    forms = (
        "the following third sentence following such second sentence: "
        '“<quotedText>For services furnished on or after January 1, 2022, this paragraph applies.</quotedText>”.',
        "before the period at the end of the first sentence "
        '“<quotedText>, or whether a facility is a rural emergency hospital.</quotedText>”.',
    )
    for clause in forms:
        body = (
            '<section identifier="/us/pl/116/900/s1"><num>1.</num><content>'
            '<ref href="/us/usc/t11/s1395aa">Section 1864 of title 11, United States Code</ref>, '
            '<amendingAction type="amend">is amended</amendingAction> by '
            f'<amendingAction type="insert">inserting</amendingAction> {clause}'
            "</content></section>"
        )
        instr = lower_plaw_amendatory(
            _synthetic_plaw(body), proof_title="11"
        ).instructions[0]
        assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
        assert instr.operation is None
        assert instr.finding is not None
        assert instr.finding.rule_id == SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID
        assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_sentence_relative_insert_forms_stay_typed_findings():
    # Archive witnesses place the sentence relation after the quoted insertion
    # (``before the period of the first/second sentence``) or omit quote marks
    # around a plain-word anchor (``in the third sentence ... after physician``).
    # All three remain sentence-position residuals rather than section-level
    # phrase patches.
    forms = (
        (
            '<ref href="/us/usc/t42/s254c/e/1">Section 254c(e)(1) of title 42, '
            'United States Code</ref> is amended by '
            '<amendingAction type="insert">inserting</amendingAction> '
            '“<quotedText>, through community engagement and evidence-based models'
            '</quotedText>” before the period of the first sentence.',
        ),
        (
            '<ref href="/us/usc/t42/s254c/g/1">Section 254c(g)(1) of title 42, '
            'United States Code</ref> is amended by '
            '<amendingAction type="insert">inserting</amendingAction> '
            '“<quotedText>, including activities related to care coordination'
            '</quotedText>” before the period in the second sentence.',
        ),
        (
            '<ref href="/us/usc/t42/s1395n/a">Section 1395n(a) of title 42, '
            'United States Code</ref> is amended, in the third sentence, by '
            '<amendingAction type="insert">inserting</amendingAction> a comma after '
            'physician.',
        ),
    )
    for (clause,) in forms:
        body = (
            '<section identifier="/us/pl/116/900/s1"><num>1.</num><content>'
            f"{clause}</content></section>"
        )
        instr = lower_plaw_amendatory(
            _synthetic_plaw(body), proof_title="42"
        ).instructions[0]
        assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
        assert instr.operation is None
        assert instr.finding is not None
        assert instr.finding.rule_id == SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID
        assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_sentence_relative_phrase_payload_does_not_hijack_quoted_insert():
    # A sentence-relative phrase inside the inserted payload is not an action
    # descriptor. The quote-aware suffix scan must leave this ordinary swap
    # executable.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num>1.</num><content>'
        '<ref href="/us/usc/t11/s101">Section 101 of title 11, United States Code</ref> '
        'is amended by <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>before the period of the first sentence</quotedText>” after '
        '“<quotedText>anchor</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.action == "insert_after"
    assert instr.operation is not None
    assert instr.finding is None


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_136_sentence_relative_inserts_stay_typed_findings():
    # Canonical witnesses: PL 116-136 §§3213(2)(A)(ii), 3213(4)(A)(i), and
    # 3708(b)(2), whose sentence-relative insert forms previously fell into the
    # generic insert-after missing-operands bucket.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 136)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-136",
        enacted="2020-03-27",
        proof_title="42",
    )
    for suffix in (
        "/dA/tIII/stA/ptII/sptB/s3213/2/A/ii",
        "/dA/tIII/stA/ptII/sptB/s3213/4/A/i",
        "/dA/tIII/stD/s3708/b/2",
    ):
        instr = next(
            item for item in report.instructions if item.instruction_id.endswith(suffix)
        )
        assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
        assert instr.operation is None
        assert instr.finding is not None
        assert instr.finding.rule_id == SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID


def test_flush_sentence_insert_after_stays_typed_finding():
    # ``flush sentence`` names an unlabeled source-tree continuation rather than
    # a typed sibling. Do not turn ``after clause (ii)`` into a child INSERT
    # whose payload identity is invented from the sentence prose. Source
    # witness: PL 116-260 §117(a) / 42 U.S.C. 1395x(iii)(3)(C).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s1395x/iii/3/C">Section 1861(iii)(3)(C) of the '
        'Social Security Act (11 U.S.C. 1395x(iii)(3)(C))</ref> is amended by '
        '<amendingAction type="insert">inserting</amendingAction> after clause (ii) '
        'the following flush sentence: “<quotedText>Clause (ii) shall not apply '
        'to a self-administered drug or biological.</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.action == "insert_after"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == FLUSH_SENTENCE_FINDING_RULE_ID
    assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_flush_sentence_strike_stays_typed_finding():
    # ``striking the flush sentence after subparagraph (B)`` has no exact text
    # operand and no typed child identity. Preserve it as a source-owned
    # residual instead of falling through to target-unresolved/struck-unit
    # guessing. Source witness: PL 116-260 §204(b)(1)(B).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s1395x/iii/3">Section 1861(iii)(3) of the '
        'Social Security Act (11 U.S.C. 1395x(iii)(3))</ref> is amended by '
        '<amendingAction type="delete">striking</amendingAction> the flush sentence '
        'after subparagraph (B).'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.action == "strike"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == FLUSH_SENTENCE_FINDING_RULE_ID
    assert instr.finding.rule_id != STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID


def test_flush_sentence_payload_text_does_not_hijack_quoted_insert():
    # The phrase is enacted payload here, not an action-prefix descriptor. The
    # prefix-fenced classifier must leave the ordinary typed phrase swap alone.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s101">Section 101 of title 11, United States Code</ref> '
        'is amended by <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>flush sentence</quotedText>” after '
        '“<quotedText>anchor</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.operation is not None
    assert instr.finding is None


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_260_flush_sentence_shapes_stay_typed_findings():
    # Canonical witnesses: §117(a)'s insert-after flush sentence and
    # §204(b)(1)(B)'s strike of a flush sentence. Both retain their exact
    # source-owned residual instead of the generic missing-operands buckets.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 260)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-260",
        enacted="2020-12-27",
        proof_title="42",
    )
    inserted = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/dCC/tI/stB/s117/a")
    )
    assert inserted.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert inserted.operation is None
    assert inserted.finding is not None
    assert inserted.finding.rule_id == FLUSH_SENTENCE_FINDING_RULE_ID
    assert inserted.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID

    struck = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/dCC/tII/s204/b/1/B")
    )
    # This source instruction also lacks a codified target in the title-42
    # resolver, so the target gate correctly retains the more fundamental
    # target-unresolved receipt. The synthetic resolved-target strike test above
    # pins the flush-sentence family once the target proof exists.
    assert struck.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert struck.operation is None
    assert struck.finding is not None
    assert struck.finding.rule_id == TARGET_UNRESOLVED_FINDING_RULE_ID


def test_flush_matter_strike_stays_typed_finding():
    # ``striking the flush matter following paragraph (7)`` names an unlabeled
    # source-tree continuation rather than a typed child or exact text span.
    # Preserve that boundary instead of letting the generic no-quoted strike
    # lane widen the paragraph target or delete a neighboring sibling.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t32/s105/a">Section 105(a) of title 32, United States '
        "Code</ref> is amended by "
        '<amendingAction type="delete">striking</amendingAction> the flush matter '
        "following paragraph (7)."
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="32").instructions[0]
    assert instr.action == "strike"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == FLUSH_MATTER_FINDING_RULE_ID
    assert instr.finding.rule_id != STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID


def test_flush_matter_context_does_not_hijack_quoted_swap():
    # ``flush matter`` can describe the location of an ordinary quoted swap.
    # Requiring ``striking`` immediately before the descriptor keeps that
    # contextual mention on the typed quote lane.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s101">Section 101 of title 11, United States Code</ref> '
        "is amended by, in the flush matter following paragraph (7), by "
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old phrase</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new phrase</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.action == "strike_insert"
    assert instr.operation is not None
    assert instr.finding is None


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_92_flush_matter_strike_stays_typed_finding():
    # Canonical witness: PL 116-92 §517(a)(3) / 32 U.S.C. §105(a).
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 92)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-92",
        enacted="2019-12-20",
        proof_title="32",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/dA/tV/stB/s517/a/3")
    )
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == FLUSH_MATTER_FINDING_RULE_ID
    assert instr.finding.rule_id != STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID


def test_terminal_punctuation_strike_stays_typed_finding():
    # A pure ``striking the period at the end`` clause names a rendered-text
    # endpoint but supplies no exact old literal or typed child scope.  It must
    # remain a residual rather than deleting whichever period happens to be
    # last in the enclosing section.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/s1043">Section 1043 of title 10, United States '
        "Code</ref> is amended by "
        '<amendingAction type="delete">striking</amendingAction> the period at '
        "the end."
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.action == "strike"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == TERMINAL_PUNCTUATION_STRIKE_FINDING_RULE_ID
    assert instr.finding.rule_id != STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID


def test_terminal_punctuation_phrase_payload_does_not_hijack_quoted_swap():
    # The words ``period at the end`` are enacted text when they are inside the
    # quoted old operand; only the action-prefix descriptor is a residual.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s101">Section 101 of title 11, United States Code</ref> '
        'is amended by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>period at the end</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>period in the middle</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.action == "strike_insert"
    assert instr.operation is not None
    assert instr.finding is None


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_92_terminal_punctuation_strikes_stay_typed_findings():
    # Canonical witnesses: PL 116-92 §§1665(c)(1)(D)(ii)(I) and 1731(a)(35).
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 92)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-92",
        enacted="2019-12-20",
        proof_title="10",
    )
    for suffix in (
        "/dA/tXVI/stD/s1665/c/1/D/ii/I",
        "/dA/tXVII/stB/s1731/a/35",
    ):
        instr = next(
            item for item in report.instructions if item.instruction_id.endswith(suffix)
        )
        assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
        assert instr.operation is None
        assert instr.finding is not None
        assert instr.finding.rule_id == TERMINAL_PUNCTUATION_STRIKE_FINDING_RULE_ID


def test_positional_word_strike_insert_stays_typed_finding():
    # PL 116-283 §1812(g)(2)(D)(i): the source supplies only a rendered-text
    # ordinal (the first three words), not a typed old literal. Do not replace
    # an arbitrary first phrase in the resolved section.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/s3226/a/ii/3">Section 3226(a)(ii)(3) of title 10, '
        'United States Code</ref> is amended by '
        '<amendingAction type="delete">striking</amendingAction> the first three words '
        'and <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>Program Manager and Contracting Officer.</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.action == "strike_insert"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == POSITIONAL_WORD_STRIKE_FINDING_RULE_ID
    assert instr.finding.rule_id != STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID


def test_positional_word_heading_strike_stays_typed_finding():
    # Heading/table wording does not provide a body-text selector either. The
    # source-owned ordinal remains a strict-rejectable residual.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/s8702">Section 8702 of title 10, United States Code</ref> '
        'is amended by <amendingAction type="delete">striking</amendingAction> '
        'the last two words of the subsection heading.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.action == "strike"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == POSITIONAL_WORD_STRIKE_FINDING_RULE_ID
    assert instr.finding.rule_id != STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID


def test_positional_word_payload_text_does_not_hijack_quoted_swap():
    # The ordinal words are enacted text here, not an action-prefix descriptor.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s101">Section 101 of title 11, United States Code</ref> '
        'is amended by <amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>the first three words</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>the replacement</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.operation is not None
    assert instr.finding is None


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_283_positional_word_strikes_stay_typed_findings():
    # Canonical PL 116-283 witnesses cover a strike-insert phrase and two
    # heading/table positional strikes; all retain the same residual family.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 283)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-283",
        enacted="2021-01-01",
        proof_title="10",
    )
    for suffix in (
        "/dA/tXVIII/stB/s1812/g/2/D/i",
        "/dA/tXVIII/stA/s1807/b/2/B",
        "/dA/tXVIII/stJ/s1876/c/1",
    ):
        instr = next(
            item for item in report.instructions if item.instruction_id.endswith(suffix)
        )
        assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
        assert instr.operation is None
        assert instr.finding is not None
        assert instr.finding.rule_id == POSITIONAL_WORD_STRIKE_FINDING_RULE_ID


def test_dashed_section_anchor_insert_stays_held_out_without_placement_proof():
    # PL 116-260 §113 / 42 U.S.C. 300gg et seq. uses a dashed section anchor and
    # a ``SEC.`` payload catchline.  The current node-splice parser deliberately
    # does not widen its executable label grammar until the nonpositive target
    # and created-section identity are proved together.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num>1.</num><content>'
        '<ref href="/us/usc/t11/s101">Section 101 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after section 2799A–2 '
        'the following new section:<quotedContent><section><num value="2799A-3">'
        '“SEC. 2799A-3. New section.</num><content>New text.</content></section>'
        '</quotedContent>.</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.action == "insert_after"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == DASHED_SECTION_INSERT_FINDING_RULE_ID
    assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_strike_after_punctuation_tail_stays_typed_residual():
    # PL 116-260 §329(a)(1)(C)(i) says ``striking all after the semicolon and
    # inserting 'and'``.  This is a punctuation-bounded tail mutation, not a
    # quoted-old/quoted-new replacement; no replay op may be minted until the
    # exact tail endpoint is represented by a typed selector.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num>1.</num><content>'
        '<ref href="/us/usc/t15/s636">Section 636 of title 15, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> all after the semicolon and '
        '<amendingAction type="insert">inserting</amendingAction> “<quotedText>and</quotedText>”.'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="15").instructions[0]
    assert instr.action == "strike_insert"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_AFTER_PUNCTUATION_TAIL_FINDING_RULE_ID
    assert instr.finding.rule_id != STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID


def test_strike_insert_structural_payload_after_quoted_phrase_stays_text_patch():
    # PL 117-58 §11310 / 23 U.S.C. §102: the inserted operand opens with a
    # structural label "(b)", but the source instruction is still "in subsection
    # (a), in the second sentence, by striking 'Nothing in this subsection' and
    # inserting the following". The quoted phrase, not subsection (a), is the
    # mutation boundary.
    body = (
        '<section identifier="/us/pl/117/58/dA/tI/stC/s11310/a/2" role="instruction">'
        "<num>(2)</num><content>"
        '<ref href="/us/usc/t23/s102/a">Section 102(a) of title 23, United States Code</ref>, '
        "in the second sentence, is amended by "
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>Nothing in this subsection</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> the following: '
        '<quotedContent><subsection><num value="b">“(b) </num>'
        "<heading>Savings Provision</heading>"
        "<content>.—Nothing in this section”</content></subsection></quotedContent>."
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23"))

    assert instr.witness_rule_id == RULE_STRIKE_INSERT
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.TEXT_PATCH
    assert str(op.target) == "title:23/section:102/subsection:a"
    assert op.payload is None
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "Nothing in this subsection"
    assert op.text_patch.replacement == "(b) Savings Provision.—Nothing in this section"
    assert RULE_RECONSTITUTED_TARGET_LABEL not in op.provenance_tags


def test_strike_insert_heading_body_duplicate_anchor_selects_body_occurrence():
    # PL 117-58 §11129(2)(A) / 23 U.S.C. §109(o): before text has both the
    # subsection heading word and body-start word: "Non-NHS Projects.—Projects".
    # The structural inserted payload ends with "Projects", proving the strike
    # targets the body-start occurrence, not the heading token.
    body = (
        '<section identifier="/us/pl/117/58/dA/tI/stA/s11129/2/A" role="instruction">'
        "<num>(A)</num><content>"
        '<ref href="/us/usc/t23/s109/o">Section 109(o) of title 23, United States Code</ref> '
        "is amended by "
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>Projects</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction>:'
        '<quotedContent><subparagraph><num value="A">“(A) </num>'
        "<heading>In general</heading>"
        "<content>.—Projects”</content></subparagraph></quotedContent>."
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23"))

    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.TEXT_PATCH
    assert str(op.target) == "title:23/section:109/subsection:o"
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "Projects"
    assert op.text_patch.selector.occurrence == 1
    assert op.text_patch.replacement == "(A) In general.—Projects"
    assert HEADING_BODY_DUPLICATE_ANCHOR_OCCURRENCE_PROVENANCE in op.provenance_tags


def test_paragraph_heading_body_source_sibling_selects_body_occurrence():
    """A typed heading/body sibling pair carries the body occurrence witness."""
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction">'
        '<num>1.</num><content><paragraph identifier="/us/pl/116/900/s1/1">'
        '<num>(1)</num><chapeau><ref href="/us/usc/t10/s1449/b/2">'
        'Section 1449(b)(2) of title 10, United States Code</ref> '
        '<amendingAction type="amend">is amended</amendingAction>—'
        "</chapeau>"
        '<subparagraph identifier="/us/pl/116/900/s1/1/A"><num>(A)</num><content>'
        'in the paragraph heading, '
        '<amendingAction type="insert">by inserting</amendingAction> '
        '“<quotedText>or crsc</quotedText>” after '
        '“<quotedText>retired pay</quotedText>”.</content></subparagraph>'
        '<subparagraph identifier="/us/pl/116/900/s1/1/B"><num>(B)</num><content>'
        '<amendingAction type="insert">by inserting</amendingAction> '
        '“<quotedText>or combat-related special compensation</quotedText>” after '
        '“<quotedText>from retired pay</quotedText>”.</content></subparagraph>'
        "</paragraph></content></section>"
    )
    lowered = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    heading_instr = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/1/A")
    )
    body_instr = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/1/B")
    )
    heading_op = heading_instr.operation
    body_op = body_instr.operation
    assert heading_op is not None and heading_op.text_patch is not None
    assert heading_op.text_patch.selector.occurrence == 0
    assert RULE_PARAGRAPH_BODY_ANCHOR_OCCURRENCE not in heading_op.provenance_tags
    assert body_op is not None and body_op.text_patch is not None
    assert body_op.text_patch.selector.occurrence == 1
    assert RULE_PARAGRAPH_BODY_ANCHOR_OCCURRENCE in body_op.provenance_tags


def test_unqualified_paragraph_insert_without_heading_sibling_keeps_first_occurrence():
    """A plain paragraph insert has no source witness for occurrence 1."""
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction">'
        "<num>1.</num><content>"
        '<ref href="/us/usc/t10/s1449/b/2">Section 1449(b)(2) of title 10, '
        'United States Code</ref> is amended by '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>or combat-related special compensation</quotedText>” after '
        '“<quotedText>from retired pay</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    )
    op = instr.operation
    assert op is not None and op.text_patch is not None
    assert op.text_patch.selector.occurrence == 0
    assert RULE_PARAGRAPH_BODY_ANCHOR_OCCURRENCE not in op.provenance_tags

    heading_body = body.replace(
        "is amended by ",
        "is amended, in the paragraph heading, by ",
    )
    heading_instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(heading_body), proof_title="10")
    )
    heading_op = heading_instr.operation
    assert heading_op is not None
    assert heading_op.text_patch is not None
    assert heading_op.text_patch.selector.occurrence == 0
    assert RULE_PARAGRAPH_BODY_ANCHOR_OCCURRENCE not in heading_op.provenance_tags


def test_insert_quoted_after_term_each_place_lowers_to_phrase_swap():
    # "by inserting '<X>' after the term '<Y>' each place such term appears" —
    # the SECOND operand (the term anchor) is wrapped in a <term> element in
    # the PLAW XML (NOT a <quotedText>), so the existing two-quoted-operand
    # phrase swap misses it and the instruction silently falls to
    # `us_amendatory_insert_after_missing_operands`. The typed recognizer
    # extracts both operands from raw_text and lowers as a phrase swap with
    # the typed each-occurrence encoding (occurrence = -1, mode = Auto; the
    # core materializer interprets that pair as ALL). Source witness: PL 111-31
    # §107 ("by inserting 'tobacco
    # products,' after the term 'devices,' each place such term appears").
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t21/s373">Section 373 of title 21, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>tobacco products,</quotedText>” after the term '
        '“<term>devices,</term>” each place such term appears.'
        "</content></section>"
    )
    # This witness targets Title 21, while the starter shard's default proof
    # scope is Title 11; pass the explicit title so the scope guard does not
    # (correctly) classify the instruction as out of scope.
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="21")
    )
    assert instr.witness_rule_id == RULE_INSERT_AFTER
    patch = _patch(instr)
    assert patch.selector.match_text == "devices,"
    # Each-place directs all-occurrence application.  The core carrier keeps
    # the legacy ``occurrence=-1`` encoding with ``occurrence_mode="Auto"``;
    # the materializer interprets that pair as ALL (core/ir.py).
    assert patch.selector.occurrence == -1
    assert patch.selector.occurrence_mode == "Auto"
    # Replacement is "devices," + " " + "tobacco products," = "devices, tobacco products,"
    # (the comma ends a token, so a separating space is rendered at the junction).
    assert patch.replacement == "devices, tobacco products,"


def test_insert_quoted_after_term_each_place_replays_all_occurrences():
    """The typed each-place selector must reach the section materializer.

    This is the source-witnessed PL 111-31 §107 shape with a synthetic Title 21
    §373 body containing two occurrences.  It guards against lowering the term
    form correctly but accidentally applying only the first occurrence at replay.
    """
    body = (
        '<section identifier="/us/pl/111/31/s107" role="instruction"><num>107.</num>'
        "<content>"
        '<ref href="/us/usc/t21/s373">Section 373 of title 21, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>tobacco products,</quotedText>” after the term '
        '“<term>devices,</term>” each place such term appears.'
        "</content></section>"
    )
    report = lower_plaw_amendatory(
        _synthetic_plaw(body),
        statute_id="PL 111-31",
        enacted="2010-06-22",
        proof_title="21",
    )
    instr = _accepted_instr(report)
    assert instr.operation is not None
    section = synthetic_usc_section(
        title=21,
        section="373",
        text="The term devices, applies; devices, may also be used.",
    )

    outcome = _materialize_one(
        instr.operation,
        section.statutory_text,
        before_section=section,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == (
        "The term devices, tobacco products, applies; "
        "devices, tobacco products, may also be used."
    )


def test_insert_quoted_after_designation_lowers_to_typed_finding():
    # "by inserting '<X>' after the subsection designation" — the anchor is a
    # structural sub-unit's DESIGNATOR (the "(a)" / "(1)" label outside the
    # running prose). LawVM's TEXT_REPLACE matches against BODY text only;
    # the designator is the labelled enumerator, not a substring. Inserting a
    # heading/catchline "after the designation" is a node-structure edit, not
    # a phrase swap. Held out as `DESIGNATION_ANCHOR_INSERT_FINDING_RULE_ID`.
    # Source witness: PL 108-136 §516 ("by inserting 'Decennial Review of
    # Exempted Operational Files.—' after the subsection designation (as
    # designated by subparagraph (B))").
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>Decennial Review of Exempted Operational Files.—</quotedText>” '
        'after the subsection designation.'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.instruction_status != "accepted"
    assert instr.finding is not None
    assert instr.finding.rule_id == DESIGNATION_ANCHOR_INSERT_FINDING_RULE_ID
    assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_insert_quoted_after_enumerator_lowers_to_typed_designation_finding():
    # ``after the enumerator`` is the compact source synonym for a structural
    # designation anchor. It cannot be represented by a body-text selector.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t16/s669c">Section 669c of title 16, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>Apportionment of Revenues From Pistols, Revolvers, Bows, and Arrows.—'
        '</quotedText>” after the enumerator;'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="16").instructions[0]
    assert instr.instruction_status != "accepted"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == DESIGNATION_ANCHOR_INSERT_FINDING_RULE_ID
    assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_94_after_enumerator_stays_typed_designation_finding():
    # Canonical witness: PL 116-94 §501(d)(1)(A) uses the compact enumerator
    # wording, which must not become a section-body phrase patch.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 94)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="5")
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s501/d/1/A")
    )
    assert instr.instruction_status != "accepted"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == DESIGNATION_ANCHOR_INSERT_FINDING_RULE_ID
    assert instr.finding.rule_id != INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID


def test_strike_insert_punctuation_word_lowers_to_text_replace():
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>, or</quotedText>" and '
        '<amendingAction type="insert">inserting</amendingAction> a semicolon.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.action == "strike_insert_punct_word"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_PUNCT_WORD
    patch = _patch(instr)
    assert patch.selector.match_text == ", or"
    assert patch.selector.occurrence == -1
    assert patch.replacement == ";"


def test_strike_insert_punctuation_word_honors_explicit_occurrence():
    # PL 116-92 §7122 uses the typed occurrence phrase between the quoted old
    # operand and ``and inserting``.  The existing default remains last-place;
    # this source-owned ordinal must instead select the first occurrence and
    # carry the explicit-occurrence provenance into the operation.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s9214">Section 104 of the North Korea Sanctions '
        'and Policy Enhancement Act (11 U.S.C. 9214)</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>or</quotedText>” the first place it appears and '
        '<amendingAction type="insert">inserting</amendingAction> a comma.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(
            _synthetic_plaw_with_title(
                "To amend title 11, United States Code, and for other purposes.",
                body,
            ),
            proof_title="11",
        )
    )
    assert instr.action == "strike_insert_punct_word"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_PUNCT_WORD
    assert instr.operation is not None
    patch = _patch(instr)
    assert patch.selector.match_text == "or"
    assert patch.selector.occurrence == 0
    assert patch.selector.occurrence_mode == "Auto"
    assert EXPLICIT_TEXT_OCCURRENCE_PROVENANCE in instr.operation.provenance_tags
    assert patch.replacement == ","

    section = synthetic_usc_section(
        title=11,
        section="9214",
        text="(d) or one; or two.",
    )
    outcome = _materialize_one(instr.operation, section.statutory_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == "(d) , one; or two."


def test_strike_insert_punctuation_word_honors_each_place_scope():
    # PL 118-159 §1701(a)(23)(A) / 10 U.S.C. §1558 says to replace the doubled
    # comma at *each* occurrence.  The punctuation-word family must carry that
    # source-owned mutation scope into the typed selector rather than retaining
    # only one occurrence.
    body = (
        '<section identifier="/us/pl/118/159/dA/tXVII/s1701/a/23/A">'
        '<num value="A">(A) </num><content>'
        '<ref href="/us/usc/t10/s1558">Section 1558 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>,,</quotedText>” each place it appears and '
        '<amendingAction type="insert">inserting</amendingAction> a comma; and'
        '</content></section>'
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(
            _synthetic_plaw_with_title(
                "To amend title 10, United States Code, and for other purposes.",
                body,
            ),
            proof_title="10",
        )
    )
    assert instr.action == "strike_insert_punct_word"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_PUNCT_WORD
    patch = _patch(instr)
    assert patch.selector.match_text == ",,"
    assert patch.selector.occurrence == -1
    assert patch.selector.occurrence_mode == "Auto"
    assert EACH_PLACE_APPLIES_RULE_ID in instr.operation.provenance_tags
    assert patch.replacement == ","

    section = synthetic_usc_section(
        title=10,
        section="1558",
        text="(a) One,, two,, and three.",
    )
    outcome = _materialize_one(
        instr.operation,
        section.statutory_text,
        before_section=section,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == "(a) One, two, and three."


def test_strike_insert_punctuation_word_rejects_unbounded_each_place_tail():
    # A nearby prose extension is not owned by the bounded recognizer.  Do not
    # accept the punctuation prefix and silently drop the trailing condition.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num>1.</num><content>'
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>,,</quotedText>” each place it appears in the following sentence and '
        '<amendingAction type="insert">inserting</amendingAction> a comma.'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.action == "strike_insert"
    assert instr.witness_rule_id == STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID


def test_strike_insert_punctuation_word_malformed_occurrence_stays_residual():
    # Nearby wording outside the canonical occurrence grammar must not acquire
    # punctuation-word replay authority through a loose substring match.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>or</quotedText>” at the first place it appears and '
        '<amendingAction type="insert">inserting</amendingAction> a comma.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.action == "strike_insert"
    assert instr.witness_rule_id == STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID


def test_strike_punct_word_anchor_lowers_and_replays():
    # PL 116-283 §1807(c)(3)(A)(iii): "striking the colon after 'funds' and
    # inserting a period".  The old punctuation is a prose word, while the
    # quoted phrase supplies the exact text anchor.
    body = (
        '<section identifier="/us/pl/116/283/s1807/c/3/A/iii" role="instruction">'
        "<num>(iii)</num><content>"
        '<ref href="/us/usc/t10/s2303/a">Section 2303(a) of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the colon after '
        '“<quotedText>funds</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> a period; and'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(
            _synthetic_plaw(body),
            statute_id="PL 116-283",
            enacted="2021-01-01",
            proof_title="10",
        )
    )
    assert instr.action == "strike_insert_punct_word_anchor"
    assert instr.witness_rule_id == RULE_STRIKE_PUNCT_WORD_ANCHOR
    assert instr.operation is not None
    patch = _patch(instr)
    assert patch.selector.match_text == "funds:"
    assert patch.selector.occurrence == 0
    assert patch.replacement == "funds."

    section = synthetic_usc_section(
        title=10,
        section="2303",
        text="(a) The source of funds: must be documented.",
    )
    outcome = _materialize_one(
        instr.operation,
        section.statutory_text,
        before_section=section,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == "(a) The source of funds. must be documented."


def test_strike_punct_word_anchor_does_not_consume_a_compound_tail():
    # A recognizable punctuation-anchor prefix followed by another amendment
    # must stay out of this single-patch family; otherwise the secondary action
    # would disappear from the accounting surface.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the colon after '
        '“<quotedText>funds</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> a period, and by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>other</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.action == "strike_insert"
    assert instr.witness_rule_id != RULE_STRIKE_PUNCT_WORD_ANCHOR
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == STRIKE_PUNCT_WORD_ANCHOR_COMPOUND_FINDING_RULE_ID


def test_sentence_strike_emits_typed_not_section_representable_finding():
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the second sentence.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.action == "strike"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SENTENCE_STRIKE_FINDING_RULE_ID


def test_heading_strike_emits_typed_not_section_representable_finding():
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the subsection heading.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == HEADING_STRIKE_FINDING_RULE_ID


def test_heading_terminal_period_strike_without_comma_is_typed_finding():
    # PL 116-260 §107(d)(3)(A): ``in the heading by striking the period at the
    # end`` is a heading-surface edit, not a body TEXT_PATCH.  The no-comma form
    # must stay on the existing heading finding rather than generic no-anchor.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t49/s44740">Section 44740 of title 49, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> in the heading '
        'by <amendingAction type="delete">striking</amendingAction> the period at the end.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="49").instructions[0]
    assert instr.action == "strike"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == HEADING_STRIKE_FINDING_RULE_ID


def test_heading_strike_insert_emits_heading_finding_not_generic_missing_operands():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t42/s17196">Section 17196 of title 42, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the section heading and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>organization and administration of programs</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.action == "strike_insert"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == HEADING_STRIKE_FINDING_RULE_ID
    assert instr.finding.rule_id != STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID

    # A nearby body phrase swap remains executable; the heading fence must not
    # classify a quoted operand that merely contains heading-like words.
    nearby = body.replace(
        "striking</amendingAction> the section heading",
        'striking</amendingAction> “<quotedText>old heading</quotedText>”',
    )
    nearby_instr = lower_plaw_amendatory(
        _synthetic_plaw(nearby), proof_title="42"
    ).instructions[0]
    assert nearby_instr.operation is not None
    assert nearby_instr.finding is None


def test_heading_insert_emits_typed_not_section_representable_finding():
    body = (
        '<section identifier="/us/pl/117/263/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/s8026">Section 8026 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> '
        'the following after the heading: '
        '“<quotedText>or amphibious force structure and capability</quotedText>”. '
        'Section heading.—The heading of such section is amended by inserting '
        '“<quotedText>or amphibious force structure and capability</quotedText>” '
        'after “<quotedText>aviation</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.action == "insert_after"
    assert instr.operation is None
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.finding is not None
    assert instr.finding.rule_id == HEADING_INSERT_FINDING_RULE_ID


def test_compact_section_heading_insert_emits_typed_not_section_representable_finding():
    # PL 117-58 §40332(a)(1): the Statutes-at-Large compact spelling places the
    # heading qualifier before the action (``in the section heading, by
    # inserting ...``).  It must not fall through to a body anchor patch.
    body = (
        '<section identifier="/us/pl/117/58/dD/tIII/stD/s40332/a/1">'
        "<num>(1)</num><content>"
        '<ref href="/us/usc/t42/s15882">Section 15882 of title 42, United States Code</ref>, '
        'in the section heading, by '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>incentives</quotedText>” after '
        '“<quotedText>improvement</quotedText>”;'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(
        _synthetic_plaw(body),
        statute_id="PL 117-58",
        enacted="2021-11-15",
        proof_title="42",
    ).instructions[0]
    assert instr.action == "insert_after"
    assert instr.operation is None
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.finding is not None
    assert instr.finding.rule_id == HEADING_INSERT_FINDING_RULE_ID

    # A nearby body-level insert-after remains outside the compact heading
    # classifier and is not mislabeled as a heading residual.
    nearby = body.replace("in the section heading, by ", "after the section body, by ")
    nearby_instr = lower_plaw_amendatory(
        _synthetic_plaw(nearby),
        statute_id="PL 117-58",
        enacted="2021-11-15",
        proof_title="42",
    ).instructions[0]
    assert nearby_instr.finding is None or nearby_instr.finding.rule_id != HEADING_INSERT_FINDING_RULE_ID


def test_heading_capitalization_emits_typed_not_section_representable_finding():
    # PL 116-92 §1114(b)(2): capitalization changes the heading surface, not
    # the section body. It must not fall into the generic unknown-form bucket.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">1.</num>'
        "<content>"
        '<ref href="/us/usc/t5/s8749">Section 8749 of title 5, United States Code</ref>, '
        "The heading of section 8749, as amended by section 1114(b)(2) and "
        "redesignated by section 807(d)(6) of the John S. McCain National Defense "
        "Authorization Act for Fiscal Year 2019 (Public Law 115–232), is amended "
        '<amendingAction type="amend">by capitalizing</amendingAction> '
        "the initial letter of the fifth, sixth, and seventh words and the initial "
        "letter of the last two words."
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="5").instructions[0]
    assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == HEADING_CAPITALIZATION_FINDING_RULE_ID
    assert instr.finding.rule_id != UNRECOGNIZED_AMENDATORY_FORM_FINDING_RULE_ID

    # A nearby body-level capitalization instruction does not claim a heading;
    # keep it on the generic residual rather than widening the heading family.
    heading_prefix = (
        "The heading of section 8749, as amended by section 1114(b)(2) and "
        "redesignated by section 807(d)(6) of the John S. McCain National Defense "
        "Authorization Act for Fiscal Year 2019 (Public Law 115–232), is amended "
    )
    nearby = body.replace(heading_prefix, "")
    nearby_instr = lower_plaw_amendatory(
        _synthetic_plaw(nearby), proof_title="5"
    ).instructions[0]
    assert nearby_instr.finding is not None
    assert nearby_instr.finding.rule_id == UNRECOGNIZED_AMENDATORY_FORM_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_92_heading_capitalization_stays_typed_residual():
    # Canonical witness: PL 116-92 §1114(b)(2) has two heading capitalization
    # instructions. Both remain no-operation, strict-rejectable residuals.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 92)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="5")
    matches = [
        item
        for item in report.instructions
        if "capitalizing the initial letter" in item.raw_text
    ]
    assert len(matches) == 2
    for instr in matches:
        assert instr.instruction_status is us_amendatory.USInstructionStatus.UNSUPPORTED
        assert instr.operation is None
        assert instr.finding is not None
        assert instr.finding.rule_id == HEADING_CAPITALIZATION_FINDING_RULE_ID
        assert instr.finding.rule_id != UNRECOGNIZED_AMENDATORY_FORM_FINDING_RULE_ID


def test_heading_insert_finding_does_not_hold_out_body_insert():
    body = (
        '<section identifier="/us/pl/117/263/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/s8026">Section 8026 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new phrase</quotedText>” after “<quotedText>aviation</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.operation is not None
    assert instr.operation.text_patch is not None
    assert instr.operation.text_patch.selector.match_text == "aviation"
    assert instr.operation.text_patch.replacement == "aviation new phrase"


def test_designation_strike_emits_typed_not_section_representable_finding():
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the paragraph designation.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == DESIGNATION_STRIKE_FINDING_RULE_ID


def test_tail_strike_emits_typed_not_section_representable_finding():
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>unless the trustee</quotedText>" and all that follows.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == TAIL_STRIKE_FINDING_RULE_ID


def test_inverted_tail_strike_insert_lowers_and_replays_to_node_end():
    # PL 112-10 §2255 (42 U.S.C. 11319) uses the inverse drafting order:
    # ``striking all that follows "on" and inserting "October 1, 2015"``.
    # The source-owned operands must still lower to the open-ended tail rule;
    # replacing only ``on`` would retain the stale date after the amendment.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t42/s11319">Section 11319 of title 42, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> all that follows '
        '“<quotedText>on</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>October 1, 2015.</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42")
    )
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_TAIL
    patch = _patch(instr)
    assert patch.selector.match_text == "on"
    assert patch.replacement == "on October 1, 2015."
    assert RULE_STRIKE_INSERT_TAIL in instr.operation.provenance_tags

    section = synthetic_usc_section(
        title=42,
        section="11319",
        text="The requirements shall terminate on October 1, 2010.",
    )
    outcome = _materialize_one(
        instr.operation,
        section.statutory_text,
        before_section=section,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == "The requirements shall terminate on October 1, 2015."


def test_inverted_pure_tail_strike_stays_typed_residual():
    # The inverse order also occurs without an insertion.  It is still an
    # open-ended tail deletion, not a generic delete of the quoted anchor.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t42/s11319">Section 11319 of title 42, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> all that follows '
        '“<quotedText>on</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(
        _synthetic_plaw(body), proof_title="42"
    ).instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == TAIL_STRIKE_FINDING_RULE_ID


def test_through_tail_strike_lowers_to_bounded_text_repeal():
    # "striking 'OLD' and all that follows through 'END'" — the bounded through-
    # tail strike deletes [OLD..END] inclusive (right-side text after END
    # survives) and was previously held out as a typed finding; now lowered to a
    # TEXT_REPEAL whose selector carries the END anchor on ``end_match_text``.
    # Source witness: PL 108-136#instr721 etc. (the bounded through-tail family
    # dominates the un-lowered tail bucket — ~933 rows in the 2026-06-24 scan).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>unless the trustee</quotedText>" and all that follows through '
        '“<quotedText>the holder</quotedText>".'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_TAIL
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "unless the trustee"
    assert op.text_patch.selector.end_match_text == "the holder"
    assert op.text_patch.kind is TextPatchKindEnum.DELETE
    assert RULE_STRIKE_INSERT_THROUGH_TAIL in op.provenance_tags


def test_through_tail_strike_insert_lowers_to_bounded_text_replace():
    # "striking 'OLD' and all that follows through 'END' and inserting 'NEW'" —
    # the 3-operand bounded through-tail strike-insert form. Delete [OLD..END]
    # then insert NEW (right-side text after END survives). Source witness:
    # PL 108-136#instr766 (Definitions → Budget Activity Defined.).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s101">Section 101 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>Definitions</quotedText>" and all that follows through '
        '“<quotedText>(1) The term</quotedText>" and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>Budget Activity Defined.</quotedText>".'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_TAIL
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "Definitions"
    assert op.text_patch.selector.end_match_text == "(1) The term"
    assert op.text_patch.replacement == "Budget Activity Defined."
    assert RULE_STRIKE_INSERT_THROUGH_TAIL in op.provenance_tags


def test_through_tail_duplicate_for_the_is_typed_source_tolerance():
    body = (
        '<section identifier="/us/pl/118/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/s3222/a">Section 3222(a) of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>authority that—</quotedText>” and all that follows through '
        '“<quotedText>(2) for the for the engineering and manufacturing development phase, '
        'or production and deployment phase, includes a cost estimate</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>authority that includes a cost estimate</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    )
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_TAIL_DUPLICATE_FOR_THE
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_STRIKE_INSERT_THROUGH_TAIL_DUPLICATE_FOR_THE
    op = instr.operation
    assert op is not None and op.text_patch is not None
    assert op.text_patch.selector.end_match_text == (
        "(2) for the engineering and manufacturing development phase, or "
        "production and deployment phase, includes a cost estimate"
    )
    assert RULE_STRIKE_INSERT_THROUGH_TAIL in op.provenance_tags
    assert RULE_STRIKE_INSERT_THROUGH_TAIL_DUPLICATE_FOR_THE in op.provenance_tags


def test_through_tail_duplicate_tolerance_does_not_fire_for_clean_endpoint():
    body = (
        '<section identifier="/us/pl/118/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/s3222/a">Section 3222(a) of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>authority that—</quotedText>” and all that follows through '
        '“<quotedText>(2) for the engineering and manufacturing development phase, '
        'or production and deployment phase, includes a cost estimate</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>authority that includes a cost estimate</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    )
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_TAIL
    assert instr.finding is None
    assert instr.operation is not None and instr.operation.text_patch is not None
    assert (
        instr.operation.text_patch.selector.end_match_text
        == "(2) for the engineering and manufacturing development phase, or "
        "production and deployment phase, includes a cost estimate"
    )


def test_through_tail_strike_insert_with_matter_preceding_qualifier_keeps_operands():
    # Exact source shape from PL 117-58 §11108(a)(2)(A): the first quoted
    # anchor is followed by ``in the matter preceding clause (i)`` before the
    # bounded-tail connector.  The descriptor must not make the recognizer fall
    # back to a two-quote patch that replaces only the first anchor.
    body = (
        '<section identifier="/us/pl/117/58/s11108/a/2/A" role="instruction">'
        '<num>(A)</num><content>'
        '<ref href="/us/usc/t23/s130/e/1/A">subparagraph (A) of section 130</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>and the installation of protective devices at '
        'railway-highway crossings</quotedText>” in the matter preceding clause (i) '
        'and all that follows through “<quotedText>2020.</quotedText>” in clause (v) '
        'and <amendingAction type="insert">inserting</amendingAction> the following: '
        '“<quotedText>, the installation of protective devices at railway-highway '
        'crossings, the replacement of functionally obsolete warning devices, and '
        'as described in subparagraph (B), not less than $245,000,000 for fiscal '
        'years 2022 through 2026.</quotedText>”.'
        '</content></section>'
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23"))
    assert instr.action == "strike_insert"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_TAIL
    patch = _patch(instr)
    assert patch.kind is TextPatchKindEnum.REPLACE
    assert patch.selector.match_text == (
        "and the installation of protective devices at railway-highway crossings"
    )
    assert patch.selector.end_match_text == "2020."
    assert patch.replacement.startswith(
        ", the installation of protective devices at railway-highway crossings"
    )


def test_through_tail_strike_insert_bare_infinitive_keeps_replacement_operand():
    # Some USLM records type only ``striking`` and spell the second half as the
    # bare infinitive ``and insert``.  That is still one bounded replacement;
    # routing it through the pure-strike family would silently drop the NEW
    # operand and emit a DELETE.  Source witness: PL 113-66 §921(c)(2)(A).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/s437">Section 437 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>Consistent with</quotedText>” and all that follows through '
        '“<quotedText>the Secretary</quotedText>” and insert '
        '“<quotedText>The Secretary</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10"))
    assert instr.action == "strike_insert"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_TAIL
    patch = _patch(instr)
    assert patch.kind is TextPatchKindEnum.REPLACE
    assert patch.selector.match_text == "Consistent with"
    assert patch.selector.end_match_text == "the Secretary"
    assert patch.replacement == "The Secretary"


def test_through_tail_strike_insert_with_quoted_content_payload_lowers():
    # Bounded through-tail variant where OLD and END are explicit quotedText
    # anchors but the replacement is the typed quotedContent block. The payload
    # channel must not be mistaken for a third quotedText operand, and the two
    # explicit anchors keep the deletion bounded.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/s3503">Section 3503 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>Ceilings Exceeding</quotedText>” and all that follows through '
        '“<quotedText>Before any</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> the following: '
        '<quotedContent>“Ceilings Exceeding $100,000,000.—(1) Before any”</quotedContent>.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10"))
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_TAIL_PAYLOAD
    op = instr.operation
    assert op is not None
    patch = _patch(instr)
    assert patch.selector.match_text == "Ceilings Exceeding"
    assert patch.selector.end_match_text == "Before any"
    assert patch.replacement == "Ceilings Exceeding $100,000,000.—(1) Before any"
    assert RULE_STRIKE_INSERT_THROUGH_TAIL_PAYLOAD in op.provenance_tags


def test_through_tail_strike_insert_with_two_quotes_ignored_held_out():
    # NEGATIVE: the through-tail strike-insert form REQUIRES three quoted
    # operands (OLD, END, NEW). Two quotes means the INSERT half was not
    # captured (e.g. an unterminated `<quotedContent>` payload); fall back to
    # the un-lowered bucket rather than guess the operand assignment.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s101">Section 101 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>Definitions</quotedText>" and all that follows through '
        '“<quotedText>(1) The term</quotedText>" and '
        '<amendingAction type="insert">inserting</amendingAction> '
        'a new block (no quotedText operand captured).'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == TAIL_STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID


def test_real_pl116_283_excerpt_lowers_through_tail_payload():
    # Exact USLM witness from PL 116-283 §1822(e)(4)(A): the bounded anchors are
    # quotedText operands while the replacement block is quotedContent.
    report = lower_plaw_amendatory(
        _read("PLAW-116publ283-s1822e4A.xml"), proof_title="10"
    )
    instr = report.instructions[0]
    assert instr.instruction_id.endswith("/s1822/e/4/A")
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_TAIL_PAYLOAD
    assert instr.finding is None
    patch = _patch(instr)
    assert patch.selector.match_text == "Ceilings Exceeding"
    assert patch.selector.end_match_text == "Before any"
    assert "$100,000,000" in patch.replacement


# ---------------------------------------------------------------------------
# Typed "each place" recognition (AGENTS.md §1.11 / §2.4)
# ---------------------------------------------------------------------------


def test_each_place_recognizer_true_on_drafting_instruction():
    """The "each place" drafting instruction is recognized as a typed, named
    classifier (compile_classifier_regex), not a raw substring check.

    AGENTS.md §1.11: no surface predicate authorizes mutation scope. The
    recognizer routes into the typed ``TextSelector.occurrence`` carrier.
    """
    from lawvm.us_federal.amendatory import _EACH_PLACE_RE, _is_each_place_instruction

    assert _is_each_place_instruction(
        'by striking "$3,237,000" each place it appears and inserting "$10,000,000"'
    )
    assert _EACH_PLACE_RE.search("EACH PLACE it appears") is not None  # case-insensitive


def test_each_place_recognizer_false_without_phrase():
    """Negative test: the recognizer does not fire when the drafting instruction
    lacks the "each place" modifier.
    """
    from lawvm.us_federal.amendatory import _is_each_place_instruction

    assert not _is_each_place_instruction(
        'by striking "$3,237,000" and inserting "$10,000,000"'
    )
    assert not _is_each_place_instruction(
        'by striking "each" and inserting "place"'  # words inside quotes, not the phrase
    )


# ---------------------------------------------------------------------------
# Roman-numeral range + section-level / chapter-level / such-X renumbers
# ---------------------------------------------------------------------------


def test_roman_numeral_redesignate_range_lowers_one_renumber_per_member():
    # 'redesignating clauses (i) through (iv) as clauses (ii) through (v)' — a
    # contiguous roman-numeral range whose member-by-member relabel is enumerable
    # via the lowerer's bounded roman numeral enumerator. Source witness shape:
    # PL 108-173 §1862 "(A) by redesignating clauses (i) through (v) as clauses
    # (ii) through (vi), respectively; and".
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101/b">Section 101(b) of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> clauses '
        '<amendingAction type="redesignate">(i) through (iv)</amendingAction> as clauses '
        '<amendingAction type="redesignate">(ii) through (v)</amendingAction>.'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "redesignate"
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.RENUMBER
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 4
    renumbers = [
        (str(op.target.leaf_label()), str(op.destination.leaf_label() if op.destination else ""))
        for op in ops
    ]
    # High-end-first: (iv->v), (iii->iv), (ii->iii), (i->ii)
    assert renumbers == [("iv", "v"), ("iii", "iv"), ("ii", "iii"), ("i", "ii")]
    for op in ops:
        assert op.witness_rule_id == RULE_REDESIGNATE_RANGE_ROMAN
        assert op.target.path[-1][0] == "clause"
        assert op.destination is not None
        assert op.destination.path[-1][0] == "clause"


def test_roman_numeral_range_does_not_fire_on_unbounded_value():
    # Negative test: out-of-range roman labels (xxi) refuse lowering rather
    # than guessing through a non-canonical parse path.
    from lawvm.us_federal.amendatory import _redesignate_range
    from lawvm.core.ir import LegalAddress

    addr = LegalAddress(path=(("title", "11"), ("section", "101"), ("subsection", "b")))
    out = _redesignate_range(
        "redesignating clauses (i) through (xxi) as clauses (ii) through (xxii)",
        addr,
    )
    assert out is None


def test_roman_numeral_range_lowers_cross_kind_to_alpha():
    # Cross-kind roman-numeral to single-letter alpha range (clauses (i)-(iv)
    # -> subparagraphs (A)-(D)). The roman numeral maps to its alphabet position
    # (i->1->A, ii->2->B, ...). Source witness shape: PL 108-458.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101/b">Section 101(b) of title 11, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> clauses '
        '<amendingAction type="redesignate">(i) through (iv)</amendingAction> as subparagraphs '
        '<amendingAction type="redesignate">(A) through (D)</amendingAction>.'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.action == "redesignate"
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 4
    renumbers = [
        (
            op.target.path[-1][0],
            str(op.target.leaf_label()),
            op.destination.path[-1][0] if op.destination else "",
            str(op.destination.leaf_label() if op.destination else ""),
        )
        for op in ops
    ]
    # High-end-first: (iv,D), (iii,C), (ii,B), (i,A).
    assert renumbers == [
        ("clause", "iv", "subparagraph", "D"),
        ("clause", "iii", "subparagraph", "C"),
        ("clause", "ii", "subparagraph", "B"),
        ("clause", "i", "subparagraph", "A"),
    ]
    for op in ops:
        assert op.witness_rule_id == RULE_REDESIGNATE_RANGE_ROMAN


def test_digit_to_roman_redesignate_range_lowers_cross_kind():
    # Real-corpus shape: PL 116-260 §9001(B) redesignates paragraphs (1)-(4)
    # as clauses (i)-(iv), respectively, and carries a formatting tail. The
    # destination kind and bounded Roman endpoints provide the exact mapping;
    # the formatting directive remains source witness, not legal state.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s16391/c">Section 16391(c) of title 42, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'paragraphs (1) through (4) as clauses (i) through (iv), respectively, and '
        'indenting appropriately; and</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.witness_rule_id == RULE_REDESIGNATE_RANGE_CROSS_KIND
    ops = (instr.operation, *instr.extra_operations)
    assert [
        (str(op.target), str(op.destination))
        for op in ops
    ] == [
        (
            "title:42/section:16391/subsection:c/paragraph:4",
            "title:42/section:16391/subsection:c/clause:iv",
        ),
        (
            "title:42/section:16391/subsection:c/paragraph:3",
            "title:42/section:16391/subsection:c/clause:iii",
        ),
        (
            "title:42/section:16391/subsection:c/paragraph:2",
            "title:42/section:16391/subsection:c/clause:ii",
        ),
        (
            "title:42/section:16391/subsection:c/paragraph:1",
            "title:42/section:16391/subsection:c/clause:i",
        ),
    ]
    assert all(op.witness_rule_id == RULE_REDESIGNATE_RANGE_CROSS_KIND for op in ops)


def test_digit_to_roman_redesignate_range_refuses_mismatched_span():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s16391/c">Section 16391(c) of title 42, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'paragraphs (1) through (4) as clauses (i) through (v), respectively.'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


def test_section_level_redesignate_renumber_lowers_single_pair():
    # 'redesignating section 311 as section 312' — section-level renumber with
    # BARE numeral labels (no parens). Source witness: PL 108-177 §302. The
    # ref points to any section under title 31 so the resolver yields a
    # title-level target; section numbers come from the enacted prose.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t31/s1">Title 31, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="redesignate">redesignating</amendingAction> section '
        '<amendingAction type="redesignate">311</amendingAction> as section '
        '<amendingAction type="redesignate">312</amendingAction>; and'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.operation is not None
    op = instr.operation
    assert op.action is StructuralAction.RENUMBER
    assert op.witness_rule_id == RULE_REDESIGNATE_SECTION
    assert op.target == LegalAddress(path=(("title", "31"), ("section", "311")))
    assert op.destination == LegalAddress(path=(("title", "31"), ("section", "312")))


def test_section_redesignate_strips_amended_by_lineage_annotation():
    # PL 108-136 §1073(3) carries the source-section lineage marker between the
    # old and new labels: ``section 1063a, as amended by paragraph (2), as
    # section 1064``.  The marker is provenance, not a second operand; the typed
    # section redesignation parser must preserve the operation and its source
    # witness while ignoring only that comma-bounded annotation.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s1063a">Section 1063a of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'section <amendingAction type="redesignate">1063a</amendingAction>, as amended '
        'by paragraph (2), as section '
        '<amendingAction type="redesignate">1064</amendingAction>; and'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    instr = report.instructions[0]
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.operation.witness_rule_id == RULE_REDESIGNATE_SECTION
    assert instr.operation.target == LegalAddress(
        path=(("title", "10"), ("section", "1063a"))
    )
    assert instr.operation.destination == LegalAddress(
        path=(("title", "10"), ("section", "1064"))
    )


def test_section_redesignate_strips_nested_parenthetical_added_by_lineage():
    # PL 114-22 §105(c)(1)(A) places a nested Public-Law citation inside an
    # ``(as added by ...)`` qualifier between the bare source and destination
    # section labels. The balanced lineage scanner removes only that note.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t31/s9703">Section 9703 of title 31, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'section 9703 (as added by section 638(b)(1) of the Treasury, Postal '
        'Service, and General Government Appropriations Act, 1993 (Public Law '
        '102–393; 106 Stat. 1779)) as section 9705; and</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="31").instructions[0]
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.operation.witness_rule_id == RULE_REDESIGNATE_SECTION
    assert instr.operation.target == LegalAddress(
        path=(("title", "31"), ("section", "9703"))
    )
    assert instr.operation.destination == LegalAddress(
        path=(("title", "31"), ("section", "9705"))
    )


def test_section_redesignate_unknown_parenthetical_lineage_stays_residual():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t31/s9703">Section 9703 of title 31, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'section 9703 (as described by section 638(b)(1)) as section 9705; and'
        '</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="31").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


def test_section_redesignate_unknown_modifier_remains_unlowered():
    # Negative guard: an unrecognised connector is not silently stripped to make
    # a section renumber succeed.  The existing typed residual remains visible.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s1063a">Section 1063a of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'section <amendingAction type="redesignate">1063a</amendingAction> with '
        'paragraph (2) as section '
        '<amendingAction type="redesignate">1064</amendingAction>; and'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl108_136_section_redesignate_with_lineage_annotation_lowers():
    # Real-corpus witness: PL 108-136 §1073(3) / #instr353.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 108, 136)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 108-136",
        enacted="2003-11-24",
        proof_title="10",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("#instr353")
    )
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.operation.witness_rule_id == RULE_REDESIGNATE_SECTION
    assert instr.operation.target == LegalAddress(
        path=(("title", "10"), ("section", "1063a"))
    )
    assert instr.operation.destination == LegalAddress(
        path=(("title", "10"), ("section", "1064"))
    )


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_22_nested_parenthetical_section_redesignate_lowers():
    # Canonical witness: PL 114-22 §105(c)(1)(A), 31 U.S.C. §9703→§9705.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 22)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 114-22",
        enacted="2015-05-29",
        proof_title="31",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s105/c/1/A")
    )
    assert instr.finding is None
    assert instr.operation is not None
    assert instr.operation.witness_rule_id == RULE_REDESIGNATE_SECTION
    assert instr.operation.target == LegalAddress(
        path=(("title", "31"), ("section", "9703"))
    )
    assert instr.operation.destination == LegalAddress(
        path=(("title", "31"), ("section", "9705"))
    )


def test_section_level_redesignate_renumber_strips_usc_citation():
    # 'redesignating section 514 (11 U.S.C. 13264) as section 515' — the
    # parenthetical U.S.C. cite is a provenance annotation, NOT an operand.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s13264">Section 514 (11 U.S.C. 13264) '
        'of title 11, United States Code</ref>, <amendingAction type="amend">is '
        'amended</amendingAction> by <amendingAction type="redesignate">'
        'redesignating</amendingAction> <amendingAction type="redesignate">'
        'section 514</amendingAction> (11 U.S.C. 13264) as section '
        '<amendingAction type="redesignate">515</amendingAction>; and'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.operation is not None
    op = instr.operation
    assert op.witness_rule_id == RULE_REDESIGNATE_SECTION
    assert op.target.path[-1] == ("section", "514")
    assert op.destination is not None
    assert op.destination.path[-1] == ("section", "515")


def test_section_level_redesignate_renumber_multi_pair():
    # Multi-pair form 'redesignating sections 624 (...), 625 (...), and 626
    # (...) as sections 625, 626, and 627, respectively'. Source witness: PL
    # 108-159 §241.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s1681">Title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="redesignate">redesignating</amendingAction> '
        'sections 624 (11 U.S.C. 1681t), 625 (11 U.S.C. 1681u), and 626 (11 U.S.C. 6181v) '
        'as sections 625, 626, and 627, respectively; and'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 3
    renumbers = [
        (str(op.target.leaf_label()), str(op.destination.leaf_label() if op.destination else ""))
        for op in ops
    ]
    assert renumbers == [("624", "625"), ("625", "626"), ("626", "627")]
    for op in ops:
        assert op.witness_rule_id == RULE_REDESIGNATE_SECTION


def test_section_level_redesignate_shared_usc_citation_lowers_in_source_order():
    # PL 114-201 §401(a)(1) carries one citation for both source sections:
    # ``sections 432 and 433 (11 U.S.C. 11387, 11388)``.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s11387">11 U.S.C. 11387</ref>, '
        '<amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'sections 432 and 433 (11 U.S.C. 11387, 11388) as sections 433 and 434, '
        'respectively; and</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    renumbers: list[tuple[str, str]] = []
    for op in ops:
        assert op.destination is not None
        renumbers.append((str(op.target.leaf_label()), str(op.destination.leaf_label())))
    assert renumbers == [("432", "433"), ("433", "434")]
    assert all(op.witness_rule_id == RULE_REDESIGNATE_SECTION for op in ops)


def test_section_level_redesignate_malformed_shared_usc_citation_stays_residual():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s11387">11 U.S.C. 11387</ref>, '
        '<amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        'sections 432 and 433 (11 U.S.C. 11387,) as sections 433 and 434, '
        'respectively; and</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_201_shared_usc_citation_section_redesignate_lowers():
    # Canonical witness: PL 114-201 §401(a)(1), 42 U.S.C. §§11387–11388.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 201)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="42")
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s401/a/1")
    )
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    renumbers: list[tuple[str, str]] = []
    for op in ops:
        assert op.destination is not None
        renumbers.append((str(op.target.leaf_label()), str(op.destination.leaf_label())))
    assert renumbers == [("432", "433"), ("433", "434")]


def test_section_level_redesignate_large_shared_lineage_list_lowers():
    # A bounded long list with one shared lineage parenthetical must still map
    # source and destination labels in source order.  This is the synthetic
    # shape for PL 114-328 §1241(a)(2), whose archive witness has 23 pairs.
    source_labels = ", ".join(str(label) for label in range(101, 111))
    destination_labels = ", ".join(str(label) for label in range(201, 211))
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s1">Title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        f"sections {source_labels} (as added by section 1011 of this Act) as "
        f"sections {destination_labels}, respectively; and</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 10
    renumbers: list[tuple[str, str]] = []
    for op in ops:
        assert op.destination is not None
        renumbers.append((str(op.target.leaf_label()), str(op.destination.leaf_label())))
        assert op.witness_rule_id == RULE_REDESIGNATE_SECTION
    assert renumbers == list(
        zip(
            (str(label) for label in range(101, 111)),
            (str(label) for label in range(201, 211)),
            strict=True,
        )
    )


def test_section_level_redesignate_large_unknown_lineage_stays_residual():
    source_labels = ", ".join(str(label) for label in range(101, 111))
    destination_labels = ", ".join(str(label) for label in range(201, 211))
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s1">Title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> '
        f"sections {source_labels} (as described by section 1011 of this Act) as "
        f"sections {destination_labels}, respectively; and</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_328_large_shared_lineage_section_redesignate_lowers():
    # Canonical witness: PL 114-328 §1241(a)(2), title-10 section migration.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 328)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="10")
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s1241/a/2")
    )
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    assert len(ops) == 23
    assert ops[0].target == LegalAddress(path=(("title", "10"), ("section", "261")))
    assert ops[0].destination == LegalAddress(
        path=(("title", "10"), ("section", "241"))
    )
    assert ops[-1].target == LegalAddress(path=(("title", "10"), ("section", "384")))
    assert ops[-1].destination == LegalAddress(
        path=(("title", "10"), ("section", "284"))
    )
    assert all(op.witness_rule_id == RULE_REDESIGNATE_SECTION for op in ops)


def test_ordinal_subunit_scope_refines_such_redesignation_with_finding():
    # A nested chapeau may disambiguate a duplicate child label with an ordinal
    # (``in the second subparagraph (W)—``).  The typed target uses the label;
    # the existing ordinal-dropped finding preserves the positional uncertainty.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101/1">Section 101 of title 11, '
        'United States Code</ref></content>'
        '<paragraph identifier="/us/pl/116/900/s1/1"><num value="1">(1) </num>'
        '<chapeau>in the second subparagraph (W)—</chapeau>'
        '<subparagraph identifier="/us/pl/116/900/s1/1/A">'
        '<num value="A">(A) </num><content>by '
        '<amendingAction type="redesignate">redesignating</amendingAction> such '
        'subparagraph as subparagraph (X);</content></subparagraph></paragraph>'
        '</section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.target_address == LegalAddress(
        path=(
            ("title", "11"),
            ("section", "101"),
            ("subparagraph", "W"),
        )
    )
    assert instr.operation is not None
    assert instr.operation.destination == LegalAddress(
        path=(
            ("title", "11"),
            ("section", "101"),
            ("subparagraph", "X"),
        )
    )
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_REDESIGNATE_ORDINAL_DROPPED
    assert RULE_REDESIGNATE_ORDINAL_DROPPED in instr.operation.provenance_tags


def test_sentence_ordinal_does_not_refine_such_subunit_redesignation():
    # Nearby prose naming a sentence ordinal is not a structural child scope;
    # the parent-only target therefore remains the strict redesignation residual.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101/1">Section 101 of title 11, '
        'United States Code</ref></content>'
        '<paragraph identifier="/us/pl/116/900/s1/1"><num value="1">(1) </num>'
        '<chapeau>in the second sentence—</chapeau>'
        '<subparagraph identifier="/us/pl/116/900/s1/1/A">'
        '<num value="A">(A) </num><content>by '
        '<amendingAction type="redesignate">redesignating</amendingAction> such '
        'subparagraph as subparagraph (X);</content></subparagraph></paragraph>'
        '</section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="11").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_42_ordinal_subparagraph_redesignate_lowers():
    # Canonical witness: PL 114-42 §2(3)(A), duplicate subparagraph (W) scope.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 42)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="42")
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s2/3/A")
    )
    assert instr.target_address == LegalAddress(
        path=(
            ("title", "42"),
            ("section", "1395cc"),
            ("subsection", "a"),
            ("paragraph", "1"),
            ("subparagraph", "W"),
        )
    )
    assert instr.operation is not None
    assert instr.operation.destination == LegalAddress(
        path=(
            ("title", "42"),
            ("section", "1395cc"),
            ("subsection", "a"),
            ("paragraph", "1"),
            ("subparagraph", "X"),
        )
    )
    assert instr.finding is not None
    assert instr.finding.rule_id == RULE_REDESIGNATE_ORDINAL_DROPPED


def test_chapter_level_redesignate_renumber_lowers_single_pair():
    # 'redesignating chapter 107 as chapter 106A' — chapter-level renumber with
    # bare numeral labels. Source witness: PL 108-375 §1074.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s1">Title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="redesignate">redesignating</amendingAction> chapter '
        '<amendingAction type="redesignate">107</amendingAction> as chapter '
        '<amendingAction type="redesignate">106A</amendingAction>; and'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.operation is not None
    op = instr.operation
    assert op.witness_rule_id == RULE_REDESIGNATE_CHAPTER
    assert op.target == LegalAddress(path=(("title", "10"), ("chapter", "107")))
    assert op.destination == LegalAddress(path=(("title", "10"), ("chapter", "106A")))


def test_chapter_level_redesignate_renumber_list_lowers_in_source_order():
    # PL 114-328 §1241(a)(1): chapters 13, 15, 17, and 18 become 12, 13, 14,
    # and 15, respectively. Equal cardinality and ``respectively`` own the
    # source-order mapping; no chapter range is inferred from the gaps.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s1">Title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="redesignate">redesignating</amendingAction> '
        'chapters 13, 15, 17, and 18 as chapters 12, 13, 14, and 15, '
        'respectively;</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    renumbers: list[tuple[str, str]] = []
    for op in ops:
        assert op.destination is not None
        renumbers.append((str(op.target.leaf_label()), str(op.destination.leaf_label())))
        assert op.witness_rule_id == RULE_REDESIGNATE_CHAPTER
    assert renumbers == [("13", "12"), ("15", "13"), ("17", "14"), ("18", "15")]


def test_chapter_level_redesignate_renumber_list_mismatch_stays_residual():
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s1">Title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="redesignate">redesignating</amendingAction> '
        'chapters 13, 15, and 17 as chapters 12, 13, 14, and 15, '
        'respectively;</content></section>'
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl114_328_chapter_redesignate_list_lowers():
    # Canonical witness: PL 114-328 §1241(a)(1), title-10 chapter migration.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 114, 328)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, proof_title="10")
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s1241/a/1")
    )
    assert instr.finding is None
    assert instr.operation is not None
    ops = (instr.operation, *instr.extra_operations)
    renumbers: list[tuple[str, str]] = []
    for op in ops:
        assert op.destination is not None
        renumbers.append((str(op.target.leaf_label()), str(op.destination.leaf_label())))
    assert renumbers == [("13", "12"), ("15", "13"), ("17", "14"), ("18", "15")]


def test_subchapter_level_redesignate_renumber_lowers_at_chapter_scope():
    # 'redesignating subchapter II as subchapter III' — the chapter target is
    # the typed parent proof for the child addresses. Source witness: PL
    # 116-283 §8215(c)(1).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t14/c25">Chapter 25 of title 14, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="redesignate">redesignating</amendingAction> subchapter '
        '<amendingAction type="redesignate">II</amendingAction> as subchapter '
        '<amendingAction type="redesignate">III</amendingAction>; and'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="14").instructions[0]
    assert instr.instruction_status == "accepted"
    assert instr.finding is None
    assert instr.operation is not None
    op = instr.operation
    assert op.witness_rule_id == RULE_REDESIGNATE_SUBCHAPTER
    assert op.target == LegalAddress(
        path=(("title", "14"), ("chapter", "25"), ("subchapter", "II"))
    )
    assert op.destination == LegalAddress(
        path=(("title", "14"), ("chapter", "25"), ("subchapter", "III"))
    )


def test_subchapter_redesignate_does_not_append_below_section():
    # A subchapter label with only a section target has no typed parent proof;
    # keep the instruction as a strict-rejectable residual instead of inventing
    # a section/subchapter child path.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t14/s101">Section 101 of title 14, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="redesignate">redesignating</amendingAction> subchapter '
        '<amendingAction type="redesignate">II</amendingAction> as subchapter '
        '<amendingAction type="redesignate">III</amendingAction>;'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.instruction_status == "unsupported"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID


def test_such_subsection_redesignate_uses_target_as_source():
    # 'redesignating such subsection as subsection (b)' — the source unit is
    # named by ``such <kind>``; the from-address is the resolved target itself.
    # Source witness: PL 110-289 §1651.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t12/s4565/a">Section 4565(a) of title 12, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> such '
        'subsection as subsection <amendingAction type="redesignate">(b)</amendingAction>;'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.operation is not None
    op = instr.operation
    assert op.witness_rule_id == RULE_REDESIGNATE_SUCH
    assert op.target == LegalAddress(
        path=(("title", "12"), ("section", "4565"), ("subsection", "a"))
    )
    assert op.destination == LegalAddress(
        path=(("title", "12"), ("section", "4565"), ("subsection", "b"))
    )


def test_such_subsection_redesignate_parent_target_stays_unlowered():
    # NEGATIVE: ``such subsection`` cannot use a section-only target as its
    # source. Treating the parent as the source would fabricate
    # ``title:10/subsection:b`` and erase the section rung.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/s2302d">Section 2302d of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> such '
        'subsection as subsection <amendingAction type="redesignate">(b)</amendingAction>;'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.instruction_status == "unsupported"
    assert instr.target_address == LegalAddress(
        path=(("title", "10"), ("section", "2302d"))
    )
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID
    assert "redesignating such subsection" in instr.finding.raw_text


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_283_s1846_such_subsection_parent_target_stays_unlowered():
    # Canonical witness: PL 116-283 §1846(e)(1)(A) says ``Subsection (c) of
    # section 2302d ... is transferred ... and amended—(A) by redesignating
    # such subsection as subsection (b); and``. The chapeau's section-only
    # target does not prove that the sibling's ``such subsection`` is the
    # section itself; retain the typed residual and never emit a sectionless
    # destination.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 283)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-283",
        enacted="2021-01-01",
        proof_title="10",
    )
    instr = next(
        item
        for item in report.instructions
        if item.instruction_id.endswith("/s1846/e/1/A")
    )
    assert instr.target_address == LegalAddress(
        path=(("title", "10"), ("section", "2302d"))
    )
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == us_amendatory.UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID
    assert "redesignating such subsection" in instr.finding.raw_text


def test_such_section_with_as_amended_modifier_strips_provenance():
    # 'redesignating such section (as amended by this paragraph) as section 2722'
    # — the parenthetical provenance modifier is stripped before matching.
    # Source witness: PL 111-148 §1303.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t42/s2721">Section 2721 of title 42, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="redesignate">redesignating</amendingAction> such '
        'section (as amended by this paragraph) as section '
        '<amendingAction type="redesignate">2722</amendingAction>;'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.operation is not None
    op = instr.operation
    assert op.witness_rule_id == RULE_REDESIGNATE_SUCH
    assert op.target == LegalAddress(path=(("title", "42"), ("section", "2721")))
    assert op.destination == LegalAddress(path=(("title", "42"), ("section", "2722")))


def test_section_renumber_does_not_match_subsection_paren_label():
    # Negative test: the section-level recognizer must NOT match a paren-list
    # form like 'redesignating subsection (a) as subsection (b)' which belongs
    # to the existing single-pair RULE_REDESIGNATE path.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="redesignate">redesignating</amendingAction> '
        'subsection (a) as subsection (b).'
        "</content></section>"
    )
    report = lower_plaw_amendatory(_synthetic_plaw(body))
    instr = report.instructions[0]
    assert instr.operation is not None
    # Falls through to the existing single-pair rule, not RULE_REDESIGNATE_SECTION.
    assert instr.operation.witness_rule_id == "us_amend_redesignate"


# ---------------------------------------------------------------------------
# Strike-family v2 reductions: open-ended tail-strike-insert with payload NEW,
# chapter-analysis strike, whole-section strike by bare number,
# sentence-strike + insert, striking-the-following with quotedContent payload.
# ---------------------------------------------------------------------------


def test_open_ended_tail_strike_insert_with_quoted_content_payload_lowers_to_text_replace():
    # "by striking 'X' and all that follows and inserting the following:
    # '<quotedContent block>'" — the OPEN-ENDED tail-strike-insert form where
    # the OLD anchor is the only <quotedText> child and the NEW operand lives
    # in a <quotedContent> payload (govinfo USLM splits the two operands across
    # child element kinds, especially when the NEW block contains structural
    # sub-units like <clause>/<subparagraph>). Previously held out as
    # TAIL_STRIKE_INSERT_MISSING_OPERANDS; now lowered to RULE_STRIKE_INSERT_TAIL
    # with the OLD anchor's match_text and the payload's text as the
    # replacement. Source witness: PL 108-136 §572#instr213.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s1059/e/1/A">Paragraph (1)(A) of section 1059(e) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>shall commence</quotedText>” and all that follows and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '<quotedContent>“shall commence—'
        '<clause class="indentUp2"><num value="i">“(i) </num>'
        "<content>as of the date the court-martial sentence is adjudged if the "
        'sentence includes a dismissal;</content></clause>'
        '<clause class="indentUp2"><num value="ii">“(ii) </num>'
        '<content>if there is a pretrial agreement, as of the date of approval;'
                '"</content></clause></quotedContent>.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_TAIL
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.TEXT_PATCH
    patch = _patch(instr)
    assert patch.selector.match_text == "shall commence"
    assert patch.selector.occurrence == 0
    assert "shall commence—" in patch.replacement
    assert "as of the date the court-martial sentence is adjudged" in patch.replacement
    assert RULE_STRIKE_INSERT_TAIL in op.provenance_tags


def test_structural_end_tail_strike_insert_replaces_parent_prefix_through_typed_paragraph():
    # ``... through the end of paragraph (1) and inserting the following`` is a
    # bounded child replacement.  The typed quotedContent subtree carries the
    # replacement subsection heading plus paragraph (1); the dry-run replaces
    # only the parent prefix through paragraph (1), preserving paragraph (2).
    # Source witness: PL 116-92 §2808(1).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t23/s210/a">Subsection (a) of section 210 of title 23, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>(a)(1) The Secretary</quotedText>” and all that follows through '
        'the end of paragraph (1) and '
        '<amendingAction type="insert">inserting</amendingAction> the following: '
        '<quotedContent>“<subsection><num value="a">“(a) </num>'
        '<heading/><paragraph><num value="1">“(1) </num>'
        '<content>New authorization text.</content></paragraph>'
        '</subsection>”</quotedContent>.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23")
    )
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.REPLACE
    assert str(op.target) == "title:23/section:210/subsection:a"
    assert op.payload is not None
    assert op.payload.kind is IRNodeKind.SUBSECTION
    assert op.payload.text.startswith("(a)")
    assert "(1) New authorization text." in op.payload.text
    assert tuple(
        child.label
        for child in op.payload.children
        if child.kind is IRNodeKind.PARAGRAPH
    ) == ("1",)
    assert RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END in op.provenance_tags
    assert instr.finding is None


def test_structural_end_tail_admits_contiguous_multi_child_payload():
    # A source-owned replacement prefix may carry the new endpoint paragraph and
    # the immediately following paragraph.  PL 116-31 §2(1)(A) uses this shape:
    # the old paragraph (2) remains in the preserved tail until its following
    # typed renumber operation changes it to paragraph (3).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t23/s210/a">Subsection (a) of section 210 of title 23, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>(a)(1) Old authorization.</quotedText>” and all that follows through '
        'the end of paragraph (1) and '
        '<amendingAction type="insert">inserting</amendingAction> the following: '
        '<quotedContent>“<subsection><num value="a">“(a) </num>'
        '<paragraph><num value="1">“(1) </num><content>New authorization.</content></paragraph>'
        '<paragraph><num value="2">“(2) New definitions.</num><content>Definitions.</content></paragraph>'
        '</subsection>”</quotedContent>.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23")
    )
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END
    op = instr.operation
    assert op is not None
    assert op.payload is not None
    assert tuple(
        child.label
        for child in op.payload.children
        if child.kind is IRNodeKind.PARAGRAPH
    ) == ("1", "2")
    assert RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END_MULTI_CHILD in op.provenance_tags
    assert instr.finding is None


def test_structural_end_tail_rejects_gapped_multi_child_payload():
    # NEGATIVE: a non-contiguous payload (paragraphs (1) and (3)) does not prove
    # that the extra child belongs to the replacement prefix. Keep the operation
    # out of replay rather than smuggling a sibling through the endpoint.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t23/s210/a">Subsection (a) of section 210 of title 23, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>(a)(1) Old authorization.</quotedText>” and all that follows through '
        'the end of paragraph (1) and '
        '<amendingAction type="insert">inserting</amendingAction> the following: '
        '<quotedContent>“<subsection><num value="a">“(a) </num>'
        '<paragraph><num value="1">“(1) </num><content>New authorization.</content></paragraph>'
        '<paragraph><num value="3">“(3) Unproved sibling.</num><content>Do not infer.</content></paragraph>'
        '</subsection>”</quotedContent>.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == TAIL_STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID


def test_structural_end_tail_materializer_preserves_following_paragraph() -> None:
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t23/s210/a">Subsection (a) of section 210 of title 23, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>(a)(1) Old authorization.</quotedText>” and all that follows through '
        'the end of paragraph (1) and '
        '<amendingAction type="insert">inserting</amendingAction> the following: '
        '<quotedContent>“<subsection><num value="a">“(a) </num>'
        '<heading>Authorization.—</heading><paragraph><num value="1">“(1) </num>'
        '<content>New authorization.</content></paragraph>'
        '</subsection>”</quotedContent>.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="23")
    )
    op = instr.operation
    assert op is not None
    before = synthetic_usc_section(
        title=23,
        section="210",
        text="(a)(1) Old authorization. (2) Following paragraph survives.",
    )
    outcome = _materialize_one(op, before.statutory_text, before_section=before)
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal, disposition = outcome
    assert signal == ""
    assert disposition == ""
    assert materialized.startswith("(a) Authorization.— (1) New authorization.")
    assert "(2) Following paragraph survives." in materialized


def test_structural_end_multi_child_composes_with_following_renumber():
    # The multi-child payload temporarily leaves two paragraph-(2) spans: the
    # newly supplied paragraph and the preserved old paragraph.  A following
    # source-owned text patch renumbers the old one; the live parent span must
    # retain both until that patch lands, with no child-index overwrite.
    replacement_body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t23/s210/a">Subsection (a) of section 210 of title 23, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>(a)(1) Old authorization.</quotedText>” and all that follows through '
        'the end of paragraph (1) and '
        '<amendingAction type="insert">inserting</amendingAction> the following: '
        '<quotedContent>“<subsection><num value="a">“(a) </num>'
        '<paragraph><num value="1">“(1) </num><content>New authorization.</content></paragraph>'
        '<paragraph><num value="2">“(2) New definitions.</num><content>Definitions.</content></paragraph>'
        '</subsection>”</quotedContent>.'
        "</content></section>"
    )
    renumber_body = (
        '<section identifier="/us/pl/116/900/s2"><num>2.</num><content>'
        '<ref href="/us/usc/t23/s210/a">Subsection (a) of section 210 of title 23, United '
        'States Code</ref> is amended by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>(2) Old tail.</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>(3) Renumbered tail.</quotedText>”.</content></section>'
    )
    first = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(replacement_body), proof_title="23")
    )
    second = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(renumber_body), proof_title="23")
    )
    before = synthetic_usc_section(
        title=23,
        section="210",
        text="(a)(1) Old authorization. (2) Old tail.",
    )
    # Drive the same running typed index used by the section composition seam.
    # The first structural-end replacement deliberately keeps a complete parent
    # span while duplicate paragraph (2) labels coexist; the later patch must
    # consume that span rather than re-split the stale before edition.
    from lawvm.us_federal.dry_run import (
        US_DRY_RUN_STRUCTURAL_PARENT_OVERRIDE_FULL_SUBTREE_RULE_ID,
        _subsection_segments,
    )
    from lawvm.us_federal.source_tree import split_statutory_subsections

    node_overrides = {
        _subsection_segments(node.address): node.text
        for node in split_statutory_subsections(before)[0]
    }
    full_subtree_overrides = set()
    recoveries = []
    first_outcome = _materialize_one(
        first.operation,
        before.statutory_text,
        before_section=before,
        node_overrides=node_overrides,
        recoveries=recoveries,
        full_subtree_overrides=full_subtree_overrides,
    )
    assert not isinstance(first_outcome, USDryRunRefusal)
    first_text = first_outcome[0]
    assert "(2) New definitions." in first_text
    assert "(2) Old tail." in first_text
    second_outcome = _materialize_one(
        second.operation,
        first_text,
        before_section=before,
        node_overrides=node_overrides,
        recoveries=recoveries,
        full_subtree_overrides=full_subtree_overrides,
    )
    assert not isinstance(second_outcome, USDryRunRefusal)
    materialized = second_outcome[0]
    assert "(2) New definitions." in materialized
    assert "(3) Renumbered tail." in materialized
    assert "(2) Old tail." not in materialized
    assert any(
        recovery.rule_id == US_DRY_RUN_STRUCTURAL_PARENT_OVERRIDE_FULL_SUBTREE_RULE_ID
        for recovery in recoveries
    )


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_31_multi_child_structural_end_lowers_with_typed_provenance():
    # Canonical source witness: PL 116-31 §2(1)(A), where the replacement
    # subsection carries paragraphs (1) and (2) before §2(1)(B) renumbers the
    # preserved old paragraph (2) to paragraph (3).
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 31)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, statute_id="PL 116-31", proof_title="18")
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s2/1/A")
    )
    assert instr.operation is not None
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END
    assert (
        RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END_MULTI_CHILD
        in instr.operation.provenance_tags
    )
    assert instr.finding is None


def test_subsection_end_tail_strike_insert_with_typed_payload_lowers_and_replays():
    # A subsection-bounded tail is executable only when the resolved target is
    # that exact subsection and the replacement is one typed quotedContent
    # block.  The ordinary tail provenance keeps the existing materializer's
    # endpoint semantics; the dedicated witness records why this spelling is
    # safe.  Source witness: PL 116-283 §2801(d)(1) / 10 U.S.C. §2808(e).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t10/s2808/e">Subsection (e) of section 2808 of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>of the decision</quotedText>” and all that follows through the end '
        'of the subsection and <amendingAction type="insert">inserting</amendingAction> '
        'the following: <quotedContent>“of the following: (A) New notification '
        'requirement.”</quotedContent>.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    )
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_TAIL_SUBSECTION_END_PAYLOAD
    assert instr.target_address == LegalAddress(
        path=(("title", "10"), ("section", "2808"), ("subsection", "e"))
    )
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == instr.target_address
    assert op.text_patch is not None
    assert op.text_patch.selector.match_text == "of the decision"
    assert op.text_patch.replacement.startswith("of the following:")
    assert RULE_STRIKE_INSERT_TAIL in op.provenance_tags
    assert RULE_STRIKE_INSERT_TAIL_SUBSECTION_END_PAYLOAD in op.provenance_tags

    before = synthetic_usc_section(
        title=10,
        section="2808",
        text="(e) Existing of the decision and old tail. (f) sibling survives.",
    )
    outcome = _materialize_one(
        op,
        before.statutory_text,
        before_section=before,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal, disposition = outcome
    assert signal == ""
    assert disposition == ""
    assert materialized == (
        "(e) Existing of the following: (A) New notification requirement. "
        "(f) sibling survives."
    )


def test_subsection_end_tail_strike_insert_with_quoted_replacement_lowers():
    # The same exact-subsection endpoint can carry a plain quoted NEW operand.
    # Source witness: PL 116-92 §3506(d)(1)(B) / 46 U.S.C. §53704(a).
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<ref href="/us/usc/t46/s53704/a">Subsection (a) of section 53704 of title 46, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>facilities</quotedText>” and all that follows through the end '
        'of the subsection and <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>facilities.</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="46")
    )
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_TAIL_SUBSECTION_END_QUOTED
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.target == LegalAddress(
        path=(("title", "46"), ("section", "53704"), ("subsection", "a"))
    )
    patch = _patch(instr)
    assert patch.selector.match_text == "facilities"
    assert patch.replacement == "facilities."
    assert RULE_STRIKE_INSERT_TAIL in op.provenance_tags
    assert RULE_STRIKE_INSERT_TAIL_SUBSECTION_END_QUOTED in op.provenance_tags

    before = synthetic_usc_section(
        title=46,
        section="53704",
        text="(a) Existing facilities and old tail. (b) sibling survives.",
    )
    outcome = _materialize_one(op, before.statutory_text, before_section=before)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal, disposition = outcome
    assert signal == ""
    assert disposition == ""
    assert materialized == "(a) Existing facilities. (b) sibling survives."


def test_subsection_end_tail_compound_or_child_target_stays_residual():
    # Negative/strict-rejectable witness: the endpoint phrase cannot authorize
    # a child target or let an extra action/quote be reinterpreted as the end
    # anchor.  Both shapes remain the typed missing-operands residual and do
    # not leak an executable generic tail patch.
    for href, extra in (
        (
            "/us/usc/t10/s2808/e",
            ' and <amendingAction type="insert">inserting</amendingAction> '
            '“<quotedText>unowned tail</quotedText>”.',
        ),
        ("/us/usc/t10/s3503/2/C", ""),
    ):
        body = (
            '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
            "<content>"
            f'<ref href="{href}">the cited provision</ref>, '
            '<amendingAction type="amend">is amended</amendingAction> by '
            '<amendingAction type="delete">striking</amendingAction> '
            '“<quotedText>of the decision</quotedText>” and all that follows through '
            'the end of the subsection and '
            '<amendingAction type="insert">inserting</amendingAction> the following: '
            '<quotedContent>“of the following: (A) New notification requirement.”'
            "</quotedContent>."
            f"{extra}</content></section>"
        )
        instr = lower_plaw_amendatory(
            _synthetic_plaw(body), proof_title="10"
        ).instructions[0]
        assert instr.instruction_status != "accepted"
        assert instr.operation is None
        assert instr.finding is not None
        assert instr.finding.rule_id == TAIL_STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID
        assert instr.witness_rule_id != RULE_STRIKE_INSERT_TAIL_SUBSECTION_END_PAYLOAD


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_283_s2801_subsection_end_tail_payload_lowers():
    # Real-corpus witness: PL 116-283 §2801(d)(1), whose target is exactly
    # subsection (e) of 10 U.S.C. §2808 and whose replacement is quotedContent.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 283)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-283",
        enacted="2020-12-27",
        proof_title="10",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s2801/d/1")
    )
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_TAIL_SUBSECTION_END_PAYLOAD
    assert instr.operation is not None
    assert instr.operation.target == LegalAddress(
        path=(("title", "10"), ("section", "2808"), ("subsection", "e"))
    )
    patch = _patch(instr)
    assert patch.selector.match_text == "of the decision"
    assert patch.replacement.startswith("of the following:")
    assert "(A) The reasons for the decision" in patch.replacement


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_92_s3506_subsection_end_tail_quoted_lowers():
    # Real-corpus witness: PL 116-92 §3506(d)(1)(B), whose target is exactly
    # subsection (a) of 46 U.S.C. §53704 and whose NEW operand is quotedText.
    from lawvm.us_federal.sources import read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 92)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-92",
        enacted="2019-12-20",
        proof_title="46",
    )
    instr = next(
        item for item in report.instructions if item.instruction_id.endswith("/s3506/d/1/B")
    )
    assert instr.finding is None
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_TAIL_SUBSECTION_END_QUOTED
    assert instr.operation is not None
    assert instr.operation.target == LegalAddress(
        path=(("title", "46"), ("section", "53704"), ("subsection", "a"))
    )
    patch = _patch(instr)
    assert patch.selector.match_text == "facilities"
    assert patch.replacement == "facilities."


def test_open_ended_tail_strike_insert_with_two_quotes_still_lowers():
    # NEGATIVE/regression: the existing two-<quotedText>-operand form
    # ("striking 'X' and all that follows and inserting '<quotedText>Y</quotedText>'")
    # continues to lower via the same RULE_STRIKE_INSERT_TAIL rule even after the
    # new payload-bearing branch is added — the additions must not erode the
    # existing behaviour.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s101">Section 101 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>Activities and</quotedText>” and all that follows and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>Activities an extended period.</quotedText>”.'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_TAIL
    patch = _patch(instr)
    assert patch.selector.match_text == "Activities and"
    assert patch.replacement == "Activities an extended period."


def test_open_ended_tail_punctuation_word_lowers_and_replays():
    # PL 116-92 §861(b)(1)(D): the quoted anchor owns the open-ended cut while
    # the prose punctuation word owns the replacement character.  This must
    # not become a generic two-quote phrase swap.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/s1724/f">Subsection (f) of section 1724 of title 10, '
        'United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>, including—</quotedText>” and all that follows and '
        '<amendingAction type="insert">inserting</amendingAction> a period.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10")
    )
    assert instr.action == "strike_insert"
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_TAIL_PUNCT_WORD
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.TEXT_PATCH
    patch = _patch(instr)
    assert patch.selector.match_text == ", including—"
    assert patch.replacement == "."
    assert RULE_STRIKE_INSERT_TAIL_PUNCT_WORD in op.provenance_tags

    before = synthetic_usc_section(
        title=10,
        section="1724",
        text="(f) A qualification requirement, including— (1) old detail. (g) sibling survives.",
    )
    outcome = _materialize_one(op, before.statutory_text, before_section=before)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == "(f) A qualification requirement. (g) sibling survives."


def test_open_ended_tail_punctuation_word_compound_stays_residual():
    # A punctuation-word prefix followed by another quoted/action clause is a
    # compound.  The parser must not let the generic two-quote tail branch
    # consume only the first clause.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t10/s1724/f">Subsection (f) of section 1724 of title 10, '
        'United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>, including—</quotedText>” and all that follows and '
        '<amendingAction type="insert">inserting</amendingAction> a period and '
        '“<quotedText>unowned tail</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="10").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == TAIL_STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID


def test_terminal_punctuation_tail_strike_insert_is_bounded_to_target_subtree():
    # A source-named terminal endpoint is a bounded tail, not the open-ended
    # ``RULE_STRIKE_INSERT_TAIL`` family.  The materializer must consume the
    # terminal period inside subsection (a)'s typed subtree while preserving the
    # following sibling subsection.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t33/s701b–11/a">Subsection (a) of section 701b–11 of title 33, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>including</quotedText>” and all that follows through the period at the end and '
        '<amendingAction type="insert">inserting</amendingAction> the following: '
        '<quotedContent>“replacement payload.”</quotedContent>.'
        "</content></section>"
    )
    instr = _accepted_instr(
        lower_plaw_amendatory(_synthetic_plaw(body), proof_title="33")
    )
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.TEXT_PATCH
    assert str(op.target) == "title:33/section:701b–11/subsection:a"
    patch = _patch(instr)
    assert patch.selector.match_text == "including"
    assert patch.selector.end_match_text == "."
    assert patch.selector.occurrence == 0
    assert patch.replacement == "replacement payload."
    assert RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT in op.provenance_tags

    before = synthetic_usc_section(
        title=33,
        section="701b–11",
        text="(a) Existing intro including— (1) first child. (2) terminal child. (b) sibling survives.",
    )
    outcome = _materialize_one(op, before.statutory_text, before_section=before)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal, disposition = outcome
    assert signal == ""
    assert disposition == ""
    assert materialized == "(a) Existing intro replacement payload. (b) sibling survives."

    non_terminal_before = synthetic_usc_section(
        title=33,
        section="701b–11",
        text="(a) Existing intro including— (1) first child. (2) terminal child without endpoint (b) sibling survives.",
    )
    refused = _materialize_one(
        op,
        non_terminal_before.statutory_text,
        before_section=non_terminal_before,
    )
    assert isinstance(refused, USDryRunRefusal)


def test_through_tail_strike_insert_with_positional_end_anchor_stays_held_out():
    # NEGATIVE: an unsupported positional endpoint remains a typed residual; the
    # terminal-punctuation recognizer must not absorb a different endpoint shape.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s2154/a/2">Section 2154(a)(2) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>consisting of a joint professional military education curriculum</quotedText>” '
        "and all that follows through the last sentence at the end and "
        '<amendingAction type="insert">inserting</amendingAction> '
        '<quotedContent>“consisting of—'
        '<subparagraph><num value="A">“(A) </num>'
        "<content>a joint professional military education curriculum taught in residence."
                "</content></subparagraph></quotedContent>."
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.instruction_status != "accepted"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == TAIL_STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID


def test_chapter_analysis_strike_lowers_to_typed_finding():
    # "table of sections at the beginning of subchapter I is amended by
    # striking the items relating to sections 1703, 1705, 1706, and 1707" —
    # chapter-analysis strike. LawVM has no chapter-analysis node; held out as
    # CHAPTER_ANALYSIS_STRIKE_FINDING_RULE_ID rather than absorbed into the
    # generic STRIKE_NO_QUOTED_ANCHOR fallback (which would erase the
    # structural reason: there is no section body to delete against — the
    # amendment is against the TABLE OF SECTIONS). Source witness: PL 108-136
    # §1073.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/c87/scI">The table of sections at the beginning of subchapter I of chapter 87 of title 11</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "the items relating to sections 1703, 1705, 1706, and 1707."
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == CHAPTER_ANALYSIS_STRIKE_FINDING_RULE_ID
    # Critical: must NOT erode into the generic STRIKE_NO_QUOTED_ANCHOR bucket.
    assert instr.finding.rule_id != STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID
    assert instr.finding.rule_id != UNLOWERED_FINDING_RULE_ID


def test_chapter_analysis_strike_ordinal_item_is_typed_finding():
    # PL 116-260 §107(d)(2)(A): an editorial table item may name the ``second
    # section`` rather than an explicit ``sections 1, 2`` list.  It is still a
    # chapter-analysis strike and must not fall into generic no-anchor handling.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t49/c447">Chapter 447 of title 49</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "the item relating to the second section 44737."
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="49").instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == CHAPTER_ANALYSIS_STRIKE_FINDING_RULE_ID
    assert instr.finding.rule_id != STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID


def test_chapter_analysis_strike_table_of_sections_at_chapter_head_form():
    # Variant drafting shape: "by striking the table of sections at the
    # beginning of the chapter". Source witness: PL 108-375 §1034.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/c93">Chapter 93 of title 11</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "the table of sections at the beginning of the chapter and sections 2481, 2483, 2485, and 2487."
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.finding is not None
    assert instr.finding.rule_id == CHAPTER_ANALYSIS_STRIKE_FINDING_RULE_ID


def test_chapter_analysis_strike_matter_relating_to_subchapter_form():
    # Variant drafting shape: "by striking the matter relating to subchapter VI".
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/c35">The table of sections for chapter 35 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "the matter relating to subchapter VI."
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.finding is not None
    assert instr.finding.rule_id == CHAPTER_ANALYSIS_STRIKE_FINDING_RULE_ID


def test_section_number_strike_lowers_to_typed_finding():
    # "(1) by striking section 1763; and" — whole-section strike by bare USC
    # number. Recognized; held out as SECTION_NUMBER_STRIKE_FINDING_RULE_ID.
    # Source witness: PL 108-136 §1073.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/c89">Chapter 89 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> as follows: '
        '(1) by <amendingAction type="delete">striking</amendingAction> section 1763; and'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SECTION_NUMBER_STRIKE_FINDING_RULE_ID
    # Critical: must NOT erode into the generic STRIKE_NO_QUOTED_ANCHOR bucket.
    assert instr.finding.rule_id != STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID


def test_scoped_section_number_strike_lowers_to_whole_section_repeal():
    # Positive source witness: a unique title supplied by the PLAW preamble plus
    # an exact semicolon-terminated "by striking section N" target authorizes a
    # section-level REPEAL. The operation remains tied to the named section; no
    # chapter or live-tree lookup is involved.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        "<content>"
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> section 2434; and'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(
        _synthetic_plaw_with_title(
            "To amend title 10, United States Code, and for other purposes.", body
        ),
        proof_title="10",
    ).instructions[0]
    assert instr.target_address == LegalAddress(
        path=(("title", "10"), ("section", "2434"))
    )
    assert instr.witness_rule_id == RULE_REPEAL_SECTION_NUMBER
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.REPEAL
    assert instr.operation.target == instr.target_address
    assert TARGET_TITLE_FROM_PLAW_METADATA in instr.operation.provenance_tags
    assert instr.finding is not None
    assert instr.finding.rule_id == TARGET_TITLE_FROM_PLAW_METADATA


def test_section_number_strike_does_not_fire_on_parenthesised_label():
    # NEGATIVE: the bare-number SECTION_NUMBER_STRIKE recognizer must NOT fire
    # on the parenthesised structural-subunit form ("striking section 547(c)" -
    # the (c) is a subsection label, not a bare number). The two shapes are
    # distinguished; the bare-number recognizer must not absorb the
    # parenthesised form.
    from lawvm.us_federal.amendatory import _SECTION_NUMBER_STRIKE_RE

    # "striking section 1763" — bare number, matches.
    assert _SECTION_NUMBER_STRIKE_RE.search("by striking section 1763; and") is not None
    # "striking section 106A" — bare number with letter suffix, matches.
    assert _SECTION_NUMBER_STRIKE_RE.search("by striking chapter 106A; and") is not None
    # "striking section 2473e" — bare number with letter suffix, matches.
    assert _SECTION_NUMBER_STRIKE_RE.search("by striking section 2473e; and") is not None
    # "striking the section heading" — has 'section' but not the bare-number form.
    assert _SECTION_NUMBER_STRIKE_RE.search("by striking the section heading") is None


def test_sentence_strike_with_insert_lowers_to_typed_finding():
    # "by striking the first sentence and inserting the following: '<X>'" —
    # the strike half names a positional sentence offset (the 'first sentence'),
    # which LawVM cannot deterministically locate from prose alone. Only the
    # INSERT operand is captured (the strike half names a sentence position,
    # not a quoted literal). Previously absorbed into the generic
    # STRIKE_INSERT_MISSING_OPERANDS bucket; now routed to the same
    # SENTENCE_STRIKE_FINDING_RULE_ID typed finding the pure-strike path emits.
    # Source witness: PL 113-188 §902(b)(1).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s3553">Section 3553 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the first sentence and '
        '<amendingAction type="insert">inserting</amendingAction> the following: '
        '“<quotedText>The Comptroller General shall make each list available.</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SENTENCE_STRIKE_FINDING_RULE_ID
    # Critical: must NOT erode into the generic STRIKE_INSERT_MISSING_OPERANDS bucket.
    assert instr.finding.rule_id != STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID


def test_sentence_terminal_punctuation_strike_insert_stays_typed_finding():
    # `striking the period at the end of the first sentence and inserting the
    # following` still names a rendered sentence boundary.  The terminal
    # punctuation is not a section-text selector when its sentence ordinal is
    # source-only, so keep the operation out of replay and classify the reason
    # explicitly.  Source witness: PL 116-136 §16007 / 39 U.S.C. §3210(a)(6)(D).
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t39/s3210/a/6/D">Section 3210(a)(6)(D) of title 39, '
        'United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the period at the end '
        'of the first sentence and '
        '<amendingAction type="insert">inserting</amendingAction> the following: '
        '“<quotedText>, and in the case of the Commission, to waive this paragraph.</quotedText>”.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="39").instructions[0]
    assert instr.action == "strike_insert"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SENTENCE_STRIKE_FINDING_RULE_ID
    assert instr.finding.rule_id != STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl116_136_sentence_terminal_strike_stays_typed_finding():
    # Canonical witness: PL 116-136 §16007, 39 U.S.C. §3210(a)(6)(D).  The
    # source names the period at the end of the first sentence, not a unique
    # body-text occurrence; retain the sentence-position residual.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 116, 136)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(
        blob,
        statute_id="PL 116-136",
        enacted="2020-03-27",
        proof_title="39",
    )
    instr = next(
        item
        for item in report.instructions
        if item.raw_text.startswith(
            "(a) Waiver.—Section 3210(a)(6)(D) of title 39, United States Code"
        )
    )
    assert instr.action == "strike_insert"
    assert instr.operation is None
    assert instr.target_address == LegalAddress(
        path=(
            ("title", "39"),
            ("section", "3210"),
            ("subsection", "a"),
            ("paragraph", "6"),
            ("subparagraph", "D"),
        )
    )
    assert instr.finding is not None
    assert instr.finding.rule_id == SENTENCE_STRIKE_FINDING_RULE_ID
    assert instr.finding.rule_id != STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID


def test_numeric_ordinal_sentence_strike_stays_typed_finding():
    # PL 116-260 §302(1)(A)(ii): ``striking the 2nd sentence`` is the same
    # editorial sentence-offset family as word ordinals; numeric suffixes must
    # not fall through to generic missing operands.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t42/s713/a/1/B/i">Subparagraph (B)(i) of section 713 of title 42, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the 2nd sentence.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body), proof_title="42").instructions[0]
    assert instr.action == "strike"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SENTENCE_STRIKE_FINDING_RULE_ID


def test_sentence_strike_with_quoted_content_payload_stays_typed_finding():
    # USLM sometimes carries the replacement block as ``<quotedContent>``
    # without a separate ``<quotedText>`` operand.  The sentence-position strike
    # is still not enactable: admitting this block as a subsection REPLACE would
    # erase the unmentioned sentences that follow the first sentence.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s3553">Section 3553 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the first sentence and '
        '<amendingAction type="insert">inserting</amendingAction> the following: '
        '<quotedContent>“The Comptroller General shall make each list available.”</quotedContent>.'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.action == "strike_insert"
    assert instr.operation is None
    assert instr.finding is not None
    assert instr.finding.rule_id == SENTENCE_STRIKE_FINDING_RULE_ID


def test_strike_the_following_with_quoted_content_payload_lowers_to_text_repeal():
    # "by striking the following: '<quotedContent block>'" with no insert — the
    # struck operand lives in a <quotedContent> payload rather than a
    # <quotedText>. The strike's match text is the payload's text. Source
    # witness: PL 113-188 §301(b)(1) ("by striking the following: '(a) Design
    # of Programs.—'"); PL 110-254 ("by striking the following: 'CHAPTER
    # 1201—[RESERVED]'").
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s5207">Section 5207 of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the following:'
        '<quotedContent>“<subsection><num value="a">(a) </num>'
        '<heading>Design of Programs.—</heading></subsection>”</quotedContent>; and'
        "</content></section>"
    )
    instr = _accepted_instr(lower_plaw_amendatory(_synthetic_plaw(body)))
    assert instr.witness_rule_id == "us_amend_strike"
    op = instr.operation
    assert op is not None
    assert op.action is StructuralAction.TEXT_PATCH
    patch = _patch(instr)
    assert patch.kind is TextPatchKindEnum.DELETE
    assert "(a) Design of Programs.—" in patch.selector.match_text

    section = synthetic_usc_section(
        title=11,
        section="5207",
        text="(a) Design of Programs.—The Secretary shall act. (b) Other.",
    )
    outcome = _materialize_one(
        instr.operation,
        section.statutory_text,
        before_section=section,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == "The Secretary shall act. (b) Other."


def test_strike_the_following_negative_pure_strike_with_no_payload_stays_held_out():
    # NEGATIVE: a pure "by striking the following:" with no <quotedContent>
    # payload AND no <quotedText> children must stay held out — the recognizer
    # for the quotedContent-payload form must not fire when no payload is
    # present, and the operation must NOT be lowered as a TEXT_REPEAL.
    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction"><num>1.</num>'
        "<content>"
        '<ref href="/us/usc/t11/s547/b">Section 547(b) of title 11, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> the following; and'
        "</content></section>"
    )
    instr = lower_plaw_amendatory(_synthetic_plaw(body)).instructions[0]
    assert instr.operation is None
    assert instr.finding is not None
    # The recognizers don't fire when there's no payload; falls through to the
    # generic STRIKE_NO_QUOTED_ANCHOR fallback (still held out as a residual).
    assert instr.finding.rule_id == STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID
