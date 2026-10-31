"""U.S. federal section-level dry-run kernel (Title 99 synthetic + Title 11 real).

No network. Two layers:

1. A tiny deterministic synthetic window (Title 99, two committed htm editions +
   a synthetic strike-and-insert Public Law) exercises every honest outcome:
   agreement, a ``lawvm_wrong`` text-mismatch residual, a ``lawvm_wrong``
   match-text-not-found residual, the ``missing_source`` oracle-changed-but-not-
   claimed boundary gap, the off-title and section-not-in-before refusals, the
   witness-anchored north-star, and the ``effect_execution_authorization=False`` gate.

2. The real Title 11 / PL 118-42 / 2023->2024 window, run from the canonical
   archive when present (skipped otherwise). This is the end-to-end proof.
"""

from dataclasses import replace
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    OperationSource,
    ScopePredicate,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.us_federal.amendatory import (
    APPLICABILITY_AT_ENACTMENT_RULE_ID,
    HEADING_BODY_DUPLICATE_ANCHOR_OCCURRENCE_PROVENANCE,
    RULE_DEFINITION_BODY_ANCHOR_OCCURRENCE,
    RULE_EFFECTIVE_AS_OF_AFTER_ENACTMENT,
    RULE_CODIFICATION_TEXT_FROM_UNDERLYING_ACT,
    RULE_STRIKE_INSERT_THROUGH_TAIL_DUPLICATE_FOR_THE,
    RULE_APPLICATION_BEGINNING_SCOPE,
    RULE_PARAGRAPH_BODY_ANCHOR_OCCURRENCE,
    HEADING_REPLACE_FINDING_RULE_ID,
    HEADING_INSERT_FINDING_RULE_ID,
    NAMED_ACT_TARGET_UNRESOLVED_FINDING_RULE_ID,
    NAMED_ACT_SUBUNIT_SCOPE_UNPROVEN_FINDING_RULE_ID,
    INSERT_AFTER_HEADING_MISSING_PROOF_FINDING_RULE_ID,
    RULE_INSERT_AFTER_TABLE_OF_SECTIONS,
    RULE_INSERT_AFTER_CONTAINER_HEADING,
    RULE_INSERT_AFTER,
    RULE_INSERT_AFTER_SECTION_HEADING,
    RULE_STRIKE_REDESIGNATE_COMPOUND,
    RULE_STRIKE_UNIT_LIST,
    RULE_INSERT_BEFORE_QUOTED_CONTENT,
    RULE_INSERT_END_PUNCT,
    RULE_INSERT_NODE_AFTER,
    RULE_ADD_AT_END,
    RULE_AMEND_TO_READ_SOURCE_CATCHLINE,
    STRUCTURAL_QUOTE_MARKER_NORMALIZATION_FINDING_RULE_ID,
    RULE_EXPLICIT_SUBUNIT_TARGET_LIST,
    RULE_EXPLICIT_SUBUNIT_SCOPE,
    RULE_SENTENCE_PARENT_SCOPE,
    RULE_EXPLICIT_TEXT_OCCURRENCE,
    RULE_RELATIVE_SIBLING_TITLE_SCOPE,
    RULE_REPEAL_SECTION_NUMBER,
    RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING,
    RULE_REDESIGNATE_STRIKE_INSERT_COMPOUND,
    RULE_SIBLING_SUBSECTION_EFFECTIVE_SCOPE,
    RULE_STRIKE_INSERT,
    RULE_STRIKE_INSERT_STRUCTURAL_COMPOUND,
    RULE_STRIKE_INSERT_TAIL,
    RULE_STRIKE_INSERT_END_PUNCT,
    RULE_STRIKE_INSERT_CONTEXTUAL,
    RULE_STRIKE_CONTEXTUAL,
    RULE_STRIKE_INSERT_UNIT_LIST,
    RULE_STRIKE_INSERT_UNIT_RANGE,
    RULE_STRIKE_INSERT_THROUGH_TAIL,
    RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END,
    SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID,
    SENTENCE_STRIKE_FINDING_RULE_ID,
    UNDESIGNATED_PARAGRAPH_OCCURRENCE_PROVENANCE,
    US_EACH_PLACE_STRIKE_EXCEPTION_DIMENSION,
    USActSectionReferenceMapping,
    _parse_explicit_subunit_target_list,
    lower_plaw_amendatory,
)
from lawvm.us_federal.dry_run import (
    DISPOSITION_LAWVM_WRONG,
    DISPOSITION_MISSING_SOURCE,
    DISPOSITION_OVER_MATERIALIZED,
    DISPOSITION_ORACLE_SUSPECT,
    DISPOSITION_DEFERRED_OP,
    DISPOSITION_SUNSET_REVERSION,
    US_DRY_RUN_NOT_EFFECT_EXECUTION_AUTHORIZATION_RULE_ID,
    US_DRY_RUN_REFUSED_INSERT_DESTINATION_OCCUPIED_RULE_ID,
    US_DRY_RUN_REFUSED_CONFLICTING_WHOLE_SECTION_INSERTS_RULE_ID,
    US_DRY_RUN_REFUSED_SECTION_NOT_IN_BEFORE_RULE_ID,
    US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID,
    US_DRY_RUN_REFUSED_TARGET_NOT_TITLE_RULE_ID,
    US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID,
    US_DRY_RUN_REFUSED_SENTENCE_PARENT_ANCHOR_AMBIGUOUS_RULE_ID,
    US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID,
    US_DRY_RUN_REFUSED_EACH_PLACE_NO_APPLICABLE_SECTION_RULE_ID,
    US_DRY_RUN_REFUSED_TECHNICAL_AMENDMENT_OVERRIDE_UNPROVEN_RULE_ID,
    US_DRY_RUN_DEFERRED_OP_INFLATED_AS_MISSING_SOURCE_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_CHANGED_NOT_CLAIMED_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_CROSS_REFERENCE_REKEY_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_ACT_SECTION_REFERENCE_REKEY_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_ACT_SECTION_REFERENCE_TYPO_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_ACT_SECTION_INSERT_CATCHLINE_REKEY_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_CITATION_SUFFIX_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_TYPED_CHILD_CODIFIED_REFERENCE_PROJECTION_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_TYPED_INSERT_USC_REFERENCE_PROJECTION_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_TYPED_INSERT_QUOTE_WRAPPER_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_TYPED_SUBSECTION_CATCHLINE_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_SUBSECTION_HEADING_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_REDESIGNATED_SUBSECTION_CATCHLINE_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_DUPLICATE_SECTION_LABEL_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_RETAINED_SOURCE_TEXT_PATCH_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_CASE_PROJECTION_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_PUNCTUATION_AFTER_SOURCE_PATCH_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_BOUNDARY_SPACE_AFTER_SOURCE_PATCH_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_ENACTED_DATE_EXPANSION_AFTER_SOURCE_PATCH_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_PROBABLE_INTENT_SUBSTITUTION_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_REPEALED_SUBUNIT_NOTE_RULE_ID,
    US_DRY_RUN_RESIDUAL_CLAIMED_BUT_ORACLE_UNCHANGED_RULE_ID,
    US_DRY_RUN_RESIDUAL_OVER_MATERIALIZED_MIS_ROUTE_RULE_ID,
    US_DRY_RUN_RESIDUAL_OLRC_GRAMMAR_CLEANUP_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_RETAINED_TITLE_SCOPE_STRIKE_RULE_ID,
    US_DRY_RUN_RESIDUAL_SOURCE_TRUNCATED_PAYLOAD_RULE_ID,
    US_DRY_RUN_RESIDUAL_SUBSECTION_NODE_NOT_LOCATED_RULE_ID,
    US_DRY_RUN_RESIDUAL_PARTIAL_COMPOSITION_MID_CHAIN_GAP_RULE_ID,
    US_DRY_RUN_RESIDUAL_TEXT_TARGET_NODE_ABSENT_RULE_ID,
    US_DRY_RUN_RESIDUAL_SOURCE_TREE_PARSE_AMBIGUOUS_RULE_ID,
    US_DRY_RUN_RESIDUAL_TARGET_ANCESTOR_ABSENT_IN_SOURCE_TREE_RULE_ID,
    US_DRY_RUN_RESIDUAL_TARGET_LEVEL_ABSENT_IN_SOURCE_TREE_RULE_ID,
    US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID,
    US_DRY_RUN_RESIDUAL_HEADING_NOT_SECTION_REPRESENTABLE_RULE_ID,
    US_DRY_RUN_SECTION_CATCHLINE_BODY_PROJECTION_RULE_ID,
    US_DRY_RUN_PRESERVED_RUN_IN_PARENT_MARKER_RULE_ID,
    US_DRY_RUN_RENUMBER_RUN_IN_MARKER_PROJECTION_RULE_ID,
    US_DRY_RUN_RENUMBER_SOURCE_PARENT_PATH_IDENTITY_REKEY_RULE_ID,
    US_DRY_RUN_SOURCE_PARENT_PATH_BODY_PROJECTION_RULE_ID,
    US_DRY_RUN_RENUMBER_PENDING_DESTINATION_ACTIVATED_RULE_ID,
    US_DRY_RUN_SECTION_RENUMBER_VACATED_DESTINATION_RULE_ID,
    US_DRY_RUN_SECTION_RENUMBER_CREATED_DESTINATION_RULE_ID,
    US_DRY_RUN_RESIDUAL_ORACLE_CREATED_SECTION_DASH_PROJECTION_RULE_ID,
    US_DRY_RUN_SECTION_AGREES_RULE_ID,
    US_DRY_RUN_TARGET_RECOVERY_DUPLICATE_OBSERVATION_RULE_ID,
    US_DRY_RUN_RECOVERED_BARE_LEAF_TARGET_VIA_UNIQUE_SUFFIX_RULE_ID,
    US_DRY_RUN_RECOVERED_COMPOUND_SECTION_CHILD_SCOPE_RULE_ID,
    US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_CASE_NORMALIZED_LABEL_RULE_ID,
    US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_INTERVENING_SOURCE_CONTAINER_RULE_ID,
    US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_SOURCE_PARENT_PATH_RULE_ID,
    US_DRY_RUN_RECOVERED_TEXT_ANCHOR_APOSTROPHE_VARIANT_RULE_ID,
    US_DRY_RUN_RECOVERED_TEXT_ANCHOR_ARTICLE_VARIANT_RULE_ID,
    US_DRY_RUN_IDEMPOTENT_TEXT_INSERT_ALREADY_PRESENT_RULE_ID,
    US_DRY_RUN_INSERT_AFTER_NODE_BEFORE_UNLABELED_TAIL_RULE_ID,
    USDryRunConservedAccount,
    USDryRunRefusal,
    USDryRunReport,
    USDryRunRowStatus,
    USDryRunSectionRow,
    USDryRunSectionCatchlineProjection,
    USDryRunTargetRecovery,
    USDryRunTextAnchorRecovery,
    USDryRunIdempotentTextInsertObservation,
    USDryRunInsertAfterUnlabeledTailObservation,
    USDryRunHeadingProjection,
    USDryRunWindowError,
    _heading_projection_matches,
    _has_source_truncated_clause_payload,
    _has_source_truncated_section_insert_payload,
    _has_source_truncated_headingless_subsection_payload,
    _has_oracle_typed_insert_quote_wrapper_projection,
    _has_oracle_redesignated_subsection_catchline_projection,
    _has_oracle_created_section_dash_projection,
    _index_node_text,
    _locate_subsection_text,
    _locate_subsection_text_resolved,
    _materialize_one,
    _resolve_compound_section_child_scope,
    _norm_editorial,
    _replace_token_tail_in_text,
    _renumber_destination_used_later,
    _running_node_text,
    _source_target_contains_text_anchor,
    _deduplicate_target_recovery_observations,
    _subsection_segments,
    build_us_dry_run,
    build_us_dry_run_conserved_account,
)
from lawvm.us_federal.clause_ast import (
    ClauseASTShadowCensus,
    ClauseASTShadowGateStatus,
    evaluate_clause_ast_shadow_gate,
)
from lawvm.us_federal.sunset import US_SUNSET_REVERSION_RULE_ID
from lawvm.us_federal.temporal_overlays import (
    US_TEMPORAL_OVERLAY_UNRESOLVED_RULE_ID,
    US_TEMPORAL_REVERSION_RULE_ID,
    USOverlaySelection,
)
from lawvm.us_federal.us_ordering import US_SAME_MOMENT_CONFLICT_KIND
from lawvm.us_federal.source_tree import (
    UscSection,
    UscStatutoryParagraph,
    parse_usc_title_document,
    synthetic_usc_section,
    split_statutory_subsections,
)

FIXTURES = Path(__file__).parent / "fixtures" / "us_federal"
BEFORE_HTM = (FIXTURES / "usc-dryrun-before.htm").read_bytes()
AFTER_HTM = (FIXTURES / "usc-dryrun-after.htm").read_bytes()
PLAW_STRIKE_INSERT = (FIXTURES / "plaw-dryrun-strike-insert.xml").read_bytes()

def _build(plaw_blobs: dict[str, bytes] | None = None) -> USDryRunReport:
    return build_us_dry_run(
        before_htm=BEFORE_HTM,
        after_htm=AFTER_HTM,
        plaw_blobs={"PL 99-2": PLAW_STRIKE_INSERT} if plaw_blobs is None else plaw_blobs,
        title=99,
        before_year="2023",
        after_year="2024",
    )


def test_claimed_expired_target_is_sunset_classified_but_live_target_stays_billable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The claimed sunset lane requires every operation target to expire.

    The first production-path run edits subsection (d), which the after edition
    has removed; the prior edition and temporal notes prove a reversion.  The
    nearby negative keeps subsection (d) alive while retaining the same prior-text
    resemblance, so the source operation remains a billable mismatch.
    """

    def _edition(body: str, notes: str = "") -> bytes:
        return (
            "<!DOCTYPE html><html xmlns=\"http://www.w3.org/1999/xhtml\"><head>"
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>"
            "<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 10 -->"
            "<!-- field-start:head --><h3 class=\"section-head\">&sect;10. Temporary</h3>"
            "<!-- field-end:head --><!-- field-start:statute -->"
            f"{body}"
            "<!-- field-end:statute -->"
            f"{notes}</div></body></html>"
        ).encode()

    notes = (
        '<h4 class="note-head">Effective Date of 2024 Amendment</h4>'
        '<p class="note-body">The overlay is effective on the date that is '
        "1 year after Jan. 1, 2023.</p>"
        '<h4 class="note-head">Amendments</h4>'
        '<p class="note-body">The temporary subsection ceased to be effective; '
        "after reversion, the text read as the permanent form.</p>"
    )
    operation = LegalOperation(
        op_id="PL 99-1/s1",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("title", "99"), ("section", "10"), ("subsection", "d"))
        ),
        source=OperationSource(
            statute_id="PL 99-1",
            enacted="2024-01-01",
            raw_text="Section 10(d) is amended by striking Temporary and inserting Temporary amended.",
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Temporary"),
            replacement="Temporary amended",
        ),
        witness_rule_id="synthetic_temporary_overlay_patch",
    )

    class _Report:
        enacted = "2024-01-01"
        findings = ()
        title_targets = ("title 99",)

        @staticmethod
        def operations() -> tuple[LegalOperation, ...]:
            return (operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *_args, **_kwargs: _Report(),
    )

    before = _edition(
        '<p class="statutory-body">(a) Permanent.</p>'
        '<p class="statutory-body">(d) Temporary.</p>'
    )
    prior = _edition('<p class="statutory-body">(a) Permanent.</p>')
    after = _edition('<p class="statutory-body">(a) Permanent.</p>', notes)
    report = build_us_dry_run(
        before_htm=before,
        after_htm=after,
        plaw_blobs={"PL 99-1": b"<lawDoc/>"},
        title=99,
        before_year="2023",
        after_year="2024",
        prior_edition_htms={"2022": prior},
    )
    row = next(row for row in report.rows if row.section_key == "99:10")
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.rule_id == US_SUNSET_REVERSION_RULE_ID
    assert row.disposition == DISPOSITION_SUNSET_REVERSION
    assert report.sunset_reversions
    assert report.sunset_reversions[0].witness.sunset_date == "2024-01-01"
    assert len(report.sunset_overlay_materializations) == 1
    overlay_materialization = report.sunset_overlay_materializations[0]
    assert overlay_materialization.selection is USOverlaySelection.BACKGROUND
    assert overlay_materialization.reverted is True
    assert overlay_materialization.rule_id == US_TEMPORAL_REVERSION_RULE_ID
    assert overlay_materialization.selected_version is not None
    assert overlay_materialization.selected_version.content is not None
    assert overlay_materialization.selected_version.content.text == (
        "(a) Permanent."
    )
    assert overlay_materialization.lineage_event_id == "us:sunset:99:10:2023->2024"
    assert overlay_materialization.replay_authorized is False
    assert report.to_jsonable()["summary"]["sunset_overlay_reverted_count"] == 1
    assert report.temporal_account is not None
    assert report.temporal_account.operation_count == 1
    assert report.temporal_account.records[0].op_id == operation.op_id
    conserved = build_us_dry_run_conserved_account(report)
    assert conserved.sunset_overlay_materialization_count == 1
    assert conserved.temporal_operation_count == 1

    # Nearby valid shape: the target survives in the after edition.  Even though
    # the after text still matches the prior witness, the source op is not an
    # expired overlay and must remain a replay residual.
    after_live = _edition(
        '<p class="statutory-body">(a) Permanent.</p>'
        '<p class="statutory-body">(d) Expected.</p>',
        notes,
    )
    live_report = build_us_dry_run(
        before_htm=before,
        after_htm=after_live,
        plaw_blobs={"PL 99-1": b"<lawDoc/>"},
        title=99,
        before_year="2023",
        after_year="2024",
        prior_edition_htms={"2022": after_live},
    )
    live_row = next(row for row in live_report.rows if row.section_key == "99:10")
    assert live_row.disposition == DISPOSITION_LAWVM_WRONG
    assert not live_report.sunset_reversions
    assert not live_report.sunset_overlay_materializations


def test_text_match_without_in_window_expiry_stays_missing_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A→B→A is corroboration. The dry-run keeps missing_source without expiry authority.

    A quoted in-window expiry is still reported as a classification, and the
    overlay stays withheld when no permanent version was proved. A future
    expiry is not moved into the window.
    """

    def _edition(body: str, notes: str = "") -> bytes:
        return (
            "<!DOCTYPE html><html xmlns=\"http://www.w3.org/1999/xhtml\"><head>"
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>"
            "<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 10 -->"
            "<!-- field-start:head --><h3 class=\"section-head\">&sect;10. Limit</h3>"
            "<!-- field-end:head --><!-- field-start:statute -->"
            f"{body}"
            "<!-- field-end:statute -->"
            f"{notes}</div></body></html>"
        ).encode()

    class _Report:
        enacted = "2024-01-01"
        findings = ()
        title_targets = ("title 99",)

        @staticmethod
        def operations() -> tuple[LegalOperation, ...]:
            return ()

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *_args, **_kwargs: _Report(),
    )
    before = _edition('<p class="statutory-body">Temporary limit.</p>')
    permanent = _edition('<p class="statutory-body">Permanent limit.</p>')

    text_only = build_us_dry_run(
        before_htm=before,
        after_htm=permanent,
        plaw_blobs={"PL 99-1": b"<lawDoc/>"},
        title=99,
        before_year="2023",
        after_year="2024",
        prior_edition_htms={"2018": permanent},
    )
    assert not text_only.sunset_reversions
    assert "99:10" in text_only.north_star()["missing_source_sections"]
    assert all(
        item.selected_version is None or item.selected_version.content is None
        for item in text_only.sunset_overlay_materializations
    )

    future_notes = (
        '<h4 class="note-head">Effective Date of 2024 Amendment</h4>'
        '<p class="note-body">The temporary increase ceased to be effective '
        "June 21, 2026.</p>"
        '<h4 class="note-head">Amendments</h4>'
        '<p class="note-body">The text reverted to the permanent form.</p>'
    )
    future = build_us_dry_run(
        before_htm=before,
        after_htm=_edition('<p class="statutory-body">Permanent limit.</p>', future_notes),
        plaw_blobs={"PL 99-1": b"<lawDoc/>"},
        title=99,
        before_year="2023",
        after_year="2024",
        prior_edition_htms={"2018": permanent},
    )
    assert not future.sunset_reversions
    assert "99:10" in future.north_star()["missing_source_sections"]
    assert future.sunset_findings
    assert all(item.reverted is False for item in future.sunset_overlay_materializations)

    quoted_notes = (
        '<h4 class="note-head">Amendments</h4>'
        '<p class="note-body">Prior to amendment, text read as follows: '
        '"Permanent limit for this section."</p>'
        '<h4 class="note-head">Effective Date of 2022 Amendment</h4>'
        '<p class="note-body">The amendment is effective on the date that is '
        "2 years after June 21, 2022.</p>"
    )
    quoted = build_us_dry_run(
        before_htm=before,
        after_htm=_edition(
            '<p class="statutory-body">Permanent limit for this section.</p>',
            quoted_notes,
        ),
        plaw_blobs={"PL 99-1": b"<lawDoc/>"},
        title=99,
        before_year="2023",
        after_year="2024",
        prior_edition_htms={"2018": permanent},
    )
    assert quoted.sunset_reversions
    assert quoted.sunset_reversions[0].witness.sunset_date == "2024-06-21"
    assert quoted.sunset_reversions[0].witness.permanent_version is None
    assert "99:10" in quoted.north_star()["sunset_reversion_sections"]
    assert "99:10" not in quoted.north_star()["missing_source_sections"]
    assert len(quoted.sunset_overlay_materializations) == 1
    withheld = quoted.sunset_overlay_materializations[0]
    assert withheld.selection is USOverlaySelection.WITHHELD
    assert withheld.reverted is False
    assert withheld.selected_version is None
    assert withheld.rule_id == US_TEMPORAL_OVERLAY_UNRESOLVED_RULE_ID


def test_oracle_repealed_subunit_note_classifies_editorial_stub_as_oracle_suspect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A typed subunit repeal is not changed to retain an OLRC repeal stub."""

    def _edition(body: str) -> bytes:
        return (
            "<!DOCTYPE html><html xmlns=\"http://www.w3.org/1999/xhtml\"><head>"
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>"
            "<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 10 -->"
            "<!-- field-start:head --><h3 class=\"section-head\">&sect;10. Temporary</h3>"
            "<!-- field-end:head --><!-- field-start:statute -->"
            f"{body}"
            "<!-- field-end:statute --></div></body></html>"
        ).encode()

    operation = LegalOperation(
        op_id="PL 99-3/s1",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            path=(("title", "99"), ("section", "10"), ("subsection", "d"))
        ),
        source=OperationSource(
            statute_id="PL 99-3",
            enacted="2024-01-01",
            raw_text="Section 10 is amended by striking subsection (d).",
        ),
    )

    class _Report:
        enacted = "2024-01-01"
        findings = ()
        title_targets = ("title 99",)

        @staticmethod
        def operations() -> tuple[LegalOperation, ...]:
            return (operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *_args, **_kwargs: _Report(),
    )

    before = _edition(
        '<p class="statutory-body">(a) Keep.</p>'
        '<p class="statutory-body">(d) Remove.</p>'
    )
    after = _edition(
        '<p class="statutory-body">(a) Keep.</p>'
        '<p class="statutory-body">[(d) Repealed. Pub. L. 99-3, §1, Jan. 1, 2024, 138 Stat. 1.]</p>'
    )
    report = build_us_dry_run(
        before_htm=before,
        after_htm=after,
        plaw_blobs={"PL 99-3": b"<lawDoc/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    row = next(row for row in report.rows if row.section_key == "99:10")
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_REPEALED_SUBUNIT_NOTE_RULE_ID
    assert row.materialized_text == "(a) Keep."
    assert "(d) Repealed." in row.oracle_text
    assert report.effect_execution_authorization is False

    # Nearby valid shape: a live replacement body is not an editorial stub and
    # remains a replay residual rather than being laundered into oracle_suspect.
    live = _edition(
        '<p class="statutory-body">(a) Keep.</p>'
        '<p class="statutory-body">(d) Still live.</p>'
    )
    live_report = build_us_dry_run(
        before_htm=before,
        after_htm=live,
        plaw_blobs={"PL 99-3": b"<lawDoc/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    live_row = next(row for row in live_report.rows if row.section_key == "99:10")
    assert live_row.disposition == DISPOSITION_LAWVM_WRONG


def test_probable_intent_note_classifies_source_substitution_as_oracle_suspect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An OLRC probable-intent note is an oracle witness, never replay scope."""

    def _edition(body: str, notes: str = "") -> bytes:
        return (
            "<!DOCTYPE html><html xmlns=\"http://www.w3.org/1999/xhtml\"><head>"
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>"
            "<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 10 -->"
            "<!-- field-start:head --><h3 class=\"section-head\">&sect;10. Terms</h3>"
            "<!-- field-end:head --><!-- field-start:statute -->"
            f"<p class=\"statutory-body\">{body}</p>"
            "<!-- field-end:statute -->"
            f"{notes}</div></body></html>"
        ).encode()

    operation = LegalOperation(
        op_id="PL 99-2/s1",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "10"))),
        source=OperationSource(
            statute_id="PL 99-2",
            enacted="2024-01-01",
            raw_text=(
                "Section 10 is amended by striking old term and inserting new term."
            ),
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="old term"),
            replacement="new term",
        ),
        witness_rule_id="synthetic_probable_intent_substitution",
    )

    class _Report:
        enacted = "2024-01-01"
        findings = ()
        title_targets = ("title 99",)

        @staticmethod
        def operations() -> tuple[LegalOperation, ...]:
            return (operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *_args, **_kwargs: _Report(),
    )
    probable_intent_note = (
        '<h4 class="note-head">Amendments</h4>'
        '<p class="note-body">The substitution was executed by making the '
        "substitution in the introductory provisions and subparagraph (A), to "
        "reflect the probable intent of Congress. The terms “new term” for “old "
        'term” were used.</p>'
    )
    report = build_us_dry_run(
        before_htm=_edition("(a) old term and old term."),
        after_htm=_edition("(a) new term and new term.", probable_intent_note),
        plaw_blobs={"PL 99-2": b"<lawDoc/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    row = next(item for item in report.rows if item.section_key == "99:10")
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_PROBABLE_INTENT_SUBSTITUTION_RULE_ID
    assert report.section_partition().oracle_suspect == frozenset({"99:10"})
    assert report.oracle_editorial_findings[0].operation_ids == (operation.op_id,)
    assert "probable intent of Congress" in report.oracle_editorial_findings[0].note_text
    assert report.to_jsonable()["summary"]["oracle_editorial_finding_count"] == 1
    assert report.effect_execution_authorization is False

    # Nearby negative: without the source-owned editorial note, the same
    # repeated-phrase mismatch remains a billable materialization residual.
    no_note_report = build_us_dry_run(
        before_htm=_edition("(a) old term and old term."),
        after_htm=_edition("(a) new term and new term."),
        plaw_blobs={"PL 99-2": b"<lawDoc/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    no_note_row = next(item for item in no_note_report.rows if item.section_key == "99:10")
    assert no_note_row.disposition == DISPOSITION_LAWVM_WRONG
    assert not no_note_report.oracle_editorial_findings


def test_duplicate_oracle_section_label_is_typed_without_selecting_a_winner() -> None:
    """A duplicate after-edition label remains an oracle residual, not a replay bug.

    The first §10 candidate is the source-faithful 19-year materialization.  A
    second candidate under the same label deliberately carries a stale 17-year
    body.  A last-write dictionary projection used to compare against the stale
    body and bill the valid source patch as ``lawvm_wrong``; the production dry-run
    now retains both candidates and emits the duplicate-label witness.
    """
    first_start = AFTER_HTM.index(
        b"<!-- expcite:TITLE 99-SYNTHETIC!@!CHAPTER 1-PROVISIONS!@!Sec. 10 -->"
    )
    second_start = AFTER_HTM.index(
        b"<!-- expcite:TITLE 99-SYNTHETIC!@!CHAPTER 1-PROVISIONS!@!Sec. 20 -->"
    )
    duplicate = AFTER_HTM[first_start:second_start].replace(
        b"19-year", b"17-year", 1
    )
    after_with_duplicate = (
        AFTER_HTM[:second_start] + duplicate + AFTER_HTM[second_start:]
    )

    report = build_us_dry_run(
        before_htm=BEFORE_HTM,
        after_htm=after_with_duplicate,
        plaw_blobs={"PL 99-2": PLAW_STRIKE_INSERT},
        title=99,
        before_year="2023",
        after_year="2024",
    )

    row = next(row for row in report.rows if row.section_key == "99:10")
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_DUPLICATE_SECTION_LABEL_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    witness = next(
        witness
        for witness in report.duplicate_section_witnesses
        if witness.section_key == "99:10" and witness.edition_year == "2024"
    )
    assert witness.candidate_text_lengths == (
        len(row.materialized_text),
        len(row.oracle_text),
    )


def test_us_dry_run_conserved_account_projects_section_surface_accounting():
    report = _build()

    account = build_us_dry_run_conserved_account(report)

    assert isinstance(account, USDryRunConservedAccount)
    assert account.section_rows == report.rows
    assert account.refused_ops == report.refusals
    assert account.row_count == len(report.rows)
    assert account.refused_count == len(report.refusals)
    assert account.has_accounting_surface
    assert account.effect_execution_authorization is False

    families = {
        residual["family"]
        for residual in account.agreement_surface_residuals
        if isinstance(residual.get("family"), str)
    }
    rule_ids = {
        residual["rule_id"]
        for residual in account.agreement_surface_residuals
        if isinstance(residual.get("rule_id"), str)
    }
    assert "agreement" in families
    assert "source_footing_gap" in families
    assert US_DRY_RUN_RESIDUAL_ORACLE_CHANGED_NOT_CLAIMED_RULE_ID in rule_ids


# ---------------------------------------------------------------------------
# Synthetic window: agreement + boundary + north-star
# ---------------------------------------------------------------------------


def test_replace_token_in_text_last_occurrence_replaces_rightmost_match_once():
    """TextSelector.occurrence_mode='Last' is honored by the regular replace path.

    Without ``last_occurrence=True``, the legacy ``count=-1`` ALL semantics
    multiplies the op across every period in the section: a single
    'inserting 'X' before the period at the end' opswith three sentences gets
    X prepended before EACH period, creating a triple-insert materialization
    that silently multiplies the op's effect across the section. The typed
    'Last' carrier restricts the patch to the W-rightmost match ONCE.
    Concrete witness: PL 114-113 s709(a) on 12 U.S.C. 5230(b)
    ('inserting after the period at the end the following: 'Notwithstanding...'').

    AGENTS.md §0: no silent mutation beyond the target region. The op's target
    is ONE terminal period, not every period in the section.
    """
    from lawvm.us_federal.dry_run import _replace_token_in_text

    before_text = "First sentence. Second sentence. Third sentence."
    patched = _replace_token_in_text(
        before_text, match_text=".", replacement="X", count=-1, last_occurrence=True
    )
    assert patched == "First sentence. Second sentence. Third sentenceX"
    # The default 'Auto' mode preserves the legacy ALL-across-periods behavior
    # (each-place AL ops deliberately replace every occurrence).
    auto_patched = _replace_token_in_text(
        before_text, match_text=".", replacement="X", count=-1
    )
    assert auto_patched == "First sentenceX Second sentenceX Third sentenceX"
    # Single-occurrence text behaves identically across both modes.
    single = "Only one sentence here."
    assert _replace_token_in_text(
        single, match_text=".", replacement="X", count=-1, last_occurrence=True
    ) == _replace_token_in_text(single, match_text=".", replacement="X", count=-1)


def test_terminal_period_strike_inserts_olrc_courtesy_space_before_word_clause():
    """F3 §50:3919: "strike the period at the end and insert 'or as a member of the
    Space Force.'" removes the sentence-terminal period that directly abutted the
    preceding word (``reserve component.``). Mechanically concatenating the inserted
    continuation yields ``reserve componentor``; the OLRC renders ``reserve component
    or …`` with a single separating space. A bare-``.`` last-occurrence strike whose
    removed period joined a word to a WORD-INITIAL MULTI-WORD continuation clause gets
    the courtesy space so the materialization matches the enacted continuation.
    """
    from lawvm.us_federal.dry_run import _replace_token_in_text

    before = "or a reserve component. (6) A change."
    patched = _replace_token_in_text(
        before,
        match_text=".",
        replacement="or as a member of the Space Force.",
        count=-1,
        last_occurrence=True,
    )
    # The struck terminal period of the LAST sentence joined ``change`` to the
    # continuation; the earlier ``component.`` period is untouched (Last-occurrence).
    assert patched == "or a reserve component. (6) A change or as a member of the Space Force."

    # NARROWNESS 1: a single-token replacement (no internal space) is NOT a clause —
    # no courtesy space (keeps the punctuation/list-conjunction shapes byte-stable).
    assert _replace_token_in_text(
        "First. Second.", match_text=".", replacement="X", count=-1, last_occurrence=True
    ) == "First. SecondX"
    # NARROWNESS 2: a punctuation-led insert (``; and``) is a list conjunction, never a
    # word continuation — no courtesy space (the leading char is not alnum).
    assert _replace_token_in_text(
        "law. taxes", match_text=".", replacement="; and more", count=-1, last_occurrence=True
    ) == "law; and more taxes"


def test_contextual_strike_insert_lowers_and_replays_against_running_section():
    # Full frontend -> section-text materializer seam for PL 117-81 §1045(1).
    # The context-bound patch edits only the Army/or boundary; the later or
    # remains, proving that replay consumes the typed selector rather than
    # re-scanning the raw amendatory prose.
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
    xml = (
        '<lawDoc xmlns="http://schemas.gpo.gov/xml/uslm">'
        "<meta><congress>117</congress><docNumber>81</docNumber>"
        "<approvedDate>2021-12-27</approvedDate></meta>"
        f"<main>{body}</main></lawDoc>"
    ).encode()
    lowered = lower_plaw_amendatory(
        xml, statute_id="PL 117-81", enacted="2021-12-27", proof_title="18"
    )
    instr = lowered.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_CONTEXTUAL
    assert instr.operation is not None
    section = synthetic_usc_section(
        title=18,
        section="1385",
        text="Army or Air Force, or the Space Force.",
    )
    outcome = _materialize_one(
        instr.operation, section.statutory_text, before_section=section
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == "Army, the Navy, the Marine Corps, Air Force, or the Space Force."


def test_contextual_strike_lowers_and_replays_only_before_named_context():
    """A pure each-place strike removes ``Regular`` only before ``Space Force``."""

    body = (
        '<section identifier="/us/pl/116/900/s1" role="instruction">'
        "<num>(1)</num><content>"
        '<ref href="/us/usc/t99/s80">Section 80 of title 99, United States Code</ref>, '
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>Regular</quotedText>” before '
        '“<quotedText>Space Force</quotedText>” each place it appears.'
        "</content></section>"
    )
    xml = (
        '<lawDoc xmlns="http://schemas.gpo.gov/xml/uslm">'
        "<meta><congress>116</congress><docNumber>900</docNumber>"
        "<approvedDate>2020-01-01</approvedDate></meta>"
        f"<main>{body}</main></lawDoc>"
    ).encode()
    lowered = lower_plaw_amendatory(
        xml, statute_id="PL 116-900", enacted="2020-01-01", proof_title="99"
    )
    instr = lowered.instructions[0]
    assert instr.witness_rule_id == RULE_STRIKE_CONTEXTUAL
    assert instr.operation is not None
    section = synthetic_usc_section(
        title=99,
        section="80",
        text="Regular Army, Regular Air Force, Regular Space Force, and Regular Navy.",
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
        "Regular Army, Regular Air Force, Space Force, and Regular Navy."
    )


def test_structural_compound_group_composes_child_patches_and_insert():
    # Downstream dry-run proof for the typed lowerer: patch subparagraph (C),
    # then splice the owned (E)/(F) payload after (D) against a source-tree
    # carrier whose parent paths are explicit.  The paragraph-level negative
    # remains held out in the amendatory shard; this exercises the real
    # TEXT_PATCH/INSERT materializer seam for the admitted family.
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
    lowered = lower_plaw_amendatory(
        (
            '<lawDoc xmlns="http://schemas.gpo.gov/xml/uslm">'
            '<meta><congress>116</congress><docNumber>900</docNumber>'
            '<approvedDate>2020-01-01</approvedDate></meta>'
            f"<main>{body}</main></lawDoc>"
        ).encode(),
        proof_title="26",
    )
    instruction = lowered.instructions[0]
    assert instruction.witness_rule_id == RULE_STRIKE_INSERT_STRUCTURAL_COMPOUND
    assert instruction.operation is not None
    parent = (("subsection", "d"), ("paragraph", "3"))
    paragraphs = (
        UscStatutoryParagraph(
            indent_depth=0,
            css_class="",
            text="existing or;",
            source_parent_path=(*parent, ("subparagraph", "C")),
        ),
        UscStatutoryParagraph(
            indent_depth=0,
            css_class="",
            text="existing D.",
            source_parent_path=(*parent, ("subparagraph", "D")),
        ),
    )
    section = UscSection(
        title=26,
        section="6306",
        heading="",
        address=LegalAddress(path=(("title", "26"), ("section", "6306"))),
        statutory_text=" ".join(paragraph.text for paragraph in paragraphs),
        source_credit_raw="",
        repealed=False,
        paragraphs=paragraphs,
    )
    running = section.statutory_text
    node_overrides: dict[tuple[tuple[str, str], ...], str] = {}
    operations = tuple(
        operation
        for operation in (instruction.operation, *instruction.extra_operations)
        if operation is not None
    )
    assert [operation.action for operation in operations] == [
        StructuralAction.TEXT_PATCH,
        StructuralAction.INSERT,
    ]
    for operation in operations:
        outcome = _materialize_one(
            operation,
            running,
            before_section=section,
            node_overrides=node_overrides,
        )
        assert not isinstance(outcome, USDryRunRefusal), outcome
        running, signal_rule_id, disposition = outcome
        assert signal_rule_id == ""
        assert disposition == ""
    assert "existing or" not in running
    assert "existing" in running
    assert "(E) New E." in running
    assert "(F) New F." in running


def test_terminal_semicolon_insert_lowers_and_replays_word_boundary():
    # PL 117-103 §1202(b)(2) / 18 U.S.C. §2242: ``inserting "or" after the
    # semicolon`` is a terminal-punctuation edit on paragraph (2)(B).  This
    # drives the frontend and the node-scoped materializer together; the
    # inserted connector must remain a separate word.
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
    xml = (
        '<lawDoc xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        '<congress>117</congress><docNumber>103</docNumber>'
        '<approvedDate>2022-03-15</approvedDate></meta>'
        f"<main>{body}</main></lawDoc>"
    ).encode()
    lowered = lower_plaw_amendatory(
        xml, statute_id="PL 117-103", enacted="2022-03-15", proof_title="18"
    )
    instr = lowered.instructions[0]
    assert instr.operation is not None
    section = synthetic_usc_section(
        title=18,
        section="2242",
        text=(
            "(1) causes another person to engage in a sexual act; "
            "(2) engages in a sexual act with another person who is— "
            "(A) incapable of appraising the nature of the conduct; or "
            "(B) physically incapable of declining participation in, or "
            "communicating unwillingness to engage in, that sexual act;"
        ),
    )
    outcome = _materialize_one(
        instr.operation, section.statutory_text, before_section=section
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert "that sexual act;" in materialized
    assert "that sexual act; or" in materialized
    assert ";or" not in materialized


def test_quoted_strike_at_end_deletes_terminal_word_inside_target_node() -> None:
    # PL 114-22 §605 / 28:566 witness shape: "by striking 'and' at the end" of
    # subparagraph (B). The end-position selector deletes the list-conjunction
    # tail, not the first body occurrence in "within and outside".
    section = synthetic_usc_section(
        title=28,
        section="566",
        text=(
            "(e)(1) The Service may— "
            "(A) protect officials; "
            "(B) investigate such fugitive matters, both within and outside the "
            "United States, as directed by the Attorney General; and "
            "(C) issue subpoenas."
        ),
    )
    op = LegalOperation(
        op_id="strike-terminal-and",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("title", "28"),
                ("section", "566"),
                ("subsection", "e"),
                ("paragraph", "1"),
                ("subparagraph", "B"),
            )
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.DELETE,
            selector=TextSelector(
                match_text="and",
                occurrence=-1,
                occurrence_mode="Last",
            ),
        ),
    )

    outcome = _materialize_one(op, section.statutory_text, before_section=section)

    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert "within and outside the United States" in materialized
    assert "Attorney General; and (C)" not in materialized
    assert "Attorney General;  (C)" in materialized


def test_undesignated_paragraph_scope_patches_paragraph_not_global_match() -> None:
    # 35:112 AIA witness shape: repeated anchors in several undesignated
    # paragraphs. The parent source scope is a paragraph ordinal; applying it as
    # an nth global text occurrence would put headings in the wrong paragraph
    # once earlier sibling edits mutate the same repeated phrase.
    before_htm = (
        b'<html xmlns="http://www.w3.org/1999/xhtml"><body><div>'
        b"<!-- expcite:TITLE 35-SYNTHETIC!@!CHAPTER 1-PROVISIONS!@!Sec. 112 -->"
        b"<!-- field-start:head -->"
        b'<h3 class="section-head">&sect;112. Specification</h3>'
        b"<!-- field-end:head --><!-- field-start:statute -->"
        b'<p class="statutory-body">The specification shall contain a written '
        b"description of the invention.</p>"
        b'<p class="statutory-body">The specification shall conclude with one '
        b"or more claims.</p>"
        b'<p class="statutory-body">A claim may be written in independent form.</p>'
        b'<p class="statutory-body">Subject matter may be claimed.</p>'
        b'<p class="statutory-body">A claim in dependent form shall contain a '
        b"reference.</p>"
        b'<p class="statutory-body">An element in a claim may be expressed as a '
        b"means.</p>"
        b"<!-- field-end:statute -->"
        b"</div></body></html>"
    )
    section = (
        parse_usc_title_document(before_htm, title=35, year="2010")
        .section_by_number("112")
    )
    assert section is not None
    running = section.statutory_text
    node_overrides: dict[tuple[tuple[str, str], ...], str] = {}
    target = LegalAddress(path=(("title", "35"), ("section", "112")))

    def patch_op(
        op_id: str,
        *,
        paragraph_index: int,
        old: str,
        new: str,
    ) -> LegalOperation:
        return LegalOperation(
            op_id=op_id,
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text=old, occurrence=paragraph_index),
                replacement=new,
            ),
            provenance_tags=(
                "us_amendatory",
                UNDESIGNATED_PARAGRAPH_OCCURRENCE_PROVENANCE,
            ),
        )

    ops = [
        patch_op(
            "p0",
            paragraph_index=0,
            old="The specification",
            new="(a) In General.—The specification",
        ),
        patch_op(
            "p1",
            paragraph_index=1,
            old="The specification",
            new="(b) Conclusion.—The specification",
        ),
        patch_op(
            "p2",
            paragraph_index=2,
            old="A claim",
            new="(c) Form.—A claim",
        ),
        patch_op(
            "p4",
            paragraph_index=4,
            old="A claim",
            new="(e) Reference in Dependent Forms.—A claim",
        ),
    ]

    for op in ops:
        outcome = _materialize_one(
            op,
            running,
            before_section=section,
            node_overrides=node_overrides,
        )
        assert not isinstance(outcome, USDryRunRefusal)
        running, rule_id, disposition = outcome
        assert rule_id == ""
        assert disposition == ""

    assert running == (
        "(a) In General.—The specification shall contain a written description "
        "of the invention. (b) Conclusion.—The specification shall conclude "
        "with one or more claims. (c) Form.—A claim may be written in "
        "independent form. Subject matter may be claimed. "
        "(e) Reference in Dependent Forms.—A claim in dependent form shall "
        "contain a reference. An element in a claim may be expressed as a means."
    )


def test_s0_length_ratio_invariant_defends_against_silent_state_corruption() -> None:
    """§0 guard-liveness test: through-tail must preserve the right-side
    suffix AND end-punct-insert must target the W-rightmost period only.

    AGENTS.md §2.9 guard-liveness: drive known-violating inputs through the
    FULL production path (``build_us_dry_run``), not just a unit test of the
    helper function. This test catches two §0 silent-state-corruption bug
    classes discovered during the 2026-06 session:

      1. ``_replace_token_through_in_text`` dropped ``text[end_pos:]``
         (the bounded-deletion helper returned
         ``text[:start_pos] + replacement`` without the suffix) — every
         through-tail op silently converted to an open-ended tail cut.
         Regression signature: ``len(materialized) << len(oracle)`` on a
         section whose right-side text should survive.

      2. ``TextSelector.occurrence == -1`` was overloaded between EACH_PLACE
         (replace ALL occurrences) and LAST (replace rightmost once);
         ``str.replace(count=-1)`` means ALL in Python — multi-sentence
         sections with >1 terminal period got the insert applied to every
         period, silently multiplying the op's effect.
         Regression signature: ``len(materialized) >> len(oracle)`` on a
         multi-sentence section where one terminal-punct edit ran.

    The test drives both op families through ``build_us_dry_run`` end-to-end
    and asserts per-section length ratios against a band that the regressions
    would violate.
    """
    section_50_before = "Sentence one. Sentence two. Sentence three."
    section_50_after = "Sentence one. Sentence two. Sentence three; and."
    section_70_before = (
        "Preamble. Definitions. End block. Surplus text that is long enough"
        " to test truncation behavior at the end of the section."
    )
    section_70_after = (
        "Preamble. Budget Activity Defined. Surplus text that is long enough"
        " to test truncation behavior at the end of the section."
    )

    def _htm(s50: str, s70: str) -> bytes:
        return (
            '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN"\n'
            '"http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">\n'
            '<html xmlns="http://www.w3.org/1999/xhtml">\n'
            " <head>\n  <title>U.S.C. Title 99 (s0 guard)</title>\n"
            "<!-- AUTHORITIES-USC-TITLE-ENUM:99 -->\n"
            " </head>\n <body>\n  <div>\n"
            "<!-- expcite:TITLE 99-SYNTHETIC!@!CHAPTER 1-PROVISIONS!@!Sec. 50 -->\n"
            "<!-- field-start:head -->\n"
            '<h3 class="section-head">&sect;50. Multi-sentence</h3>\n'
            "<!-- field-end:head -->\n"
            "<!-- field-start:statute -->\n"
            f'<p class="statutory-body">{s50}</p>\n'
            "<!-- field-end:statute -->\n"
            "<!-- field-start:sourcecredit -->\n"
            '<p class="source-credit">(Pub. L. 99&ndash;1, Jan. 1, 2020, 100 Stat. 1.)</p>\n'
            "<!-- field-end:sourcecredit -->\n"
            "<!-- expcite:TITLE 99-SYNTHETIC!@!CHAPTER 1-PROVISIONS!@!Sec. 70 -->\n"
            "<!-- field-start:head -->\n"
            '<h3 class="section-head">&sect;70. Multi-block</h3>\n'
            "<!-- field-end:head -->\n"
            "<!-- field-start:statute -->\n"
            f'<p class="statutory-body">{s70}</p>\n'
            "<!-- field-end:statute -->\n"
            "<!-- field-start:sourcecredit -->\n"
            '<p class="source-credit">(Pub. L. 99&ndash;1, Jan. 1, 2020, 100 Stat. 1.)</p>\n'
            "<!-- field-end:sourcecredit -->\n"
            "  </div>\n </body>\n</html>\n"
        ).encode()

    plaw = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<uslm xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        "<congress>99</congress><docNumber>3</docNumber>"
        "<approvedDate>2024-01-01</approvedDate></meta><main>"
        "<section><num>1</num><content>"
        '<ref href="/us/usc/t99/s50">Section 50 of title 99, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> '
        "\u201c<quotedText>; and</quotedText>\u201d before the period at the end."
        "</content></section>"
        "<section><num>2</num><content>"
        '<ref href="/us/usc/t99/s70">Section 70 of title 99, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "\u201c<quotedText>Definitions</quotedText>\u201d and all that follows through "
        "\u201c<quotedText>End block.</quotedText>\u201d and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "\u201c<quotedText>Budget Activity Defined.</quotedText>\u201d."
        "</content></section>"
        "</main></uslm>"
    ).encode("utf-8")

    report = build_us_dry_run(
        before_htm=_htm(section_50_before, section_70_before),
        after_htm=_htm(section_50_after, section_70_after),
        plaw_blobs={"PL 99-3": plaw},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    rows = {r.section_key: r for r in report.rows}
    assert "99:50" in rows, list(rows)
    assert "99:70" in rows, list(rows)

    # Section 50 (insert_end_punct on a multi-sentence section).
    # If OccMode bug regressed (every period got "; and" prepended), the
    # materialized text would be ~30% longer than the oracle.
    s50 = rows["99:50"]
    oracle_50 = max(len(s50.oracle_text), 1)
    ratio_50 = len(s50.materialized_text) / oracle_50
    assert 0.9 <= ratio_50 <= 1.10, (
        f"section 50 ratio {ratio_50:.2f} out of [0.9, 1.10] band; "
        f"mat_len={len(s50.materialized_text)} orc_len={oracle_50}; "
        f"mat={s50.materialized_text!r}"
    )

    # Section 70 (through-tail strike-insert whose right-side text must survive).
    # If through-tail bug regressed (text[end_pos:] dropped), the materialized
    # text would be ~60% shorter than the oracle.
    s70 = rows["99:70"]
    oracle_70 = max(len(s70.oracle_text), 1)
    ratio_70 = len(s70.materialized_text) / oracle_70
    assert 0.50 <= ratio_70 <= 1.50, (
        f"section 70 ratio {ratio_70:.2f} out of [0.50, 1.50] band; "
        f"mat_len={len(s70.materialized_text)} orc_len={oracle_70}; "
        f"mat={s70.materialized_text!r}"
    )


def test_oracle_changed_section_set_is_a_fact_of_the_two_editions() -> None:
    report = _build()
    # Section 10 changed (15-year -> 19-year); section 30 is after-only; section
    # 20 is byte-identical and must NOT appear in the changed set.
    assert report.oracle_changed_sections == ("99:10", "99:30")


def test_strike_insert_op_materializes_in_agreement_with_oracle() -> None:
    report = _build()
    rows = {row.section_key: row for row in report.rows}
    assert "99:10" in rows
    agree = rows["99:10"]
    assert agree.row_status == "agree"
    assert agree.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert agree.disposition == ""
    assert "19-year" in agree.materialized_text
    assert "15-year" not in agree.materialized_text


def test_following_sections_fanout_replays_each_enumerated_section_in_agreement() -> None:
    # End-to-end witness for PL 116-283 §611(b)/(d): the source list appears after
    # the quoted operands, but each enumerated section must still receive the same
    # node-scoped patch. A single bare-title op would leave both oracle changes in
    # the missing-source partition; a broad title-wide patch would violate scope.
    def _htm(first: str, second: str) -> bytes:
        def _section(number: str, text: str) -> str:
            return (
                f'<!-- expcite:TITLE 10-SYNTHETIC!@!CHAPTER 1!@!Sec. {number} -->'
                '<!-- field-start:head --><h3 class="section-head">'
                f'&sect;{number}. Test section</h3><!-- field-end:head -->'
                '<!-- field-start:statute --><p class="statutory-body">'
                f"{text}</p><!-- field-end:statute -->"
                '<!-- field-start:sourcecredit --><p class="source-credit">'
                '(Pub. L. 116&ndash;283, Jan. 1, 2021, 100 Stat. 1.)'
                "</p><!-- field-end:sourcecredit -->"
            )

        return (
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Title 10 '
            'fan-out witness</title><!-- AUTHORITIES-USC-TITLE-ENUM:10 --></head>'
            "<body><div>"
            + _section("2130a", first)
            + _section("16302", second)
            + "</div></body></html>"
        ).encode("utf-8")

    plaw = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<uslm xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        "<congress>116</congress><docNumber>283</docNumber>"
        "<approvedDate>2021-01-01</approvedDate></meta><main>"
        '<section identifier="/us/pl/116/283/s1"><num>SEC. 1. </num><content>'
        "The following sections of title 10, United States Code, are amended by "
        '<amendingAction type="delete">striking</amendingAction> '
        '“<quotedText>old</quotedText>” and '
        '<amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>new</quotedText>”:(1) Section 2130a(a)(1), relating to nurses. '
        '(2) Section 16302(d), relating to loans.'
        "</content></section></main></uslm>"
    ).encode()

    report = build_us_dry_run(
        before_htm=_htm("(a) (1) old.", "(d) old."),
        after_htm=_htm("(a) (1) new.", "(d) new."),
        plaw_blobs={"PL 116-283": plaw},
        title=10,
        before_year="2020",
        after_year="2021",
    )
    rows = {row.section_key: row for row in report.rows}
    assert set(rows) == {"10:2130a", "10:16302"}
    for key in rows:
        row = rows[key]
        assert row.row_status == USDryRunRowStatus.AGREE
        assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
        assert row.materialized_text == row.oracle_text
        assert "new" in row.materialized_text
        assert "old" not in row.materialized_text
    north_star = report.north_star()
    assert north_star["sections_materialized_in_agreement"] == 2
    assert north_star["missing_source_sections"] == []


def test_missing_source_section_is_the_honest_lowering_gap() -> None:
    report = _build()
    ns = report.north_star()
    # Denominator is the oracle changed count (2); numerator is the agreeing
    # section in that changed set (section 10). Section 30 is the missing gap.
    assert ns["oracle_changed_section_count"] == 2
    assert ns["sections_materialized_in_agreement"] == 1
    assert ns["coverage_fraction"] == pytest.approx(0.5)
    assert ns["missing_source_sections"] == ["99:30"]


def test_section_partition_is_disjoint_and_title_scoped() -> None:
    """Overlapping evidence remains visible without double-counting sections."""
    report = _build()
    residual = USDryRunSectionRow(
        op_id="synthetic:oracle-suspect",
        action="replace",
        target_address="title:99/section:30",
        section_key="99:30",
        row_status=USDryRunRowStatus.RESIDUAL,
        rule_id=US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID,
        disposition=DISPOSITION_ORACLE_SUSPECT,
        oracle_changed=True,
    )
    duplicate_residual = replace(
        residual,
        op_id="synthetic:missing-source-row",
        disposition=DISPOSITION_MISSING_SOURCE,
    )
    foreign_deferred_refusal = USDryRunRefusal(
        op_id="synthetic:foreign-deferred",
        rule_id=US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID,
        message="foreign title must not enter this report's section population",
        target_address="title:11/section:10",
    )
    report = replace(
        report,
        rows=report.rows + (residual, duplicate_residual),
        claimed_sections=report.claimed_sections + ("99:30",),
        refusals=report.refusals + (foreign_deferred_refusal,),
        lowering_deferred_sections=("99:10",),
    )

    partition = report.section_partition()
    assert report.deferred_op_section_keys() == frozenset({"99:10"})
    assert partition.changed == frozenset({"99:10", "99:30"})
    assert partition.agreement == frozenset({"99:10"})
    assert partition.oracle_suspect == frozenset({"99:30"})
    assert partition.overlapping_row_dispositions == frozenset({"99:30"})
    assert not partition.deferred_op
    assert partition.shadowed_deferred == frozenset({"99:10"})
    owned = (
        partition.agreement
        | partition.lawvm_wrong
        | partition.oracle_suspect
        | partition.missing_source
        | partition.sunset_reversion
        | partition.deferred_op
        | partition.unclassified
    )
    assert owned == partition.changed


def test_boundary_proof_unresolved_when_oracle_changed_a_section_we_did_not_claim() -> None:
    report = _build()
    proof = report.boundary_proof
    # The boundary is unresolved: section 30 changed in the oracle but is not in
    # the claimed set. It is surfaced as an unexplained changed path, never hidden.
    assert proof.boundary_proof_status == "unresolved"
    unexplained = {tuple(step) for step in proof.unexplained_changed_paths}
    assert (("title", "99"), ("section", "30")) in unexplained
    covered = {tuple(step) for step in proof.covered_changed_paths}
    assert (("title", "99"), ("section", "10")) in covered


def test_missing_source_gap_is_carried_in_the_agreement_surface() -> None:
    report = _build()
    surface = report.agreement_surface()
    families = {row["rule_id"]: row["family"] for row in surface["residuals"]}
    assert US_DRY_RUN_RESIDUAL_ORACLE_CHANGED_NOT_CLAIMED_RULE_ID in families
    assert families[US_DRY_RUN_RESIDUAL_ORACLE_CHANGED_NOT_CLAIMED_RULE_ID] == "source_footing_gap"


def test_deferred_op_on_oracle_changed_section_reclassifies_from_missing_source() -> None:
    # §0 guard-liveness: when LawVM lowers the right amendment but its statutory
    # effective date is after the after-edition cutoff, the op is deferred. If the
    # oracle's after-edition text already reflects that deferred amendment (OLRC
    # editorial pre-dating), the section must be reclassified from
    # missing_source → oracle_suspect, NOT left as a false-positive lowering gap.
    #
    # Oracle: section 10 changed between before/after editions (15-year → 19-year).
    # PLAW: amends section 10 but with "effective 1 year after enactment" (2025-01-01
    # > 2024-12-31 cutoff). The op is correctly deferred; section 10 is
    # oracle-changed-but-not-claimed → must be deferred_op, not missing_source.
    plaw_future = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<uslm xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        b'<congress>99</congress><docNumber>5</docNumber>'
        b'<approvedDate>2024-01-01</approvedDate></meta><main>'
        b'<section identifier="/us/pl/99/5/s1"><num value="1">SEC. 1. </num>'
        b'<content>Effective on the date that is 1 year after the date of '
        b'enactment of this Act, '
        b'<ref href="/us/usc/t99/s10">Section 10 of title 99, United '
        b'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        b'by <amendingAction type="delete">striking</amendingAction> '
        b'\xe2\x80\x9c<quotedText>15-year</quotedText>\xe2\x80\x9d and '
        b'<amendingAction type="insert">inserting</amendingAction> '
        b'\xe2\x80\x9c<quotedText>19-year</quotedText>\xe2\x80\x9d.'
        b'</content></section>'
        b'</main></uslm>'
    )
    report = _build(plaw_blobs={"PL 99-5": plaw_future})

    # The op was correctly deferred (future effective date).
    deferred = [
        r for r in report.refusals
        if r.rule_id == US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID
    ]
    assert deferred, "expected a deferred-op refusal"

    # Section 10 IS oracle-changed but NOT claimed (the only op targeting it was
    # deferred, so no materialization was attempted).
    ns = report.north_star()
    assert "99:10" in report.oracle_changed_sections
    assert "99:10" not in report.claimed_sections

    # Section 10 must be reclassified as deferred_op (oracle_suspect), NOT
    # missing_source (which would be a false-positive lowering gap).
    assert "99:10" not in ns["missing_source_sections"]
    assert "99:10" in ns.get("deferred_op_sections", [])

    # The agreement surface carries the deferred-inflated residual, not the
    # missing_source one.
    surface = report.agreement_surface()
    rule_ids = {r["rule_id"] for r in surface["residuals"]}
    assert US_DRY_RUN_DEFERRED_OP_INFLATED_AS_MISSING_SOURCE_RULE_ID in rule_ids
    # The missing_source residual for section 10 is NOT emitted.
    assert "99:10" not in {
        r["detail"].get("section_key", "")
        for r in surface["residuals"]
        if r["rule_id"] == US_DRY_RUN_RESIDUAL_ORACLE_CHANGED_NOT_CLAIMED_RULE_ID
    }


# ---------------------------------------------------------------------------
# Synthetic window: each residual disposition + refusals
# ---------------------------------------------------------------------------


def _plaw_bytes_with_target_and_strike(title: int, section: str, struck: str) -> bytes:
    """A minimal USLM PL striking ``struck`` and inserting "X" in title/section."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<uslm xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        "<congress>99</congress><docNumber>3</docNumber>"
        "<approvedDate>2024-01-01</approvedDate></meta><main><section><num>1</num>"
        f'<content><ref href="/us/usc/t{title}/s{section}">Section {section} of title '
        f"{title}, United States Code</ref>, <amendingAction type=\"amend\">is amended</amendingAction>"
        ' by <amendingAction type="delete">striking</amendingAction> '
        f"“<quotedText>{struck}</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>X</quotedText>”.</content></section></main></uslm>"
    ).encode()


def _plaw_bytes_insert_after_already_present() -> bytes:
    """PL 112-274-shaped typed insert-after witness for §123(a)."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<uslm xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        "<congress>112</congress><docNumber>274</docNumber>"
        "<approvedDate>2013-01-14</approvedDate></meta><main><section><num>1</num>"
        '<content><ref href="/us/usc/t35/s123/a">Section 123(a) of title 35, '
        'United States Code</ref>, <amendingAction type="amend">is amended</amendingAction>'
        ' by <amendingAction type="insert">inserting</amendingAction> '
        '“<quotedText>of this title</quotedText>” after '
        '“<quotedText>For purposes</quotedText>”.</content></section></main></uslm>'
    ).encode()


def _usc_html_for_idempotent_insert() -> bytes:
    return (
        '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        '<title>U.S.C. Title 35 synthetic idempotent insert</title>'
        "<!-- AUTHORITIES-USC-TITLE-ENUM:35 -->"
        "</head><body><div>"
        "<!-- expcite:TITLE 35-SYNTHETIC!@!CHAPTER 1-PROVISIONS!@!Sec. 123 -->"
        "<!-- field-start:head --><h3 class=\"section-head\">&sect;123. Micro entity</h3>"
        "<!-- field-end:head --><!-- field-start:statute -->"
        '<p class="statutory-body">(a) For purposes of this title, the term means a '
        "micro entity.</p>"
        "<!-- field-end:statute --><!-- field-start:sourcecredit -->"
        '<p class="source-credit">(Pub. L. 112–29, Sept. 16, 2011.)</p>'
        "<!-- field-end:sourcecredit --></div></body></html>"
    ).encode()


def test_idempotent_insert_is_visible_on_the_full_dry_run_path() -> None:
    """Guard-liveness: the production lower→materialize path emits the witness."""
    html = _usc_html_for_idempotent_insert()
    report = build_us_dry_run(
        before_htm=html,
        after_htm=html,
        plaw_blobs={"PL 112-274": _plaw_bytes_insert_after_already_present()},
        title=35,
        before_year="2010",
        after_year="2012",
    )

    row = {item.section_key: item for item in report.rows}["35:123"]
    assert row.materialized_text == row.oracle_text
    assert "of this title of this title" not in row.materialized_text
    observations = report.idempotent_text_insertions
    assert len(observations) == 1
    assert observations[0].op_id
    assert observations[0].target_address == "title:35/section:123/subsection:a"
    assert report.to_jsonable()["summary"]["idempotent_text_insert_count"] == 1


def test_strike_anchor_absent_from_the_section_is_refused_never_fuzzy_matched() -> None:
    # Strike a phrase that does not occur in section 10's before text: the target
    # node this op edits is absent from the window's before edition. We never
    # fuzzy-match; the op is REFUSED (mirroring REPEAL), not materialized. With this
    # the sole op as the only claim on the section, the section is not claimed at all
    # (a refusal makes no materialization claim) and never a wrong materialization.
    pl = _plaw_bytes_with_target_and_strike(99, "10", "nonexistent-phrase")
    report = _build({"PL 99-3": pl})
    rows = {row.section_key: row for row in report.rows}
    # No materialized row is published for a section whose only op was refused.
    assert "99:10" not in rows
    # The op surfaces as a visible typed refusal carrying the offending anchor.
    refusals = [r for r in report.refusals if r.rule_id == US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID]
    assert len(refusals) == 1
    assert "nonexistent-phrase" in refusals[0].message


def test_wrong_replacement_is_a_text_mismatch_residual_not_repaired_to_oracle() -> None:
    # Strike "15-year" but insert a WRONG replacement; the oracle says 19-year.
    pl = _plaw_bytes_with_target_and_strike(99, "10", "15-year")
    report = _build({"PL 99-3": pl})
    rows = {row.section_key: row for row in report.rows}
    row = rows["99:10"]
    assert row.row_status == "residual"
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert row.disposition == DISPOSITION_LAWVM_WRONG
    # Materialized text reflects OUR op (the X replacement), not the oracle
    # (19-year). No repair-to-oracle: the divergence is kept visible.
    assert "the X period" in row.materialized_text
    assert "15-year" not in row.materialized_text
    assert "19-year" in row.oracle_text


def test_off_title_op_is_refused_never_materialized_into_the_wrong_corpus() -> None:
    pl = _plaw_bytes_with_target_and_strike(7, "100", "anything")
    report = _build({"PL 99-3": pl})
    rule_ids = {refusal.rule_id for refusal in report.refusals}
    assert US_DRY_RUN_REFUSED_TARGET_NOT_TITLE_RULE_ID in rule_ids
    # No row was produced for an off-title op.
    assert report.rows == ()


def test_section_not_in_before_edition_is_refused() -> None:
    pl = _plaw_bytes_with_target_and_strike(99, "404", "anything")
    report = _build({"PL 99-3": pl})
    rule_ids = {refusal.rule_id for refusal in report.refusals}
    assert US_DRY_RUN_REFUSED_SECTION_NOT_IN_BEFORE_RULE_ID in rule_ids


def test_structural_repeal_op_is_refused_at_section_text_granularity() -> None:
    # A bare REPEAL of section 10 cannot be a section-text edit -> typed refusal.
    op = LegalOperation(
        op_id="synthetic-repeal",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("title", "99"), ("section", "10"))),
    )
    from lawvm.us_federal.dry_run import _materialize_one

    refusal = _materialize_one(op, "section 10 before text")
    from lawvm.us_federal.dry_run import USDryRunRefusal

    assert isinstance(refusal, USDryRunRefusal)
    assert refusal.rule_id == US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID


def test_whole_section_repeal_materializes_empty_only_for_exact_source_section() -> None:
    section = _section77_before()
    op = LegalOperation(
        op_id="synthetic-repeal-section-77",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(
            ("title", "11"),
            ("section", "77"),
        )),
    )
    outcome = _materialize_one(op, section.statutory_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal), outcome
    assert outcome == ("", "", "")

    # A container target must not inherit section-level deletion merely because
    # a section source node was supplied to the materializer.
    chapter_op = replace(
        op,
        op_id="synthetic-repeal-chapter",
        target=LegalAddress(path=(("title", "11"), ("chapter", "3"))),
    )
    refusal = _materialize_one(
        chapter_op,
        section.statutory_text,
        before_section=section,
    )
    assert isinstance(refusal, USDryRunRefusal)
    assert refusal.rule_id == US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID


def test_subsection_replace_when_source_tree_parse_is_ambiguous_is_source_footing_gap() -> None:
    # Section starts with unmarked prose (a definitions/intro sentence) before the
    # first enumerated marker, so the source-tree split emits an ambiguity finding
    # even though the paragraph level exists. The target label is missing, but the
    # gap is in the source tree, not the lowering.
    section = synthetic_usc_section(
        title=50,
        section="1881a",
        text=(
            "Notwithstanding any other provision of law, upon the issuance... "
            "(1) may not intentionally target any person known at the time of acquisition to be located in the United States. "
            "(2) may not intentionally target a person reasonably believed to be located outside the United States."
        ),
    )
    op = LegalOperation(
        op_id="replace-para-5",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("title", "50"),
                ("section", "1881a"),
                ("paragraph", "5"),
            )
        ),
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="5",
            text="(5) Replacement paragraph.",
        ),
    )
    outcome = _materialize_one(
        op, section.statutory_text, before_section=section
    )
    assert not isinstance(outcome, USDryRunRefusal)
    _materialized, rule_id, disposition = outcome
    assert rule_id == US_DRY_RUN_RESIDUAL_SOURCE_TREE_PARSE_AMBIGUOUS_RULE_ID
    assert disposition == DISPOSITION_MISSING_SOURCE


def test_source_tree_parse_ambiguous_not_fired_when_parse_is_clean_and_label_missing() -> None:
    # Control: section has clean markers, target level exists, label is missing.
    # No source-tree ambiguity, so the generic node-not-located residual stays.
    section = synthetic_usc_section(
        title=11,
        section="77",
        text="(1) The first paragraph. (2) The second paragraph.",
    )
    op = LegalOperation(
        op_id="replace-para-99",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("title", "11"),
                ("section", "77"),
                ("paragraph", "99"),
            )
        ),
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="99",
            text="(99) Replacement paragraph.",
        ),
    )
    outcome = _materialize_one(
        op, section.statutory_text, before_section=section
    )
    assert not isinstance(outcome, USDryRunRefusal)
    _materialized, rule_id, disposition = outcome
    assert rule_id == US_DRY_RUN_RESIDUAL_SUBSECTION_NODE_NOT_LOCATED_RULE_ID
    assert disposition == DISPOSITION_LAWVM_WRONG


def test_source_witnessed_act_section_cross_reference_rekey_is_oracle_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A typed section-reference mapping may explain an oracle-only projection."""

    def _htm(section40: str, section41: str) -> bytes:
        bodies = []
        for number, body in (("40", section40), ("41", section41)):
            bodies.append(
                f"<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. {number} -->"
                f'<!-- field-start:head --><h3 class="section-head">&sect;{number}. Test</h3>'
                "<!-- field-end:head --><!-- field-start:statute -->"
                f'<p class="statutory-body">{body}</p>'
                "<!-- field-end:statute -->"
            )
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body>"
            + "<div>"
            + "".join(bodies)
            + "</div></body></html>"
        ).encode("utf-8")

    source = OperationSource(statute_id="PL 99-400", enacted="2023-01-01")
    state_op = LegalOperation(
        op_id="PL 99-400#state",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "40"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="state", occurrence=1),
            replacement="State",
        ),
        source=source,
    )
    mapping_op = LegalOperation(
        op_id="PL 99-400#section-rekey",
        sequence=2,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "41"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="section 2432", occurrence=1),
            replacement="section 4351",
        ),
        source=source,
    )

    class _Report:
        enacted = "2023-01-01"
        instructions = ()

        def operations(self) -> tuple[LegalOperation, ...]:
            return (state_op, mapping_op)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *args, **kwargs: _Report(),
    )
    before = _htm(
        "The agency uses section 2432 of this title in its existing state.",
        "The agency uses section 2432 of this title.",
    )
    after = _htm(
        "The agency uses section 4351 of this title in its existing State.",
        "The agency uses section 4351 of this title.",
    )
    report = build_us_dry_run(
        before_htm=before,
        after_htm=after,
        plaw_blobs={"PL 99-400": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    rows = {row.section_key: row for row in report.rows}
    assert rows["99:40"].disposition == DISPOSITION_ORACLE_SUSPECT
    assert rows["99:40"].rule_id == US_DRY_RUN_RESIDUAL_ORACLE_CROSS_REFERENCE_REKEY_RULE_ID
    assert "section 2432" in rows["99:40"].materialized_text
    assert rows["99:41"].row_status == USDryRunRowStatus.AGREE

    negative = build_us_dry_run(
        before_htm=before,
        after_htm=_htm(
            "The agency uses section 9999 of this title in its existing State.",
            "The agency uses section 4351 of this title.",
        ),
        plaw_blobs={"PL 99-400": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert negative.rows[0].rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert negative.rows[0].disposition == DISPOSITION_LAWVM_WRONG

    suffix_negative = build_us_dry_run(
        before_htm=before,
        after_htm=_htm(
            "The agency uses section 2432a of this title in its existing State.",
            "The agency uses section 4351 of this title.",
        ),
        plaw_blobs={"PL 99-400": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert suffix_negative.rows[0].rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert suffix_negative.rows[0].disposition == DISPOSITION_LAWVM_WRONG

    foreign_mapping = replace(
        mapping_op,
        target=LegalAddress(path=(("title", "98"), ("section", "41"))),
    )

    class _ForeignTitleReport:
        enacted = "2023-01-01"
        instructions = ()

        def operations(self) -> tuple[LegalOperation, ...]:
            return (state_op, foreign_mapping)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *args, **kwargs: _ForeignTitleReport(),
    )
    foreign = build_us_dry_run(
        before_htm=before,
        after_htm=after,
        plaw_blobs={"PL 99-400": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    # The source witness remains valid even though its typed target is outside
    # the scored title; the operation is refused for replay, while the complete
    # text proof still classifies the OLRC-only projection.
    assert (
        foreign.rows[0].rule_id
        == US_DRY_RUN_RESIDUAL_ORACLE_CROSS_REFERENCE_REKEY_RULE_ID
    )
    assert foreign.rows[0].disposition == DISPOSITION_ORACLE_SUSPECT
    assert any(
        refusal.op_id == "PL 99-400#section-rekey"
        and refusal.rule_id == US_DRY_RUN_REFUSED_TARGET_NOT_TITLE_RULE_ID
        for refusal in foreign.refusals
    )


# ---------------------------------------------------------------------------
# Suffix-match recovery for bare-leaf sub-section targets (§0 owned heuristic,
# family ``target_resolution_recovery``).
#
# When the amendatory lowerer emits a target address with a sub-section segment
# (paragraph/subparagraph/clause) but WITHOUT a parent subsection segment —
# ``title:10/section:2432/paragraph:1`` instead of the full
# ``title:10/section:2432/subsection:b/paragraph:1`` — the materializer's strict
# equality matcher (``_locate_subsection_text``) used to refuse the op as
# ``us_dry_run_residual_subsection_target_node_not_located_in_before_section``
# even when the targeted node was unambiguously present in the source-tree split.
# The suffix-match fallback in ``_locate_subsection_text_resolved`` recovers the
# unambiguous parent the lowerer dropped when EXACTLY ONE source-tree node ends
# with the target's segments; multiple matches still refuse (§1.1 no silent target
# hijacking). The recovery is owned by
# ``US_DRY_RUN_RECOVERED_BARE_LEAF_TARGET_VIA_UNIQUE_SUFFIX_RULE_ID`` and surfaces
# as a typed ``USDryRunTargetRecovery`` witness on the report.
# ---------------------------------------------------------------------------


def _compound_section_child_scope_witness_operations() -> tuple[LegalOperation, LegalOperation]:
    source_parent = OperationSource(
        statute_id="PL 99-902",
        raw_text='(1) by striking “(1)”; and',
    )
    source_child = OperationSource(
        statute_id="PL 99-902",
        raw_text="(2) by striking paragraph (2).",
    )
    section_target = LegalAddress(
        path=(("title", "10"), ("section", "5022-synth"))
    )
    parent_strike = LegalOperation(
        op_id="/us/pl/99/902/s1/u/1",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=section_target,
        source=source_parent,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.DELETE,
            selector=TextSelector(match_text="(1)"),
        ),
    )
    child_repeal = LegalOperation(
        op_id="/us/pl/99/902/s1/u/2",
        sequence=2,
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            path=(
                ("title", "10"),
                ("section", "5022-synth"),
                ("paragraph", "2"),
            )
        ),
        source=source_child,
    )
    return parent_strike, child_repeal


def test_compound_section_child_scope_recovery_uses_typed_source_group() -> None:
    section = synthetic_usc_section(
        title=10,
        section="5022-synth",
        text=(
            "(a)(1) First run-in. (2) Second a. (b) Other. "
            "(1) First b. (2) Second b."
        ),
    )
    parent_strike, child_repeal = _compound_section_child_scope_witness_operations()
    resolution = _resolve_compound_section_child_scope(
        child_repeal,
        (parent_strike, child_repeal),
        1,
        section,
        section.statutory_text,
    )
    assert resolution is not None
    assert resolution.original_segments == (("paragraph", "2"),)
    assert resolution.resolved_segments == (
        ("subsection", "a"),
        ("paragraph", "2"),
    )
    assert resolution.operation.target.path == (
        ("title", "10"),
        ("section", "5022-synth"),
        ("subsection", "a"),
        ("paragraph", "2"),
    )
    assert (
        US_DRY_RUN_RECOVERED_COMPOUND_SECTION_CHILD_SCOPE_RULE_ID
        in resolution.operation.provenance_tags
    )


def test_compound_section_child_scope_recovery_refuses_non_adjacent_group() -> None:
    section = synthetic_usc_section(
        title=10,
        section="5022-synth",
        text=(
            "(a)(1) First run-in. (2) Second a. (b) Other. "
            "(1) First b. (2) Second b."
        ),
    )
    parent_strike, child_repeal = _compound_section_child_scope_witness_operations()
    unrelated = replace(
        parent_strike,
        op_id="/us/pl/99/902/s1/u/1b",
        sequence=2,
        source=OperationSource(
            statute_id="PL 99-902",
            raw_text="(1b) by striking an unrelated phrase.",
        ),
    )
    child_repeal = replace(child_repeal, sequence=3)
    assert (
        _resolve_compound_section_child_scope(
            child_repeal,
            (parent_strike, unrelated, child_repeal),
            2,
            section,
            section.statutory_text,
        )
        is None
    )


def _bare_leaf_unique_match_section() -> UscSection:
    """Section whose only ``paragraph:1`` lives under ``subsection:b``.

    Subsection (a) has no paragraphs; only (b) carries (1) and (2). So a bare-leaf
    ``paragraph:1`` target (no parent subsection prefix) has a UNIQUE source-tree
    match ending with ``paragraph:1`` — exactly the bare-leaf shape on the title 10
    2018->2020 §2432 family of amendments.
    """
    return synthetic_usc_section(
        title=10,
        section="2432",
        text=(
            "(a) Subsection A has no paragraphs. "
            "(b) Authority is granted. "
            "(1) The first paragraph mentions a 15-year window. "
            "(2) The second paragraph stands alone."
        ),
    )


def test_locate_subsection_text_resolved_returns_none_when_strict_match_present() -> None:
    # Sanity: when the address names the full path ``.../subsection:b/paragraph:1``,
    # the strict-equality matcher resolves without firing the recovery. The resolved
    # segments equal the target segments (the §0 recovery signal must stay silent).
    section = _bare_leaf_unique_match_section()
    full = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2432"),
            ("subsection", "b"),
            ("paragraph", "1"),
        )
    )
    resolved = _locate_subsection_text_resolved(section, full)
    assert resolved is not None
    assert resolved.text == "(1) The first paragraph mentions a 15-year window."
    assert resolved.resolved_segments == _subsection_segments(full)


def test_locate_subsection_text_resolved_recovers_unique_bare_leaf_via_suffix_match() -> None:
    # The lowerer emitted a bare-leaf address (no parent ``subsection:b``
    # prefix). The strict-equality matcher would refuse; the suffix-match
    # fallback finds exactly one source-tree node ending with ``paragraph:1``
    # (the one under subsection (b)) and recovers the parent. The resolved
    # segments carry the recovered ancestor (the witness for §0 ownership).
    section = _bare_leaf_unique_match_section()
    bare_leaf = LegalAddress(
        path=(("title", "10"), ("section", "2432"), ("paragraph", "1"))
    )
    resolved = _locate_subsection_text_resolved(section, bare_leaf)
    assert resolved is not None
    assert resolved.text == "(1) The first paragraph mentions a 15-year window."
    # The recovered ancestor is the missing subsection:b prefix.
    assert resolved.resolved_segments == (("subsection", "b"), ("paragraph", "1"))
    assert resolved.resolved_segments != _subsection_segments(bare_leaf)


def test_locate_subsection_text_resolved_refuses_when_suffix_match_is_ambiguous() -> None:
    # §1.1 firewall: when MORE THAN ONE source-tree node ends with the target's
    # segments (paragraph:1 under both subsection:a and subsection:b), the
    # recovery MUST refuse rather than hijack one. The bare-leaf target stays
    # unlocated and the existing typed residual path takes over at the caller.
    section = synthetic_usc_section(
        title=10,
        section="2432-amb",
        text=(
            "(a) Subsection A. "
            "(1) Paragraph A1. "
            "(b) Subsection B. "
            "(1) Paragraph B1. "
            "(2) Paragraph B2."
        ),
    )
    bare_leaf = LegalAddress(
        path=(("title", "10"), ("section", "2432-amb"), ("paragraph", "1"))
    )
    resolved = _locate_subsection_text_resolved(section, bare_leaf)
    assert resolved is None


def _intervening_source_container_section(*, duplicate_child: bool = False) -> UscSection:
    """Build a flat-edition witness with a source-only paragraph container.

    The amendatory citation can name ``subsection:d/subparagraph:A`` while the
    annual source exposes ``subsection:d/paragraph:1/subparagraph:A``.  The
    leading paragraph (1) outside ``(d)`` seeds the marker resolver so the
    deliberately ambiguous single-letter subsection opener is still typed.
    """
    paragraphs = [
        UscStatutoryParagraph(1, "statutory-body-1em", "(1) Prefix context."),
        UscStatutoryParagraph(0, "statutory-body", "(d) Defined—"),
        UscStatutoryParagraph(1, "statutory-body-1em", "(1) Existing intro."),
        UscStatutoryParagraph(2, "statutory-body-2em", "(A) alpha; or"),
        UscStatutoryParagraph(2, "statutory-body-2em", "(B) beta."),
        UscStatutoryParagraph(1, "statutory-body-1em", "(2) Existing removed."),
    ]
    if duplicate_child:
        paragraphs.extend(
            (
                UscStatutoryParagraph(1, "statutory-body-1em", "(3) Another container."),
                UscStatutoryParagraph(2, "statutory-body-2em", "(A) duplicate."),
            )
        )
    paragraphs.append(UscStatutoryParagraph(0, "statutory-body", "(e) Next."))
    return UscSection(
        title=10,
        section="2036-container",
        heading="",
        address=LegalAddress(
            path=(("title", "10"), ("section", "2036-container"))
        ),
        statutory_text=" ".join(paragraph.text for paragraph in paragraphs),
        source_credit_raw="",
        repealed=False,
        paragraphs=tuple(paragraphs),
    )


def _source_parent_path_section() -> UscSection:
    """Publisher-heading witness with unmarked ``h/j/k/m`` body carriers."""
    paragraphs = (
        UscStatutoryParagraph(
            1,
            "statutory-body-1em",
            "(1) old h child.",
            source_parent_path=(("subsection", "h"),),
        ),
        UscStatutoryParagraph(
            1,
            "statutory-body-1em",
            "(2) old h second.",
            source_parent_path=(("subsection", "h"),),
        ),
        UscStatutoryParagraph(
            1,
            "statutory-body-1em",
            "(1) old j child.",
            source_parent_path=(("subsection", "j"),),
        ),
        UscStatutoryParagraph(
            0,
            "statutory-body",
            "For purposes of this subsection, old k body.",
            source_parent_path=(("subsection", "k"),),
        ),
        UscStatutoryParagraph(
            0,
            "statutory-body",
            "For purposes of this subsection, old m body.",
            source_parent_path=(("subsection", "m"),),
        ),
    )
    return UscSection(
        title=42,
        section="247d-test",
        heading="",
        address=LegalAddress(
            path=(("title", "42"), ("section", "247d-test"))
        ),
        statutory_text=" ".join(paragraph.text for paragraph in paragraphs),
        source_credit_raw="",
        repealed=False,
        paragraphs=paragraphs,
    )


def test_source_parent_path_recovers_unmarked_subsection_replace_and_projects_root_marker() -> None:
    section = _source_parent_path_section()
    recoveries: list[USDryRunTargetRecovery] = []
    projections = []
    operation = LegalOperation(
        op_id="source-parent-h-replace",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("title", "42"),
                ("section", "247d-test"),
                ("subsection", "h"),
            )
        ),
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="h",
            text="(h) (1) new h child. (2) new h second.",
        ),
    )
    outcome = _materialize_one(
        operation,
        section.statutory_text,
        before_section=section,
        recoveries=recoveries,
        structural_projections=projections,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert "(h)" not in materialized
    assert "(1) new h child. (2) new h second." in materialized
    assert {
        recovery.rule_id for recovery in recoveries
    } == {US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_SOURCE_PARENT_PATH_RULE_ID}
    assert len(projections) == 1
    assert projections[0].rule_id == US_DRY_RUN_SOURCE_PARENT_PATH_BODY_PROJECTION_RULE_ID
    assert projections[0].mode == "source_parent_path_body_projection"
    assert projections[0].source_parent_path == (("subsection", "h"),)


def test_source_parent_path_keeps_typed_subsection_catchline_before_children() -> None:
    """An enacted catchline is not the transport marker projection removes."""
    section = UscSection(
        title=42,
        section="247d-catchline",
        heading="",
        address=LegalAddress(
            path=(("title", "42"), ("section", "247d-catchline"))
        ),
        statutory_text="(1) old body.",
        source_credit_raw="",
        repealed=False,
        paragraphs=(
            UscStatutoryParagraph(
                indent_depth=1,
                css_class="statutory-body-1em",
                text="(1) old body.",
                source_parent_path=(("subsection", "a"),),
            ),
        ),
    )
    subsection_text = "(a) Notification.—(1) replacement body."
    operation = LegalOperation(
        op_id="source-parent-a-catchline",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("title", "42"), ("section", "247d-catchline"), ("subsection", "a"))
        ),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text=subsection_text,
            children=(
                IRNode(
                    kind=IRNodeKind.SUBSECTION,
                    label="a",
                    text=subsection_text,
                    children=(
                        IRNode(
                            kind=IRNodeKind.PARAGRAPH,
                            label="1",
                            text="(1) replacement body.",
                        ),
                    ),
                ),
            ),
        ),
    )
    projections = []
    outcome = _materialize_one(
        operation,
        section.statutory_text,
        before_section=section,
        structural_projections=projections,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == subsection_text
    assert projections == []


def test_source_parent_path_identity_renumber_carries_occupied_crosswalk_then_inserts_new_markerless_body() -> None:
    section = _source_parent_path_section()
    node_overrides = {
        _subsection_segments(node.address): node.text
        for node in split_statutory_subsections(section)[0]
    }
    pending_rekeys = []
    migrations = []

    def subsection_address(label: str) -> LegalAddress:
        return LegalAddress(
            path=(
                ("title", "42"),
                ("section", "247d-test"),
                ("subsection", label),
            )
        )

    def renumber(op_id: str, source: str, destination: str) -> None:
        nonlocal node_overrides
        outcome = _materialize_one(
            LegalOperation(
                op_id=op_id,
                sequence=len(migrations) + 1,
                action=StructuralAction.RENUMBER,
                target=subsection_address(source),
                destination=subsection_address(destination),
            ),
            section.statutory_text,
            before_section=section,
            node_overrides=node_overrides,
            pending_rekeys=pending_rekeys,
            migration_observations=migrations,
        )
        assert not isinstance(outcome, USDryRunRefusal), outcome
        running, signal_rule_id, disposition = outcome
        assert running == section.statutory_text
        assert signal_rule_id == ""
        assert disposition == ""

    # k -> m is identity-only and m is occupied; m -> o frees the destination,
    # after which the pending k identity activates without changing body text.
    renumber("source-parent-k-to-m", "k", "m")
    renumber("source-parent-m-to-o", "m", "o")
    assert not pending_rekeys
    assert [observation.state for observation in migrations] == [
        "pending",
        "materialized",
        "activated",
    ]
    assert {
        observation.rule_id for observation in migrations
    } == {
        US_DRY_RUN_RENUMBER_SOURCE_PARENT_PATH_IDENTITY_REKEY_RULE_ID,
        US_DRY_RUN_RENUMBER_PENDING_DESTINATION_ACTIVATED_RULE_ID,
    }

    insert = LegalOperation(
        op_id="source-parent-new-k-after-j",
        sequence=3,
        action=StructuralAction.INSERT,
        target=subsection_address("k"),
        anchor=subsection_address("j"),
        witness_rule_id=RULE_INSERT_NODE_AFTER,
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="k",
            text="(k) (1) newly inserted k body.",
        ),
    )
    projections = []
    outcome = _materialize_one(
        insert,
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
        structural_projections=projections,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert "(k) (1) newly inserted k body." not in materialized
    assert "(1) newly inserted k body." in materialized
    assert materialized.index("(1) newly inserted k body.") > materialized.index(
        "(1) old j child."
    )
    assert projections[0].rule_id == US_DRY_RUN_SOURCE_PARENT_PATH_BODY_PROJECTION_RULE_ID


def test_source_parent_path_recovery_refuses_noncontiguous_metadata_span() -> None:
    paragraphs = (
        UscStatutoryParagraph(
            1,
            "statutory-body-1em",
            "first h body",
            source_parent_path=(("subsection", "h"),),
        ),
        UscStatutoryParagraph(
            1,
            "statutory-body-1em",
            "j body",
            source_parent_path=(("subsection", "j"),),
        ),
        UscStatutoryParagraph(
            1,
            "statutory-body-1em",
            "second h body",
            source_parent_path=(("subsection", "h"),),
        ),
    )
    section = UscSection(
        title=42,
        section="source-parent-negative",
        heading="",
        address=LegalAddress(
            path=(("title", "42"), ("section", "source-parent-negative"))
        ),
        statutory_text=" ".join(paragraph.text for paragraph in paragraphs),
        source_credit_raw="",
        repealed=False,
        paragraphs=paragraphs,
    )
    target = LegalAddress(
        path=(
            ("title", "42"),
            ("section", "source-parent-negative"),
            ("subsection", "h"),
        )
    )
    assert _locate_subsection_text_resolved(section, target) is None


def test_typed_child_codification_projection_is_classified_on_full_dry_run_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A source-faithful paragraph payload may use Act labels the oracle codifies."""

    def edition(body: str) -> bytes:
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            '<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>'
            '<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 77 -->'
            '<!-- field-start:head --><h3 class="section-head">&sect;77. Demo</h3>'
            f'<!-- field-end:head --><!-- field-start:statute --><p class="statutory-body">'
            f"{body}</p><!-- field-end:statute --></div></body></html>"
        ).encode()

    source_child = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="1",
        text=(
            "(1) In general.—The Director may provide research endowments— "
            "(A) under section 736; and (B) under section 464z–4."
        ),
    )
    operation = LegalOperation(
        op_id="PL 99-77/s1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("title", "99"), ("section", "77"), ("paragraph", "1"))
        ),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text=source_child.text,
            children=(source_child,),
        ),
        source=OperationSource(
            statute_id="PL 99-77",
            enacted="2024-01-01",
            raw_text=(
                "Paragraph (1) of section 77 of the Act is amended to read as follows:"
            ),
        ),
        provenance_tags=("us_amend_to_read_typed_child_scope",),
    )

    class _Report:
        enacted = "2024-01-01"
        findings = ()
        title_targets = ("title 99",)

        @staticmethod
        def operations() -> tuple[LegalOperation, ...]:
            return (operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *_args, **_kwargs: _Report(),
    )
    before = edition(
        "(1) In general.—The Director may provide research endowments— "
        "(A) under section 293; and (B) under section 285t–1."
    )
    after = edition(
        "The Director may provide research endowments&mdash; "
        "(A) under section 293 of this title; and (B) under section 285t&ndash;1 of this title."
    )
    report = build_us_dry_run(
        before_htm=before,
        after_htm=after,
        plaw_blobs={"PL 99-77": b"<lawDoc/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    row = next(item for item in report.rows if item.section_key == "99:77")
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert (
        row.rule_id
        == US_DRY_RUN_RESIDUAL_ORACLE_TYPED_CHILD_CODIFIED_REFERENCE_PROJECTION_RULE_ID
    )
    assert "section 736" in row.materialized_text
    assert "section 293 of this title" in row.oracle_text

    # Nearby valid shape: remove the typed child-scope provenance.  The same
    # text mismatch remains billable rather than acquiring oracle authority.
    unowned = replace(operation, provenance_tags=())

    class _UnownedReport(_Report):
        @staticmethod
        def operations() -> tuple[LegalOperation, ...]:
            return (unowned,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *_args, **_kwargs: _UnownedReport(),
    )
    negative = build_us_dry_run(
        before_htm=before,
        after_htm=after,
        plaw_blobs={"PL 99-77": b"<lawDoc/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    negative_row = next(item for item in negative.rows if item.section_key == "99:77")
    assert negative_row.disposition == DISPOSITION_LAWVM_WRONG


def test_target_recovery_preserves_explicit_parent_through_source_container() -> None:
    section = _intervening_source_container_section()
    target = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2036-container"),
            ("subsection", "d"),
            ("subparagraph", "A"),
        )
    )
    resolved = _locate_subsection_text_resolved(section, target)
    assert resolved is not None
    assert resolved.text == "(A) alpha; or"
    assert resolved.resolved_segments == (
        ("subsection", "d"),
        ("paragraph", "1"),
        ("subparagraph", "A"),
    )
    assert resolved.recovery_rule_id == (
        US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_INTERVENING_SOURCE_CONTAINER_RULE_ID
    )


def test_target_recovery_refuses_duplicate_intervening_source_containers() -> None:
    section = _intervening_source_container_section(duplicate_child=True)
    target = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2036-container"),
            ("subsection", "d"),
            ("subparagraph", "A"),
        )
    )
    # The explicit subsection scope is not enough to choose between two source
    # containers; §1.1 keeps the target unresolved instead of taking the first
    # dictionary/source occurrence.
    assert _locate_subsection_text_resolved(section, target) is None


def test_parent_add_at_end_preserves_source_container_paths_for_renumbering() -> None:
    section = _intervening_source_container_section()
    section_path = (("title", "10"), ("section", "2036-container"))

    def address(*segments: tuple[str, str]) -> LegalAddress:
        return LegalAddress(path=section_path + segments)

    operations = (
        LegalOperation(
            op_id="container-patch",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=address(("subsection", "d")),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="(1) Existing intro.", occurrence=1),
                replacement="Existing intro.",
            ),
        ),
        LegalOperation(
            op_id="container-repeal",
            sequence=2,
            action=StructuralAction.REPEAL,
            target=address(("subsection", "d"), ("paragraph", "2")),
        ),
        LegalOperation(
            op_id="container-renumber-a",
            sequence=3,
            action=StructuralAction.RENUMBER,
            target=address(("subsection", "d"), ("subparagraph", "A")),
            destination=address(("subsection", "d"), ("paragraph", "1")),
        ),
        LegalOperation(
            op_id="container-renumber-b",
            sequence=3,
            action=StructuralAction.RENUMBER,
            target=address(("subsection", "d"), ("subparagraph", "B")),
            destination=address(("subsection", "d"), ("paragraph", "2")),
        ),
        LegalOperation(
            op_id="container-patch-renumbered-b",
            sequence=4,
            action=StructuralAction.TEXT_PATCH,
            target=address(("subsection", "d"), ("paragraph", "2")),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="beta.", occurrence=1),
                replacement="beta amended.",
            ),
        ),
        LegalOperation(
            op_id="container-add-at-end",
            sequence=5,
            action=StructuralAction.INSERT,
            target=address(("subsection", "d")),
            anchor=address(("subsection", "d")),
            payload=IRNode(kind=IRNodeKind.CONTENT, text="(3) New paragraph."),
        ),
    )
    nodes, findings = split_statutory_subsections(section)
    assert findings == []
    overrides = {_subsection_segments(node.address): node.text for node in nodes}
    running = section.statutory_text
    recoveries: list[USDryRunTargetRecovery] = []
    pending_rekeys = []
    observations = []
    for index, operation in enumerate(operations):
        outcome = _materialize_one(
            operation,
            running,
            before_section=section,
            node_overrides=overrides,
            recoveries=recoveries,
            pending_rekeys=pending_rekeys,
            migration_observations=observations,
            rekey_destination=_renumber_destination_used_later(
                operation,
                operations[index + 1 :],
                section,
                operations[:index],
            ),
        )
        assert not isinstance(outcome, USDryRunRefusal), outcome
        materialized, signal_rule_id, disposition = outcome
        assert signal_rule_id == ""
        assert disposition == ""
        running = materialized

    assert "(1) alpha;" in running
    assert "(2) beta amended." in running
    assert "(3) New paragraph." in running
    # Paragraph (1) remains an occupied native destination in this synthetic
    # witness, so the A→(1) lineage stays pending; it is visible through the
    # typed migration observation rather than overwriting that incumbent.
    assert len(pending_rekeys) == 1
    assert pending_rekeys[0].to_address.endswith("/paragraph:1")
    assert observations[0].state == "pending"
    assert {
        recovery.rule_id
        for recovery in recoveries
        if recovery.op_id.startswith("container-renumber")
    } == {
        US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_INTERVENING_SOURCE_CONTAINER_RULE_ID
    }


def test_parent_append_follows_vacated_destination_after_compound_renumber() -> None:
    """A later parent append must see a child rekeyed by an earlier compound act."""
    section_path = (("title", "23"), ("section", "608-append-rekey"))
    paragraphs = (
        UscStatutoryParagraph(0, "statutory-body", "(a) Funding.—"),
        UscStatutoryParagraph(1, "statutory-body-1em", "(3) Existing."),
        UscStatutoryParagraph(1, "statutory-body-1em", "(4) Removed."),
        UscStatutoryParagraph(1, "statutory-body-1em", "(5) Availability."),
    )
    section = UscSection(
        title=23,
        section="608-append-rekey",
        heading="",
        address=LegalAddress(path=section_path),
        statutory_text=" ".join(paragraph.text for paragraph in paragraphs),
        source_credit_raw="",
        repealed=False,
        paragraphs=paragraphs,
    )

    def address(*segments: tuple[str, str]) -> LegalAddress:
        return LegalAddress(path=section_path + segments)

    operations = (
        LegalOperation(
            op_id="compound-repeal-4",
            sequence=1,
            action=StructuralAction.REPEAL,
            target=address(("subsection", "a"), ("paragraph", "4")),
        ),
        LegalOperation(
            op_id="compound-renumber-5-to-4",
            sequence=1,
            action=StructuralAction.RENUMBER,
            target=address(("subsection", "a"), ("paragraph", "5")),
            destination=address(("subsection", "a"), ("paragraph", "4")),
        ),
        LegalOperation(
            op_id="compound-append-5",
            sequence=2,
            action=StructuralAction.INSERT,
            target=address(("subsection", "a")),
            anchor=address(("subsection", "a")),
            payload=IRNode(kind=IRNodeKind.PARAGRAPH, text="(5) New administrative costs."),
            witness_rule_id=RULE_ADD_AT_END,
        ),
    )
    overrides = {
        _subsection_segments(node.address): node.text
        for node in split_statutory_subsections(section)[0]
    }
    running = section.statutory_text
    for index, operation in enumerate(operations):
        outcome = _materialize_one(
            operation,
            running,
            before_section=section,
            node_overrides=overrides,
            rekey_destination=_renumber_destination_used_later(
                operation,
                operations[index + 1 :],
                section,
                operations[:index],
            ),
        )
        assert not isinstance(outcome, USDryRunRefusal), outcome
        running, signal_rule_id, disposition = outcome
        assert signal_rule_id == ""
        assert disposition == ""

    assert running.index("(4) Availability.") < running.index(
        "(5) New administrative costs."
    )
    assert "(4) Removed." not in running


def test_renumber_resolves_case_normalized_source_marker_and_preserves_style() -> None:
    """A typed lowerer address may lowercase a source tree's uppercase marker.

    The source path is unique, so the case-only identity recovery is admissible;
    an ambiguity would stay unresolved.  The relabel keeps the source marker's
    uppercase presentation instead of emitting a lowercase statutory token.
    """
    section = synthetic_usc_section(
        title=10,
        section="2036-case",
        text=(
            "(g) Definitions. (2) Covered subjects means— "
            "(J) quantum information sciences; (K) cybersecurity."
        ),
    )
    target = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2036-case"),
            ("subsection", "g"),
            ("paragraph", "2"),
            ("subparagraph", "j"),
        )
    )
    destination = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2036-case"),
            ("subsection", "g"),
            ("paragraph", "2"),
            ("subparagraph", "q"),
        )
    )
    op = LegalOperation(
        op_id="case-normalized-renumber",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=target,
        destination=destination,
    )
    nodes, findings = split_statutory_subsections(section)
    assert findings == []
    overrides = {_subsection_segments(node.address): node.text for node in nodes}
    recoveries: list[USDryRunTargetRecovery] = []
    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
        node_overrides=overrides,
        recoveries=recoveries,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, rule_id, disposition = outcome
    assert rule_id == ""
    assert disposition == ""
    assert "(Q) quantum information sciences" in materialized
    assert "(J) quantum information sciences" not in materialized
    assert recoveries == [
        USDryRunTargetRecovery(
            op_id="case-normalized-renumber",
            target_address=str(target),
            target_segments=_subsection_segments(target),
            resolved_node_segments=(
                ("subsection", "g"),
                ("paragraph", "2"),
                ("subparagraph", "J"),
            ),
            rule_id=US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_CASE_NORMALIZED_LABEL_RULE_ID,
        )
    ]
    assert recoveries[0].to_jsonable()["rule_id"] == (
        US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_CASE_NORMALIZED_LABEL_RULE_ID
    )


def test_case_normalized_target_refuses_duplicate_identity_paths() -> None:
    """Case normalization must not choose between duplicate source identities."""
    section = synthetic_usc_section(
        title=10,
        section="2036-case-amb",
        text=(
            "(g) Definitions. (2) Covered subjects means— "
            "(J) first spelling; (J) duplicate spelling."
        ),
    )
    target = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2036-case-amb"),
            ("subsection", "g"),
            ("paragraph", "2"),
            ("subparagraph", "j"),
        )
    )
    assert _locate_subsection_text_resolved(section, target) is None


def test_locate_subsection_text_backwards_compatible_wrapper_still_returns_text() -> None:
    # The deprecated single-string wrapper still returns the node text on both a
    # strict match and a recovery; existing direct callers (no evidence path) keep
    # working byte-for-byte. Tests that import ``_locate_subsection_text`` should
    # not need to call ``_locate_subsection_text_resolved`` to keep existing
    # assertions passing.
    section = _bare_leaf_unique_match_section()
    bare_leaf = LegalAddress(
        path=(("title", "10"), ("section", "2432"), ("paragraph", "1"))
    )
    text = _locate_subsection_text(section, bare_leaf)
    assert text == "(1) The first paragraph mentions a 15-year window."


def test_text_replace_on_bare_leaf_target_materializes_via_suffix_match_recovery() -> None:
    # End-to-end: a TEXT_REPLACE op with a bare-leaf ``paragraph:1`` target is
    # applied to the UNIQUE source-tree node the recovery resolves to. Without
    # the fix this op would emit
    # ``us_dry_run_residual_subsection_target_node_not_located_in_before_section``
    # (lawvm_wrong). With the fix the patch lands inside subsection (b)'s
    # paragraph (1) text only — never widens onto the whole section, never
    # hijacks a sibling — and the recovery observation is emitted with its
    # witness (op_id, target_segments, resolved_node_segments).
    section = _bare_leaf_unique_match_section()
    op = LegalOperation(
        op_id="strike-15y-in-para-1",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("title", "10"), ("section", "2432"), ("paragraph", "1"))
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="15-year", occurrence=1),
            replacement="20-year",
        ),
    )
    recoveries: list[USDryRunTargetRecovery] = []
    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
        recoveries=recoveries,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, rule_id, _disposition = outcome
    assert rule_id == ""  # recovery is non-blocking: the patch landed.
    # Only the targeted paragraph (1) under subsection (b) was rewritten.
    assert "(1) The first paragraph mentions a 20-year window." in materialized
    assert "15-year" not in materialized
    # Subsection (a) prose and paragraph (2) survived untouched (no hijack).
    assert "(a) Subsection A has no paragraphs." in materialized
    assert "(2) The second paragraph stands alone." in materialized

    # The §0 typed emission carries the witness.
    assert len(recoveries) == 1
    recovery = recoveries[0]
    assert recovery.op_id == "strike-15y-in-para-1"
    assert recovery.target_segments == (("paragraph", "1"),)
    assert recovery.resolved_node_segments == (("subsection", "b"), ("paragraph", "1"))
    assert recovery.family == "target_resolution_recovery"
    assert recovery.to_jsonable()["rule_id"] == (
        US_DRY_RUN_RECOVERED_BARE_LEAF_TARGET_VIA_UNIQUE_SUFFIX_RULE_ID
    )


def test_text_replace_on_bare_leaf_target_refuses_when_suffix_match_ambiguous() -> None:
    # §1.1 firewall at the materializer: when the suffix match is ambiguous (two
    # distinct ``paragraph:1`` source-tree nodes), the materializer MUST NOT
    # hijack one. The recovery observation list stays empty and the existing
    # typed residual fires (lawvm_wrong — the lowerer's bare-leaf address was
    # genuinely under-specified for this section shape).
    section = synthetic_usc_section(
        title=10,
        section="2432-amb",
        text=(
            "(a) Subsection A. "
            "(1) Paragraph A1 has the 15-year anchor. "
            "(b) Subsection B. "
            "(1) Paragraph B1 has the 15-year anchor too. "
            "(2) Paragraph B2."
        ),
    )
    op = LegalOperation(
        op_id="strike-15y-in-para-1-ambiguous",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("title", "10"), ("section", "2432-amb"), ("paragraph", "1"))
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="15-year", occurrence=1),
            replacement="20-year",
        ),
    )
    recoveries: list[USDryRunTargetRecovery] = []
    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
        recoveries=recoveries,
    )
    assert not isinstance(outcome, USDryRunRefusal)
    _materialized, rule_id, disposition = outcome
    assert rule_id == US_DRY_RUN_RESIDUAL_SUBSECTION_NODE_NOT_LOCATED_RULE_ID
    assert disposition == DISPOSITION_LAWVM_WRONG
    assert recoveries == []


def test_repeated_bare_leaf_patches_compose_via_resolved_node_overrides() -> None:
    # When a prior op against the SAME resolved node wrote its new text under the
    # resolved (full) segments key — e.g. an op with a fully qualified target
    # ``subsection:b/paragraph:1`` followed by a bare-leaf ``paragraph:1`` op —
    # the bare-leaf op must act on the RUNNING text the prior patch produced,
    # not the now-stale pristine before-edition span. This is the multi-patch
    # composition the recovery must keep intact.
    section = _bare_leaf_unique_match_section()
    full_target = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2432"),
            ("subsection", "b"),
            ("paragraph", "1"),
        )
    )
    bare_leaf = LegalAddress(
        path=(("title", "10"), ("section", "2432"), ("paragraph", "1"))
    )
    op_full = LegalOperation(
        op_id="patch-1-full",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=full_target,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="15-year", occurrence=1),
            replacement="20-year",
        ),
    )
    op_bare = LegalOperation(
        op_id="patch-2-bare",
        sequence=2,
        action=StructuralAction.TEXT_PATCH,
        target=bare_leaf,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="20-year", occurrence=1),
            replacement="25-year",
        ),
    )
    recoveries: list[USDryRunTargetRecovery] = []
    seeded_overrides: dict[tuple[tuple[str, str], ...], str] = {}
    outcome1 = _materialize_one(
        op_full,
        section.statutory_text,
        before_section=section,
        node_overrides=seeded_overrides,
        recoveries=recoveries,
    )
    assert not isinstance(outcome1, USDryRunRefusal), outcome1
    materialized_1, rule_1, _ = outcome1
    assert rule_1 == ""
    assert "(1) The first paragraph mentions a 20-year window." in materialized_1
    # The first op had a fully-specified address: no recovery.
    assert recoveries == []

    outcome2 = _materialize_one(
        op_bare,
        materialized_1,
        before_section=section,
        node_overrides=seeded_overrides,
        recoveries=recoveries,
    )
    assert not isinstance(outcome2, USDryRunRefusal), outcome2
    materialized_2, rule_2, _ = outcome2
    assert rule_2 == ""
    # The bare-leaf patch composed onto the prior op's text — not the stale
    # pristine ``15-year`` text that is no longer in the running composition.
    assert "(1) The first paragraph mentions a 25-year window." in materialized_2
    assert "20-year" not in materialized_2
    assert "15-year" not in materialized_2
    # The §0 typed emission fired for the bare-leaf op (the witness is preserved).
    assert len(recoveries) == 1
    assert recoveries[0].op_id == "patch-2-bare"
    assert recoveries[0].target_segments == (("paragraph", "1"),)
    assert recoveries[0].resolved_node_segments == (
        ("subsection", "b"),
        ("paragraph", "1"),
    )


def test_subsection_replace_uses_next_typed_boundary_after_section_patch_growth() -> None:
    # A section-level patch may grow a child span before a later structural
    # replacement targets that child.  The stale override length must not become
    # the replacement boundary; the next typed subsection marker owns the seam.
    section = synthetic_usc_section(
        title=10,
        section="2168",
        text=(
            "(a) The Defense Language Institute has a long established statutory "
            "lead-in for this synthetic witness before Old wording. "
            "(b) Keep this sibling."
        ),
    )
    section_target = LegalAddress(path=(("title", "10"), ("section", "2168")))
    subsection_target = LegalAddress(
        path=(("title", "10"), ("section", "2168"), ("subsection", "a"))
    )
    grow = LegalOperation(
        op_id="section-grow",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=section_target,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Old wording"),
            replacement="Expanded old wording",
        ),
    )
    replace = LegalOperation(
        op_id="subsection-replace",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=subsection_target,
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="a",
            text=(
                "(a) The Defense Language Institute has a long established "
                "statutory lead-in for this synthetic witness before New wording."
            ),
        ),
    )
    nodes, _ = split_statutory_subsections(section)
    overrides = {_subsection_segments(node.address): node.text for node in nodes}
    first = _materialize_one(
        grow,
        section.statutory_text,
        before_section=section,
        node_overrides=overrides,
    )
    assert not isinstance(first, USDryRunRefusal), first
    running, rule_id, disposition = first
    assert rule_id == ""
    assert disposition == ""
    second = _materialize_one(
        replace,
        running,
        before_section=section,
        node_overrides=overrides,
    )
    assert not isinstance(second, USDryRunRefusal), second
    materialized, rule_id, disposition = second
    assert rule_id == ""
    assert disposition == ""
    assert materialized == (
        "(a) The Defense Language Institute has a long established statutory "
        "lead-in for this synthetic witness before New wording. (b) Keep this "
        "sibling."
    )


def test_build_us_dry_run_carries_target_recoveries_through_the_report() -> None:
    # The §0 ownership surface: when the suffix-match recovery fires inside
    # ``_materialize_one``, the typed ``USDryRunTargetRecovery`` observation MUST
    # reach the public ``USDryRunReport`` and serialize via ``to_jsonable``/``summary``
    # so the heuristic cannot go invisible (AGENTS.md §0 forbids invisible
    # heuristics). We exercise the wiring directly: build a USDryRunReport with a
    # pre-built recovery entry, then assert the serialization carries the witness.
    recovery = USDryRunTargetRecovery(
        op_id="test-op",
        target_address="title:10/section:2432/paragraph:1",
        target_segments=(("paragraph", "1"),),
        resolved_node_segments=(("subsection", "b"), ("paragraph", "1")),
    )
    # ``boundary_proof`` defaults to the empty-proof (no oracle/claimed sets); the
    # minimal report construction is sufficient to exercise serialization.
    boundary = _build().boundary_proof
    report = USDryRunReport(
        title=10,
        before_year="2023",
        after_year="2024",
        statute_ids=("PL 99-9",),
        rows=(),
        refusals=(),
        oracle_changed_sections=(),
        claimed_sections=(),
        boundary_proof=boundary,
        target_recoveries=(recovery,),
    )
    assert report.target_recoveries == (recovery,)
    payload = report.to_jsonable()
    assert payload["summary"]["target_recovery_count"] == 1
    assert len(payload["target_recoveries"]) == 1
    serialized = payload["target_recoveries"][0]
    assert serialized["rule_id"] == (
        US_DRY_RUN_RECOVERED_BARE_LEAF_TARGET_VIA_UNIQUE_SUFFIX_RULE_ID
    )
    assert serialized["family"] == "target_resolution_recovery"
    assert serialized["op_id"] == "test-op"
    assert serialized["target_address"] == "title:10/section:2432/paragraph:1"
    # The witness segments serialize as JSON arrays of ``[kind, label]`` pairs.
    assert serialized["target_segments"] == [["paragraph", "1"]]
    assert serialized["resolved_node_segments"] == [
        ["subsection", "b"],
        ["paragraph", "1"],
    ]
    # ``effect_execution_authorization`` stays False: the recovery cannot authorize replay.
    assert report.effect_execution_authorization is False
    assert payload["effect_execution_authorization"] is False


def test_build_us_dry_run_deduplicates_recovery_visits_with_count() -> None:
    recovery = USDryRunTargetRecovery(
        op_id="duplicate-op",
        target_address="title:10/section:2432/paragraph:1",
        target_segments=(("paragraph", "1"),),
        resolved_node_segments=(("subsection", "b"), ("paragraph", "1")),
    )
    report = USDryRunReport(
        title=10,
        before_year="2023",
        after_year="2024",
        statute_ids=("PL 99-9",),
        rows=(),
        refusals=(),
        oracle_changed_sections=(),
        claimed_sections=(),
        boundary_proof=_build().boundary_proof,
        target_recoveries=(recovery,),
        target_recovery_duplicate_count=1,
    )
    assert _deduplicate_target_recovery_observations((recovery, recovery)) == (
        recovery,
    )
    # The production builder performs the deduplication before constructing the
    # report; this carrier test pins that the resulting accounting remains
    # explicit when a duplicate visit was observed.
    payload = report.to_jsonable(summary_only=True)
    assert payload["summary"]["target_recovery_duplicate_count"] == 1
    assert payload["summary"]["target_recovery_duplicate_rule_id"] == (
        US_DRY_RUN_TARGET_RECOVERY_DUPLICATE_OBSERVATION_RULE_ID
    )


def test_build_us_dry_run_default_report_has_no_target_recoveries() -> None:
    # Regression guard: the existing synthetic Title 99 fixture lowers no bare-leaf
    # sub-section targets, so its report carries zero target_recoveries — the
    # shipping path must not silently emit observations no recovery fired.
    report = _build()
    assert report.target_recoveries == ()
    assert report.to_jsonable()["summary"]["target_recovery_count"] == 0
    assert report.to_jsonable()["target_recoveries"] == []
    assert report.text_anchor_recoveries == ()
    assert report.to_jsonable()["summary"]["text_anchor_recovery_count"] == 0
    assert report.to_jsonable()["text_anchor_recoveries"] == []
    assert report.idempotent_text_insertions == ()
    assert report.to_jsonable()["summary"]["idempotent_text_insert_count"] == 0
    assert report.to_jsonable()["idempotent_text_insertions"] == []


def test_idempotent_insert_after_already_present_is_typed_and_non_mutating() -> None:
    """A typed insert-after must not duplicate a phrase already in its node."""
    section = synthetic_usc_section(
        title=35,
        section="123",
        text="(a) For purposes of this title, the term means a micro entity.",
    )
    op = LegalOperation(
        op_id="synthetic-idempotent-insert",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("title", "35"),
                ("section", "123"),
                ("subsection", "a"),
            )
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="For purposes"),
            replacement="For purposes of this title",
        ),
        witness_rule_id=RULE_INSERT_AFTER,
    )
    observations: list[USDryRunIdempotentTextInsertObservation] = []

    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
        idempotent_text_insertions=observations,
    )

    assert not isinstance(outcome, USDryRunRefusal), outcome
    assert outcome == (section.statutory_text, "", "")
    assert len(observations) == 1
    observation = observations[0]
    assert observation.rule_id == (
        US_DRY_RUN_IDEMPOTENT_TEXT_INSERT_ALREADY_PRESENT_RULE_ID
    )
    assert observation.direction == "after"
    assert observation.anchor_text == "For purposes"
    assert observation.inserted_text == " of this title"
    assert "of this title of this title" not in outcome[0]


def test_idempotent_insert_observation_does_not_suppress_missing_insert() -> None:
    """The same typed insert still lands when its exact suffix is absent."""
    section = synthetic_usc_section(
        title=35,
        section="123",
        text="(a) For purposes, the term means a micro entity.",
    )
    op = LegalOperation(
        op_id="synthetic-ordinary-insert",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("title", "35"),
                ("section", "123"),
                ("subsection", "a"),
            )
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="For purposes"),
            replacement="For purposes of this title",
        ),
        witness_rule_id=RULE_INSERT_AFTER,
    )
    observations: list[USDryRunIdempotentTextInsertObservation] = []

    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
        idempotent_text_insertions=observations,
    )

    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == "(a) For purposes of this title, the term means a micro entity."
    assert observations == []


def test_build_us_dry_run_carries_same_moment_findings_through_the_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Guard-liveness: same-moment findings survive the full dry-run report path."""

    class _LoweredReport:
        def __init__(self, op: LegalOperation) -> None:
            self.enacted = op.source.enacted if op.source is not None else ""
            self.instructions = ()
            self._op = op

        def operations(self) -> tuple[LegalOperation, ...]:
            return (self._op,)

    def _replace_op(statute_id: str, text: str) -> LegalOperation:
        section = "10"
        return LegalOperation(
            op_id=f"{statute_id}#replace-10",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("title", "99"), ("section", section))),
            payload=IRNode(kind=IRNodeKind.SECTION, label=section, text=text),
            source=OperationSource(
                statute_id=statute_id,
                enacted="2024-01-01",
                effective="",
            ),
        )

    lowered = {
        "PL 99-100": _LoweredReport(_replace_op("PL 99-100", "Alpha body.")),
        "PL 99-101": _LoweredReport(_replace_op("PL 99-101", "Beta body.")),
    }

    def _fake_lower(
        _blob: bytes,
        *,
        statute_id: str,
        enacted: str = "",
        proof_title: str = "",
        classification_index: object = None,
    ) -> _LoweredReport:
        assert enacted == ""
        assert proof_title == "99"
        assert classification_index is None
        return lowered[statute_id]

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        _fake_lower,
    )

    report = build_us_dry_run(
        before_htm=BEFORE_HTM,
        after_htm=AFTER_HTM,
        plaw_blobs={"PL 99-100": b"<plaw/>", "PL 99-101": b"<plaw/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )

    assert report.summary()["same_moment_finding_count"] == 1
    finding = report.same_moment_findings[0]
    assert finding.kind == US_SAME_MOMENT_CONFLICT_KIND
    assert finding.blocking is True
    assert finding.op_id == ""
    assert set(finding.detail["conflicting_affecting_acts"]) == {
        "PL 99-100",
        "PL 99-101",
    }
    assert {
        refusal.op_id for refusal in report.refusals
        if refusal.rule_id.endswith("_withheld")
    } == {
        "PL 99-100#replace-10",
        "PL 99-101#replace-10",
    }
    assert not any(
        row.op_id in {"PL 99-100#replace-10", "PL 99-101#replace-10"}
        for row in report.rows
    )

    payload = report.to_jsonable()
    serialized = payload["same_moment_findings"][0]
    assert payload["summary"]["same_moment_finding_count"] == 1
    assert serialized["kind"] == finding.kind
    assert serialized["blocking"] is True
    assert serialized["detail"]["effective_date"] == "2024-01-01"
    assert {op["op_id"] for op in serialized["detail"]["conflicting_ops"]} == {
        "PL 99-100#replace-10",
        "PL 99-101#replace-10",
    }


def test_conflicting_whole_section_inserts_are_refused_before_synthetic_seed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Same-target section bodies stay an explicit ambiguity, never concatenation."""

    class _LoweredReport:
        enacted = "2024-01-01"
        instructions = ()

        def __init__(self, *ops: LegalOperation) -> None:
            self._ops = ops

        def operations(self) -> tuple[LegalOperation, ...]:
            return self._ops

    def _insert_op(statute_id: str, section: str, body: str, sequence: int) -> LegalOperation:
        return LegalOperation(
            op_id=f"{statute_id}#insert-{section}",
            sequence=sequence,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("title", "99"), ("section", section))),
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label=section,
                text=f"§ {section}. {body}",
            ),
            source=OperationSource(
                statute_id=statute_id,
                enacted="2024-01-01",
                effective="",
            ),
        )

    lowered = _LoweredReport(
        _insert_op("PL 99-200", "30", "Alpha body.", 1),
        _insert_op("PL 99-201", "30", "Beta body.", 1),
    )

    def _fake_lower(
        _blob: bytes,
        *,
        statute_id: str,
        enacted: str = "",
        proof_title: str = "",
        classification_index: object = None,
    ) -> _LoweredReport:
        assert enacted == ""
        assert proof_title == "99"
        assert classification_index is None
        return lowered

    monkeypatch.setattr("lawvm.us_federal.dry_run.lower_plaw_amendatory", _fake_lower)

    report = build_us_dry_run(
        before_htm=BEFORE_HTM,
        after_htm=AFTER_HTM,
        plaw_blobs={"PL 99-200": b"<plaw/>", "PL 99-201": b"<plaw/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert report.temporal_duplicate_operation_ids == (
        "PL 99-200#insert-30",
        "PL 99-201#insert-30",
    )
    assert report.temporal_account is not None
    assert report.temporal_account.operation_count == 2

    refusals = [
        refusal
        for refusal in report.refusals
        if refusal.rule_id == US_DRY_RUN_REFUSED_CONFLICTING_WHOLE_SECTION_INSERTS_RULE_ID
    ]
    assert {refusal.op_id for refusal in refusals} == {
        "PL 99-200#insert-30",
        "PL 99-201#insert-30",
    }
    assert all(refusal.target_address == "title:99/section:30" for refusal in refusals)
    assert all(
        set(refusal.detail["conflicting_op_ids"])
        == {"PL 99-200#insert-30", "PL 99-201#insert-30"}
        for refusal in refusals
    )
    # Section 30 exists only in the after fixture.  Refusing both candidates
    # leaves the oracle change as the ordinary missing-source boundary residual;
    # no concatenated synthetic section is claimed or materialized.
    assert "99:30" not in report.claimed_sections
    assert "99:30" not in {row.section_key for row in report.rows}
    residuals = report.agreement_surface()["residuals"]
    assert any(
        residual["detail"]["section_key"] == "99:30"
        and residual["detail"]["disposition"] == DISPOSITION_MISSING_SOURCE
        for residual in residuals
    )


def test_whole_section_insert_conflict_guard_does_not_group_distinct_targets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Different new-section targets remain independently seedable."""

    class _LoweredReport:
        enacted = "2024-01-01"
        instructions = ()

        def __init__(self, *ops: LegalOperation) -> None:
            self._ops = ops

        def operations(self) -> tuple[LegalOperation, ...]:
            return self._ops

    def _insert_op(section: str, body: str, sequence: int) -> LegalOperation:
        return LegalOperation(
            op_id=f"PL 99-202#insert-{section}",
            sequence=sequence,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("title", "99"), ("section", section))),
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label=section,
                text=f"§ {section}. {body}",
            ),
            source=OperationSource(
                statute_id="PL 99-202",
                enacted="2024-01-01",
                effective="",
            ),
        )

    lowered = _LoweredReport(
        _insert_op("30", "Alpha body.", 1),
        _insert_op("31", "Beta body.", 2),
    )

    def _fake_lower(
        _blob: bytes,
        *,
        statute_id: str,
        enacted: str = "",
        proof_title: str = "",
        classification_index: object = None,
    ) -> _LoweredReport:
        assert statute_id == "PL 99-202"
        assert enacted == ""
        assert proof_title == "99"
        assert classification_index is None
        return lowered

    monkeypatch.setattr("lawvm.us_federal.dry_run.lower_plaw_amendatory", _fake_lower)
    report = build_us_dry_run(
        before_htm=BEFORE_HTM,
        after_htm=AFTER_HTM,
        plaw_blobs={"PL 99-202": b"<plaw/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )

    assert not any(
        refusal.rule_id == US_DRY_RUN_REFUSED_CONFLICTING_WHOLE_SECTION_INSERTS_RULE_ID
        for refusal in report.refusals
    )
    assert {row.section_key for row in report.rows} >= {"99:30", "99:31"}


def test_sentence_surgery_finding_reclassifies_same_section_mismatch_as_missing_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Guard-liveness for the AIA §35:143 / §35:32 sentence-surgery family.

    The lowerer already recognizes "striking the third sentence" as a typed
    non-representable sentence-surgery finding, and "inserting between the third
    and fourth sentences" is the same positional-sentence capability gap. If
    another same-section op still claims the section and the composed text
    mismatches an oracle change, dry-run must preserve that gap as
    ``missing_source`` rather than billing the landed sibling op as
    ``lawvm_wrong``.
    """

    op = LegalOperation(
        op_id="PL 99-200#replace-10",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "10"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="15-year", occurrence=1),
            replacement="17-year",
        ),
        source=OperationSource(
            statute_id="PL 99-200",
            enacted="2024-01-01",
            effective="",
        ),
    )
    target = LegalAddress(path=(("title", "99"), ("section", "10")))

    class _Report:
        enacted = "2024-01-01"

        def __init__(self, *, finding_rule_id: str = "") -> None:
            finding = SimpleNamespace(rule_id=finding_rule_id) if finding_rule_id else None
            self.instructions = (
                SimpleNamespace(finding=finding, target_address=target),
            ) if finding_rule_id else ()

        def operations(self) -> tuple[LegalOperation, ...]:
            return (op,)

    reports = {
        "PL 99-200": _Report(finding_rule_id=SENTENCE_STRIKE_FINDING_RULE_ID),
        "PL 99-201": _Report(),
        "PL 99-202": _Report(finding_rule_id=SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID),
    }

    def _fake_lower(
        _blob: bytes,
        *,
        statute_id: str,
        enacted: str = "",
        proof_title: str = "",
        classification_index: object = None,
    ) -> _Report:
        assert enacted == ""
        assert proof_title == "99"
        assert classification_index is None
        return reports[statute_id]

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        _fake_lower,
    )
    with_finding = build_us_dry_run(
        before_htm=BEFORE_HTM,
        after_htm=AFTER_HTM,
        plaw_blobs={"PL 99-200": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    without_finding = build_us_dry_run(
        before_htm=BEFORE_HTM,
        after_htm=AFTER_HTM,
        plaw_blobs={"PL 99-201": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    with_sentence_insert = build_us_dry_run(
        before_htm=BEFORE_HTM,
        after_htm=AFTER_HTM,
        plaw_blobs={"PL 99-202": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )

    row = {r.section_key: r for r in with_finding.rows}["99:10"]
    assert row.row_status == "residual"
    assert row.rule_id == SENTENCE_STRIKE_FINDING_RULE_ID
    assert row.disposition == DISPOSITION_MISSING_SOURCE
    assert with_finding.summary()["lowering_sentence_strike_sections"] == ["99:10"]
    assert "99:10" in with_finding.north_star()["missing_source_sections"]

    insert_row = {r.section_key: r for r in with_sentence_insert.rows}["99:10"]
    assert insert_row.row_status == "residual"
    assert insert_row.rule_id == SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID
    assert insert_row.disposition == DISPOSITION_MISSING_SOURCE
    assert with_sentence_insert.summary()["lowering_sentence_strike_sections"] == ["99:10"]
    assert "99:10" in with_sentence_insert.north_star()["missing_source_sections"]

    negative = {r.section_key: r for r in without_finding.rows}["99:10"]
    assert negative.row_status == "residual"
    assert negative.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert negative.disposition == DISPOSITION_LAWVM_WRONG


def test_report_never_authorizes_replay() -> None:
    report = _build()
    assert report.effect_execution_authorization is False
    payload = report.to_jsonable()
    assert payload["effect_execution_authorization"] is False
    assert payload["replay_claims"] is False
    assert payload["dry_run_claims"] is True
    assert payload["actual_replay_blocking_rule_id"] == US_DRY_RUN_NOT_EFFECT_EXECUTION_AUTHORIZATION_RULE_ID


def test_to_jsonable_is_self_describing_and_complete() -> None:
    report = _build()
    payload = report.to_jsonable()
    assert payload["jurisdiction"] == "us_federal"
    assert payload["report_kind"] == "dry_run_section_replay"
    assert "summary" in payload
    assert "rows" in payload
    assert "refusals" in payload
    assert "mutation_boundary_proof" in payload
    assert "agreement_surface" in payload
    # Summary-only projection omits the heavy sections.
    summary_only = report.to_jsonable(summary_only=True)
    assert "rows" not in summary_only
    assert summary_only["summary"]["north_star"]["coverage_fraction"] == pytest.approx(0.5)


def test_production_dry_run_carries_clause_ast_shadow_without_replay_authority() -> None:
    report = _build()
    assert len(report.clause_ast_shadows) == 1
    shadow = report.clause_ast_shadows[0]
    assert shadow.replay_authorized is False
    assert shadow.ast.replay_authorized is False
    assert shadow.ast.source_tree is not None
    assert shadow.ast.source_tree.replay_authorized is False
    assert shadow.ast.source_tree.nodes
    summary = report.summary()
    assert summary["clause_ast_shadow_count"] == 1
    assert summary["clause_ast_shadow_census"]["shadows_total"] == 1
    assert summary["clause_ast_shadow_census"]["source_node_occurrences"] > 0
    assert summary["clause_ast_shadow_census"]["replay_authorized"] is False
    assert summary["clause_ast_shadow_gate"]["replay_authorized"] is False
    assert summary["clause_ast_shadow_gate"]["status"] == "insufficient_evidence"
    assert summary["clause_ast_shadow_replay_authorized"] is False
    payload = report.to_jsonable()
    assert payload["clause_ast_shadows"][0]["replay_authorized"] is False
    assert payload["clause_ast_shadow_census"]["truth_claim"] == "clause_ast_shadow_census_not_replay_authority"
    gate = report.clause_ast_shadow_gate(
        minimum_unique_occurrences=1,
        required_resolution_percent=0,
    )
    assert gate.status.value == "pass"
    assert gate.replay_authorized is False


def test_production_shadow_gate_blocks_duplicate_source_denominator() -> None:
    report = _build()
    census = ClauseASTShadowCensus.from_shadows(
        (*report.clause_ast_shadows, *report.clause_ast_shadows)
    )
    gate = evaluate_clause_ast_shadow_gate(
        census,
        minimum_unique_occurrences=1,
        required_resolution_percent=0,
    )
    assert gate.status is ClauseASTShadowGateStatus.BLOCKED
    assert gate.replay_authorized is False
    assert gate.to_jsonable()["truth_claim"] == "clause_ast_shadow_gate_not_replay_authority"


def test_window_error_is_raised_for_a_missing_archive_source() -> None:
    class _EmptyArchive:
        def get(self, locator: str) -> bytes | None:
            return None

        def locators(self, pattern: str = "%") -> list[str]:
            return []

    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive

    with pytest.raises(USDryRunWindowError):
        build_us_dry_run_from_archive(
            _EmptyArchive(),
            title=11,
            before_year=2023,
            after_year=2024,
            plaw_locators={"PL 118-42": "us://plaw/118/publ42.xml"},
        )


def _build_real_title23_2020_2022_report_or_skip() -> USDryRunReport:
    from lawvm.tools.us_anchor_manifest import _repo_root
    from lawvm.us_federal.bench import (
        DEFAULT_CORPUS_PATH,
        derive_window_law_locators,
        load_corpus,
    )
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        resolve_us_federal_farchive_path,
    )

    archive_path, _rule = resolve_us_federal_farchive_path()
    if not archive_path.exists():
        pytest.skip("us_federal.farchive absent; Title 23 dry-run witness unavailable")

    window = next(
        w
        for w in load_corpus(_repo_root() / DEFAULT_CORPUS_PATH)
        if w.key == "title23:2020->2022"
    )
    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive,
            title=window.title,
            before_year=window.before_year,
            after_year=window.after_year,
        )
        report = build_us_dry_run_from_archive(
            archive,
            title=window.title,
            before_year=window.before_year,
            after_year=window.after_year,
            plaw_locators=locators or {},
            prior_edition_years=window.prior_edition_years,
        )
    finally:
        archive.close()
    return report


def test_real_title23_210_structural_end_tail_replaces_parent_prefix_only() -> None:
    # Real-corpus witness: PL 116-92 §2808(1) strikes through the end of paragraph
    # (1) in subsection (a), while the typed payload carries the new subsection
    # heading and paragraph.  The operation must preserve paragraph (2) and the
    # later subsection operations; the remaining smart-quote transport markers in
    # §2808(3)(D)'s phrase payload are an oracle-suspect projection residual.
    if not _usc_editions_present((2018, 2020), 23):
        pytest.skip(
            "USC 2018/2020 Title 23 editions not present in the canonical archive"
        )
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        pl11692 = read_plaw_locator(archive, plaw_locator(116, 92))
        locators = derive_window_law_locators(
            archive, title=23, before_year=2018, after_year=2020
        )
        assert pl11692 is not None
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=23,
            before_year=2018,
            after_year=2020,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    lowered = lower_plaw_amendatory(
        pl11692,
        statute_id="PL 116-92",
        enacted="2020-01-01",
        proof_title="23",
    )
    replacement = next(
        instruction
        for instruction in lowered.instructions
        if instruction.instruction_id.endswith("/s2808/1")
    )
    assert replacement.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END
    assert replacement.operation is not None
    assert str(replacement.operation.target) == (
        "title:23/section:210/subsection:a"
    )
    assert replacement.operation.payload is not None
    assert replacement.operation.payload.kind is IRNodeKind.SUBSECTION
    assert replacement.operation.payload.text.startswith("(a) Authorization.—")

    row = {item.section_key: item for item in report.rows}["23:210"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert row.materialized_text.startswith("(a) Authorization.—")
    assert "(2) If it is determined that an action of the Department of Defense" in (
        row.materialized_text
    )
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)


def test_real_title18_2423_nested_end_punct_preserves_existing_definition() -> None:
    # Real-corpus witness: PL 114-22 §111(a)(3) replaces only the period at the
    # end of subsection (f), but its nested quotedContent payload begins with a
    # repeated smart-quote marker.  Before this fix the payload was misrouted as
    # a whole-subsection REPLACE, deleting the existing definition paragraphs.
    if not _usc_editions_present((2014, 2016), 18):
        pytest.skip(
            "USC 2014/2016 Title 18 editions not present in the canonical archive"
        )
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        pl11422 = read_plaw_locator(archive, plaw_locator(114, 22))
        locators = derive_window_law_locators(
            archive, title=18, before_year=2014, after_year=2016
        )
        assert pl11422 is not None
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=18,
            before_year=2014,
            after_year=2016,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    lowered = lower_plaw_amendatory(
        pl11422,
        statute_id="PL 114-22",
        enacted="2015-05-29",
        proof_title="18",
    )
    terminal = next(
        instruction
        for instruction in lowered.instructions
        if instruction.instruction_id.endswith("/s111/a/3")
    )
    assert terminal.witness_rule_id == RULE_STRIKE_INSERT_END_PUNCT
    assert terminal.operation is not None
    assert terminal.operation.action is StructuralAction.TEXT_PATCH
    patch = terminal.operation.text_patch
    assert patch is not None
    assert patch.selector.match_text == "."
    assert patch.replacement is not None
    assert patch.replacement.startswith("; or")

    row = {item.section_key: item for item in report.rows}["18:2423"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert "(f) Definition.—" in row.materialized_text
    assert "(3) production of child pornography" in row.materialized_text
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)


def test_real_title18_3014_add_at_end_stays_inside_patched_paragraph() -> None:
    """PL 114-22's new §3014 list keeps its later ``(D)`` in ``(e)(1)``.

    The source first inserts the whole section, then patches duplicate ``(B)``
    and ``(C)`` text before adding ``(D)`` at the end of paragraph (1).  The
    live typed child index must win over the stale before-section spans, whose
    identical text also appears under subsection (h).
    """
    if not _usc_editions_present((2014, 2016), 18):
        pytest.skip(
            "USC 2014/2016 Title 18 editions not present in the canonical archive"
        )
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_usc_annual,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=18,
            before_year=2014,
            after_year=2016,
            plaw_locators={"PL 114-22": plaw_locator(114, 22)},
        )
        after_blob = read_usc_annual(archive, 2016, 18)
    finally:
        archive.close()

    assert after_blob is not None
    after_doc = parse_usc_title_document(after_blob, title=18, year="2016")
    after_section = after_doc.section_by_number("3014")
    assert after_section is not None
    assert any(
        "Subsec. (e)(1)(D)" in note.text for note in after_section.notes
    )

    row = {item.section_key: item for item in report.rows}["18:3014"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    d_marker = "(D) section 106 of the PROTECT Our Children Act of 2008"
    assert row.materialized_text.count(d_marker) == 1
    assert row.materialized_text.index(d_marker) < row.materialized_text.index(
        "(2) Limitation."
    )
    assert row.materialized_text.index(d_marker) < row.materialized_text.index(
        "(h) Health or Medical Services."
    )


def test_real_title23_sentence_scoped_punct_insert_is_missing_source_when_archive_present() -> None:
    report = _build_real_title23_2020_2022_report_or_skip()

    rows = {r.section_key: r for r in report.rows}
    assert "23:140" not in rows
    assert "23:140" not in report.claimed_sections
    assert "23:140" in report.north_star()["missing_source_sections"]
    assert "23:140" in report.summary()["lowering_sentence_strike_sections"]


def test_real_title23_insert_after_subsection_tail_is_oracle_suspect_when_archive_present() -> None:
    report = _build_real_title23_2020_2022_report_or_skip()

    row = {r.section_key: r for r in report.rows}["23:313"]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert (
        "the provisions of subsection (b) shall not apply to products produced "
        "in that foreign country. (g) Waivers"
    ) in row.materialized_text
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)


def test_real_title18_2243_adding_after_subsection_replays_before_redesignated_siblings() -> None:
    # Real-corpus witness: PL 117-103 §1202(c)(1)(C) says ``adding after
    # subsection (b)``.  The source placement must survive the same-wave
    # redesignation of (c)/(d), leaving the new (c) before the migrated (d)/(e).
    if not _usc_editions_present((2020, 2022), 18):
        pytest.skip(
            "USC 2020/2022 Title 18 editions not present in the canonical archive"
        )
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        pl117103 = read_plaw_locator(archive, plaw_locator(117, 103))
        locators = derive_window_law_locators(
            archive, title=18, before_year=2020, after_year=2022
        )
        assert pl117103 is not None
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=18,
            before_year=2020,
            after_year=2022,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    lowered = lower_plaw_amendatory(
        pl117103,
        statute_id="PL 117-103",
        enacted="2022-03-15",
        proof_title="18",
    )
    added = next(
        instruction
        for instruction in lowered.instructions
        if instruction.instruction_id.endswith("/s1202/c/1/C")
    )
    assert added.action == "insert_after"
    assert added.witness_rule_id == RULE_INSERT_NODE_AFTER
    assert added.operation is not None
    assert str(added.operation.anchor) == "title:18/section:2243/subsection:b"
    assert str(added.operation.target) == "title:18/section:2243/subsection:c"

    row = {item.section_key: item for item in report.rows}["18:2243"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert row.disposition == ""
    inserted = row.materialized_text.index("(c) Of an Individual in Federal Custody")
    defenses = row.materialized_text.index("(d) Defenses")
    state_of_mind = row.materialized_text.index("(e) State of Mind Proof Requirement")
    assert inserted < defenses < state_of_mind
    assert row.materialized_text == row.oracle_text


def test_real_title23_608_redesignated_paragraph_replacement_preserves_siblings() -> None:
    # Real-corpus witness: PL 117-58 §12001(i)(1)(C) says ``striking paragraph
    # (6) (as so redesignated)``.  The qualifier must not widen a paragraph
    # replacement into a whole-subsection replacement; the surrounding funding
    # paragraphs and the newly inserted paragraph (4) must survive.
    if not _usc_editions_present((2020, 2022), 23):
        pytest.skip(
            "USC 2020/2022 Title 23 editions not present in the canonical archive"
        )
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        pl11758 = read_plaw_locator(archive, plaw_locator(117, 58))
        locators = derive_window_law_locators(
            archive, title=23, before_year=2020, after_year=2022
        )
        assert pl11758 is not None
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=23,
            before_year=2020,
            after_year=2022,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    lowered = lower_plaw_amendatory(
        pl11758,
        statute_id="PL 117-58",
        enacted="2021-11-15",
        proof_title="23",
    )
    replacement = next(
        instruction
        for instruction in lowered.instructions
        if instruction.instruction_id.endswith("/s12001/i/1/C")
    )
    assert replacement.action == "strike_insert"
    assert replacement.witness_rule_id == RULE_STRIKE_INSERT
    assert replacement.operation is not None
    assert str(replacement.operation.target) == (
        "title:23/section:608/subsection:a/paragraph:6"
    )

    row = {item.section_key: item for item in report.rows}["23:608"]
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "(1) Spending and borrowing authority" in row.materialized_text
    assert "(4) Limitation for certain projects" in row.materialized_text
    assert "(6) Administrative costs" in row.materialized_text


def test_real_title23_608_compound_strike_redesignate_replays_in_source_order() -> None:
    # Real-corpus witness: PL 114-94 §2001(g)(2)(C) strikes paragraphs (4) and
    # (6), then redesignates paragraph (5) as paragraph (4).  The typed compound
    # lowerer must free the destination before the renumber and let the following
    # add-at-end paragraph (5) land after the renamed paragraph (4).
    if not _usc_editions_present((2014, 2016), 23):
        pytest.skip(
            "USC 2014/2016 Title 23 editions not present in the canonical archive"
        )
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        pl11494 = read_plaw_locator(archive, plaw_locator(114, 94))
        locators = derive_window_law_locators(
            archive, title=23, before_year=2014, after_year=2016
        )
        assert pl11494 is not None
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=23,
            before_year=2014,
            after_year=2016,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    lowered = lower_plaw_amendatory(
        pl11494,
        statute_id="PL 114-94",
        enacted="2015-12-04",
        proof_title="23",
    )
    compound = next(
        instruction
        for instruction in lowered.instructions
        if instruction.instruction_id.endswith("/s2001/g/2/C")
    )
    members = tuple(
        operation
        for operation in (compound.operation, *compound.extra_operations)
        if operation is not None
    )
    assert compound.witness_rule_id == RULE_STRIKE_UNIT_LIST
    assert [operation.action for operation in members] == [
        StructuralAction.REPEAL,
        StructuralAction.REPEAL,
        StructuralAction.RENUMBER,
    ]
    assert str(members[0].target) == "title:23/section:608/subsection:a/paragraph:4"
    assert str(members[1].target) == "title:23/section:608/subsection:a/paragraph:6"
    assert str(members[2].target) == "title:23/section:608/subsection:a/paragraph:5"
    assert (
        str(members[2].destination)
        == "title:23/section:608/subsection:a/paragraph:4"
    )
    assert all(
        RULE_STRIKE_REDESIGNATE_COMPOUND in operation.provenance_tags
        for operation in members
    )
    assert compound.finding is None

    row = {item.section_key: item for item in report.rows}["23:608"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert row.disposition == ""
    assert row.materialized_text == row.oracle_text
    assert "(4) Availability" in row.materialized_text
    assert "(5) Administrative costs" in row.materialized_text
    assert "0.50 percent for each fiscal year" not in row.materialized_text

    # The same PL's title-only §1105(a) insertion and payload-bearing §1116(a)
    # amend-to-read must claim their newly changed sections.  Before the paired
    # lowering fixes, the window's honest changed-but-unclaimed boundary exposed
    # both as ``missing_source`` rows (23:117 and 23:167).
    missing_source = set(report.north_star()["missing_source_sections"])
    assert {"23:117", "23:167"}.isdisjoint(missing_source)
    assert {"23:117", "23:167"}.issubset(set(report.claimed_sections))


def test_real_title23_147_subsection_range_insert_preserves_prior_siblings() -> None:
    # Real-corpus witness: PL 114-94 §1112(a)(2) replaces subsections (d)–(g)
    # and appends (h)–(j) with ``inserting the following:`` (no ``new
    # subsections`` noun).  A whole-section REPLACE used to erase (a)–(c);
    # the typed range family now emits child replacements plus anchored inserts.
    if not _usc_editions_present((2014, 2016), 23):
        pytest.skip(
            "USC 2014/2016 Title 23 editions not present in the canonical archive"
        )
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        pl11494 = read_plaw_locator(archive, plaw_locator(114, 94))
        locators = derive_window_law_locators(
            archive, title=23, before_year=2014, after_year=2016
        )
        assert pl11494 is not None
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=23,
            before_year=2014,
            after_year=2016,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    lowered = lower_plaw_amendatory(
        pl11494,
        statute_id="PL 114-94",
        enacted="2015-12-04",
        proof_title="23",
    )
    replacement = next(
        instruction
        for instruction in lowered.instructions
        if instruction.instruction_id.endswith("/s1112/a/2")
    )
    assert replacement.action == "strike_insert"
    assert replacement.witness_rule_id == RULE_STRIKE_INSERT_UNIT_RANGE
    assert replacement.operation is not None
    assert str(replacement.operation.target) == (
        "title:23/section:147/subsection:d"
    )
    assert len(replacement.extra_operations) == 6
    assert [
        op.action for op in (replacement.operation, *replacement.extra_operations)
        if op is not None
    ] == [
        StructuralAction.REPLACE,
        StructuralAction.REPLACE,
        StructuralAction.REPLACE,
        StructuralAction.REPLACE,
        StructuralAction.INSERT,
        StructuralAction.INSERT,
        StructuralAction.INSERT,
    ]

    row = {item.section_key: item for item in report.rows}["23:147"]
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "(a) Program.—" in row.materialized_text
    assert "(b) Federal Share.—" in row.materialized_text
    assert "(c) Distribution of Funds.—" in row.materialized_text
    assert "(d) Formula.—" in row.materialized_text
    assert "(j) Applicability.—" in row.materialized_text
    assert "$67,000,000 for each of fiscal years 2013 and 2014" not in row.materialized_text


def test_real_title23_133_subsection_list_insert_preserves_prior_siblings() -> None:
    # Real-corpus witness: PL 114-94 §1109(b)(1) replaces subsections (a)–(d)
    # with ``inserting the following`` (no ``new subsections`` noun).  A
    # whole-section REPLACE used to erase the untouched later siblings; the
    # typed list family now emits four child replacements and leaves the
    # later repeal/renumber/add-at-end sequence visible to replay.
    if not _usc_editions_present((2014, 2016), 23):
        pytest.skip(
            "USC 2014/2016 Title 23 editions not present in the canonical archive"
        )
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        pl11494 = read_plaw_locator(archive, plaw_locator(114, 94))
        locators = derive_window_law_locators(
            archive, title=23, before_year=2014, after_year=2016
        )
        assert pl11494 is not None
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=23,
            before_year=2014,
            after_year=2016,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    lowered = lower_plaw_amendatory(
        pl11494,
        statute_id="PL 114-94",
        enacted="2015-12-04",
        proof_title="23",
    )
    replacement = next(
        instruction
        for instruction in lowered.instructions
        if instruction.instruction_id.endswith("/s1109/b/1")
    )
    assert replacement.action == "strike_insert"
    assert replacement.witness_rule_id == RULE_STRIKE_INSERT_UNIT_LIST
    assert replacement.operation is not None
    assert str(replacement.operation.target) == (
        "title:23/section:133/subsection:a"
    )
    assert len(replacement.extra_operations) == 3
    assert [
        op.action for op in (replacement.operation, *replacement.extra_operations)
        if op is not None
    ] == [StructuralAction.REPLACE] * 4

    row = {item.section_key: item for item in report.rows}["23:133"]
    # The archive's enacted payload is intentionally truncated in one source
    # lane; preserve that residual while proving the sibling-safe replay did
    # not remain a LawVM structural mismatch.
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_SOURCE_TRUNCATED_PAYLOAD_RULE_ID
    assert "(a) Establishment" in row.materialized_text
    assert "(b) Eligible Projects" in row.materialized_text
    assert "(c) Location of Projects" in row.materialized_text
    assert "(d) Allocations of Apportioned Funds to Areas Based on Population" in row.materialized_text
    assert "(i) Treatment of Projects" in row.materialized_text


def test_real_title23_143_nested_targets_preserve_paragraph_siblings() -> None:
    # Real-corpus witness: PL 114-94 §1110 targets paragraph (2)(A), the
    # heading for paragraph (8), and paragraph (9) inside §143(b).  Flattening
    # any of those operands to subsection (b) either erased paragraph (2)(B) or
    # applied a text patch to the first matching phrase.  The typed nested
    # target/scope chain keeps all three edits at their named nodes.
    if not _usc_editions_present((2014, 2016), 23):
        pytest.skip(
            "USC 2014/2016 Title 23 editions not present in the canonical archive"
        )
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        pl11494 = read_plaw_locator(archive, plaw_locator(114, 94))
        locators = derive_window_law_locators(
            archive, title=23, before_year=2014, after_year=2016
        )
        assert pl11494 is not None
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=23,
            before_year=2014,
            after_year=2016,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    lowered = lower_plaw_amendatory(
        pl11494,
        statute_id="PL 114-94",
        enacted="2015-12-04",
        proof_title="23",
    )
    nested = next(
        instruction
        for instruction in lowered.instructions
        if instruction.instruction_id.endswith("/s1110/1")
    )
    heading = next(
        instruction
        for instruction in lowered.instructions
        if instruction.instruction_id.endswith("/s1110/2")
    )
    paragraph = next(
        instruction
        for instruction in lowered.instructions
        if instruction.instruction_id.endswith("/s1110/3")
    )
    assert nested.operation is not None
    assert str(nested.operation.target) == (
        "title:23/section:143/subsection:b/paragraph:2/subparagraph:A"
    )
    assert heading.operation is not None
    assert str(heading.operation.target) == (
        "title:23/section:143/subsection:b/paragraph:8"
    )
    assert paragraph.operation is not None
    assert str(paragraph.operation.target) == (
        "title:23/section:143/subsection:b/paragraph:9"
    )

    row = {item.section_key: item for item in report.rows}["23:143"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert row.disposition == ""
    assert row.materialized_text == row.oracle_text
    assert "(2) Funding" in row.materialized_text
    assert "(B) Allocation of funds" in row.materialized_text

    # The same scope grammar is exercised by §610's nested paragraph chain and
    # its ``(as so redesignated)`` paragraph-6 patch.  The body is source-faithful
    # after the typed targets land; the remaining presentation residual is
    # oracle-suspect, not a replay mismatch.
    nested_d = next(
        instruction
        for instruction in lowered.instructions
        if instruction.instruction_id.endswith("/s2001/i/2/A")
    )
    redesignated_f = next(
        instruction
        for instruction in lowered.instructions
        if instruction.instruction_id.endswith("/s2001/i/2/F")
    )
    assert nested_d.operation is not None
    assert str(nested_d.operation.target) == (
        "title:23/section:610/subsection:d/paragraph:1/subparagraph:A"
    )
    assert redesignated_f.operation is not None
    assert str(redesignated_f.operation.target) == (
        "title:23/section:610/subsection:d/paragraph:6"
    )
    row610 = {item.section_key: item for item in report.rows}["23:610"]
    assert row610.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row610.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert _norm_editorial(row610.materialized_text) == _norm_editorial(row610.oracle_text)


def test_real_title23_130_bounded_tail_insert_replays_body_without_lawvm_wrong() -> None:
    # Real-corpus witness: PL 117-58 §11108(a)(2)(A) inserts a replacement after
    # a bounded tail whose first anchor is qualified by ``in the matter preceding
    # clause (i)``.  The typed through-tail operands must replace all five old
    # clauses while preserving paragraph (1)'s surrounding siblings.  The
    # section heading is a separate, explicitly held-out projection, so this
    # regression asserts the honest ``missing_source`` residual rather than
    # laundering it into a replay mismatch.
    if not _usc_editions_present((2020, 2022), 23):
        pytest.skip(
            "USC 2020/2022 Title 23 editions not present in the canonical archive"
        )
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        pl11758 = read_plaw_locator(archive, plaw_locator(117, 58))
        locators = derive_window_law_locators(
            archive, title=23, before_year=2020, after_year=2022
        )
        assert pl11758 is not None
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=23,
            before_year=2020,
            after_year=2022,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    lowered = lower_plaw_amendatory(
        pl11758,
        statute_id="PL 117-58",
        enacted="2021-11-15",
        proof_title="23",
    )
    replacement = next(
        instruction
        for instruction in lowered.instructions
        if instruction.instruction_id.endswith("/s11108/a/2/A")
    )
    assert replacement.action == "strike_insert"
    assert replacement.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_TAIL
    assert replacement.operation is not None
    assert str(replacement.operation.target) == (
        "title:23/section:130/subsection:e/paragraph:1/subparagraph:A"
    )
    assert replacement.operation.text_patch is not None
    patch = replacement.operation.text_patch
    assert patch.replacement is not None
    assert patch.selector.match_text == (
        "and the installation of protective devices at railway-highway crossings"
    )
    assert patch.selector.end_match_text == "2020."
    assert patch.replacement.startswith(
        ", the installation of protective devices at railway-highway crossings"
    )

    row = {item.section_key: item for item in report.rows}["23:130"]
    assert row.disposition == DISPOSITION_MISSING_SOURCE
    assert row.rule_id == US_DRY_RUN_RESIDUAL_HEADING_NOT_SECTION_REPRESENTABLE_RULE_ID
    assert "(e) Funds for Protective Devices" in row.materialized_text
    assert "(A) Set aside" in row.materialized_text
    assert "not less than $245,000,000 for each of fiscal years 2022 through 2026" in row.materialized_text
    assert "$225,000,000 for fiscal year 2016" not in row.materialized_text
    assert "(B) Reducing trespassing fatalities and injuries" in row.materialized_text


def test_real_title23_section102_structural_payload_phrase_swap_agrees_when_archive_present() -> None:
    report = _build_real_title23_2020_2022_report_or_skip()

    row = {r.section_key: r for r in report.rows}["23:102"]
    assert row.row_status == "agree"
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert row.disposition == ""
    assert "(a) (b) Savings Provision" not in row.materialized_text
    assert "(a) Access of Motorcycles" in row.materialized_text
    assert "(b) Savings Provision" in row.materialized_text


def test_real_title23_section109_heading_body_duplicate_anchor_is_oracle_suspect_when_archive_present() -> None:
    report = _build_real_title23_2020_2022_report_or_skip()

    row = {r.section_key: r for r in report.rows}["23:109"]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "Non-NHS Projects.—(A) In general.—Projects" in row.materialized_text
    assert "Non-NHS (A) In general.—Projects.—Projects" not in row.materialized_text
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)


def test_real_title23_section126_article_variant_anchor_is_oracle_suspect_when_archive_present() -> None:
    report = _build_real_title23_2020_2022_report_or_skip()

    recoveries = [
        r
        for r in report.text_anchor_recoveries
        if r.op_id == "/us/pl/117/58/dA/tI/stA/s11109/b/2/B"
    ]
    assert len(recoveries) == 1
    recovery = recoveries[0]
    assert recovery.to_jsonable()["rule_id"] == (
        US_DRY_RUN_RECOVERED_TEXT_ANCHOR_ARTICLE_VARIANT_RULE_ID
    )
    assert recovery.original_match_text == (
        "reserved for a State under section 133(h) for a fiscal year may"
    )
    assert recovery.recovered_match_text == (
        "reserved for the State under section 133(h) for a fiscal year may"
    )

    row = {r.section_key: r for r in report.rows}["23:126"]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert (
        "funding set aside for a State under section 133(h) for a fiscal year"
        in row.materialized_text
    )
    assert (
        "funding reserved for the State under section 133(h) for a fiscal year"
        not in row.materialized_text
    )
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)


# ---------------------------------------------------------------------------
# Real Title 11 / PL 118-42 / 2023->2024 window (archive-gated, no network)
# ---------------------------------------------------------------------------


def _canonical_archive_available() -> bool:
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if not root:
        return False
    return (Path(root) / "data" / "us_federal.farchive").exists()


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_title11_pl118_42_window_507d_insert_after_anchor_materializes_in_agreement() -> None:
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
    )
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=11,
            before_year=2023,
            after_year=2024,
            plaw_locators={"PL 118-42": plaw_locator(118, 42)},
            enacted="2024-03-09",
        )
    finally:
        archive.close()

    # The 2023->2024 Title 11 oracle changed exactly three sections.
    assert report.oracle_changed_sections == ("11:109", "11:507", "11:1182")
    # We lower exactly one in-Title-11 op: the 507(d) insert-after-anchor.
    assert report.claimed_sections == ("11:507",)
    # RESOLVED DIVERGENCE (formerly test_..._stays_oracle_suspect_courtesy_space):
    # the enacted instruction inserts "excluding subparagraph (F)" after the anchor
    # "(a)(8)" in the running body "...(a)(7), (a)(8), or (a)(9)...". Earlier lowering
    # spliced the phrase directly onto the ")" with NO separator ("(a)(8)excluding"),
    # so the section could only reach the published Code's "(a)(8) excluding" through
    # the editorial insert-after-anchor space projection (an oracle_suspect residual).
    # The amendatory boundary rule was subsequently corrected (`_join_insert_after`:
    # a ")"/"," that ENDS the anchor token followed by a fresh word IS a genuine
    # word-junction taking one separating space — data-backed by 38:4303's
    # "Public Health Service," + "System members" -> "Public Health Service, System
    # members"). The separating space is now recognized as the ENACTED result, not an
    # invented OLRC courtesy space, so §507(d) materializes byte-equal to the oracle
    # with no comparison projection. The whole 9,779-byte section agrees; this is a
    # genuine (not forced) full-section match, and the "stays oracle_suspect" framing
    # is retired. No repair-to-oracle: the space is produced by faithful lowering.
    rows = {row.section_key: row for row in report.rows}
    row = rows["11:507"]
    assert row.row_status == "agree"
    assert row.disposition == ""
    assert "(a)(8) excluding subparagraph (F)" in row.materialized_text
    assert "(a)(8) excluding subparagraph (F)" in row.oracle_text
    # Byte-identical materialization, not merely a projected agreement.
    assert row.materialized_text == row.oracle_text
    # Sections 109 and 1182 are NOT missing-source gaps: the F2 temporal layer
    # reclassifies them as sunset reversions (the SBRA debt-limit increase
    # sunset on June 21, 2024). The note-based channel (b) fires here even without
    # prior editions being loaded, so missing_source is empty.
    ns = report.north_star()
    assert ns["oracle_changed_section_count"] == 3
    assert ns["sections_materialized_in_agreement"] == 1
    assert set(ns["missing_source_sections"]) == set()
    assert set(ns["sunset_reversion_sections"]) == {"11:109", "11:1182"}
    rev_by_section = {c.section: c for c in report.sunset_reversions}
    assert set(rev_by_section) == {"109", "1182"}
    assert rev_by_section["109"].witness.sunset_date == "2024-06-21"
    assert rev_by_section["1182"].witness.sunset_date == "2024-06-21"
    # These are note/quote-backed sunsets without a source-proven permanent
    # edition in this window.  The overlay fold accounts for both claims but
    # withholds state rather than treating the after edition as an inferred
    # permanent background.
    overlay_by_address = {
        str(materialization.address): materialization
        for materialization in report.sunset_overlay_materializations
    }
    assert set(overlay_by_address) == {
        "title:11/section:109",
        "title:11/section:1182",
    }
    assert all(
        materialization.selection is USOverlaySelection.WITHHELD
        and materialization.rule_id == US_TEMPORAL_OVERLAY_UNRESOLVED_RULE_ID
        and not materialization.replay_authorized
        for materialization in overlay_by_address.values()
    )
    # The gate stays closed.
    assert report.effect_execution_authorization is False


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_title18_pl116_31_multi_child_structural_end_materializes_in_agreement() -> None:
    """PL 116-31 §2(1)(A) composes with §2(1)(B)'s following renumber.

    The replacement payload carries new paragraphs (1) and (2), while the
    preserved old paragraph (2) is changed to paragraph (3) by the next typed
    operation.  The section-level dry-run must retain both transient spans and
    reach the 2020 USC text exactly.
    """
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=18, before_year=2018, after_year=2020
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=18,
            before_year=2018,
            after_year=2020,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["18:175b"]
    assert row.row_status == "agree"
    assert row.disposition == ""
    assert row.materialized_text == row.oracle_text
    assert "(2) Agents and toxins covered." in row.materialized_text
    assert "(3) Penalty.—Whoever" in row.materialized_text
    assert "/us/pl/116/31/s2/1/A" in row.op_id
    assert "/us/pl/116/31/s2/1/B" in row.op_id


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_title18_pl118_78_sidenote_container_is_pruned_and_classified() -> None:
    """PL 118-78 §2(b)(1)'s unclassified sidenote is not statutory text."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=18,
            before_year=2023,
            after_year=2024,
            plaw_locators={"PL 118-78": plaw_locator(118, 78)},
            enacted="2024-03-23",
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["18:1352"]
    assert row.row_status == USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "Evaluation." not in row.materialized_text
    # The remaining difference is only the already-owned OLRC quote/spacing
    # projection; no source text is rewritten to manufacture agreement.
    from lawvm.us_federal.dry_run import _norm_editorial

    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_shared_mid_chain_resolver_does_not_tank_compound_chain_sections() -> None:
    """F2 shared mid-chain resolver (DEFERRED_ROADMAP §F, title23:2020->2022, IIJA).

    A compound amendment chain (insert+replace+renumber+repeal in source order) can
    carry ONE mid-chain op whose sub-section target cannot be located against the
    running composition — its foundation RENUMBER/strike was refused as absent from
    this window's before edition (an un-lowered foundation op). Historically that op's
    empty ("") return BROKE the per-section loop, DISCARDING every correctly-composed
    sibling op and tanking the whole section to an empty ``lawvm_wrong`` residual.

    The shared resolver instead SKIPS the single unresolvable op and CONTINUES composing
    the rest of the chain. This regression pins that §133/§148/§515 (title23) and §41
    (title35) no longer materialize an EMPTY, section-tanking ``lawvm_wrong``: the
    surviving composition is preserved and the section is a typed non-billable residual
    (a partial-composition capability gap ``missing_source``, or the source-truncated /
    deferred_op class the composed text legitimately falls into), never a wrong empty.
    """
    from lawvm.us_federal.bench import (
        DEFAULT_CORPUS_PATH,
        evaluate_window,
        load_corpus,
        open_us_federal_farchive,
    )
    from lawvm.tools.us_anchor_manifest import _repo_root

    corpus = {w.key: w for w in load_corpus(_repo_root() / DEFAULT_CORPUS_PATH)}
    archive = open_us_federal_farchive(readonly=True)
    try:
        checks = {
            "title23:2020->2022": ("23:133", "23:148", "23:515"),
            "title35:2010->2012": ("35:41",),
        }
        for window_key, sections in checks.items():
            report = evaluate_window(archive, corpus[window_key]).report
            assert report is not None, f"{window_key} did not evaluate to a report"
            rows = {r.section_key: r for r in report.rows}
            for sec in sections:
                assert sec in rows, f"{window_key} {sec} not composed at all"
                row = rows[sec]
                # NEVER an empty section-tanking lawvm_wrong: the composed text is
                # preserved and the disposition is non-billable.
                assert not (
                    row.materialized_text == ""
                    and row.disposition == DISPOSITION_LAWVM_WRONG
                ), f"{window_key} {sec} still tanks to an empty lawvm_wrong"
                assert row.disposition != DISPOSITION_LAWVM_WRONG, (
                    f"{window_key} {sec} is billable lawvm_wrong; the shared mid-chain "
                    f"resolver should have diverted it to a non-billable typed residual"
                )
    finally:
        archive.close()


def test_partial_composition_mid_chain_gap_rule_id_is_cataloged() -> None:
    """The shared-resolver capability-gap rule id is registered in the US spec ledger
    (its emit site is convicted by the AST catalog-completeness test; this pins the
    description entry exists so the producer/consumer sets stay reconciled)."""
    from lawvm.tools.spec_ledger_us_catalog import _US_RULE_SPECS

    assert (
        US_DRY_RUN_RESIDUAL_PARTIAL_COMPOSITION_MID_CHAIN_GAP_RULE_ID in _US_RULE_SPECS
    )
    assert _US_RULE_SPECS[
        US_DRY_RUN_RESIDUAL_PARTIAL_COMPOSITION_MID_CHAIN_GAP_RULE_ID
    ].strip()


_WINDOW_2018_2020_LAWS = (51, 52, 54, 92, 136, 189, 260, 325)


def _usc_editions_present(years: tuple[int, ...], title: int) -> bool:
    if not _canonical_archive_available():
        return False
    from lawvm.us_federal.sources import open_us_federal_farchive, read_usc_annual

    archive = open_us_federal_farchive(readonly=True)
    try:
        return all(read_usc_annual(archive, year, title) is not None for year in years)
    finally:
        archive.close()


def test_absent_text_anchor_accounting_stays_with_typed_source_scope() -> None:
    """A sibling's matching phrase must not make a target anchor look present."""
    section = synthetic_usc_section(
        title=38,
        section="1965",
        text="(2) (A) performed by Reserves. (3) for Reserves.",
    )
    target = LegalAddress(
        path=(
            ("title", "38"),
            ("section", "1965"),
            ("paragraph", "2"),
            ("subparagraph", "A"),
        )
    )

    assert not _source_target_contains_text_anchor(
        section, target, section.statutory_text, "for Reserves"
    )
    assert _source_target_contains_text_anchor(
        section, target, section.statutory_text, "by Reserves"
    )


def test_real_title38_320_parent_patch_keeps_typed_paragraph_and_editorial_residual() -> None:
    """PL 118-31 §1805(4) must compose both §320(e) paragraph patches.

    The parent patch cites ``(b)(2)`` and ``(d)(6)`` in prose.  Re-indexing that
    surface used to overwrite the typed paragraph-(2) span, so the later source
    patch was refused and §320 became ``lawvm_wrong``.  The remaining difference
    is the source-faithful curly-vs-straight apostrophe projection in the OLRC
    edition, not a replay failure.
    """
    from lawvm.tools.us_anchor_manifest import _repo_root
    from lawvm.us_federal.bench import (
        DEFAULT_CORPUS_PATH,
        derive_window_law_locators,
        load_corpus,
    )
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        resolve_us_federal_farchive_path,
    )

    archive_path, _rule = resolve_us_federal_farchive_path()
    if not archive_path.exists():
        pytest.skip("canonical USC archive unavailable")

    window = next(
        item
        for item in load_corpus(_repo_root() / DEFAULT_CORPUS_PATH)
        if item.title == 38 and item.before_year == 2022 and item.after_year == 2023
    )
    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive,
            title=38,
            before_year=2022,
            after_year=2023,
        )
        report = build_us_dry_run_from_archive(
            archive,
            title=38,
            before_year=2022,
            after_year=2023,
            plaw_locators=locators or {},
            prior_edition_years=window.prior_edition_years,
        )
    finally:
        archive.close()

    row = next(item for item in report.rows if item.section_key == "38:320")
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.disposition != DISPOSITION_LAWVM_WRONG
    assert len(row.materialized_text) == len(row.oracle_text)
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "transition from life in the Armed Forces to civilian life" in row.materialized_text
    assert not any(
        refusal.target_address == "title:38/section:320/paragraph:2"
        for refusal in report.refusals
    )

    row_5702 = next(item for item in report.rows if item.section_key == "38:5702")
    assert row_5702.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row_5702.disposition != DISPOSITION_LAWVM_WRONG
    assert row_5702.materialized_text.index("(3) the format") < row_5702.materialized_text.index(
        "(b)(1)"
    )
    assert _norm_editorial(row_5702.materialized_text) == _norm_editorial(
        row_5702.oracle_text
    )
    assert not any("title:38/section:5702" in refusal.target_address for refusal in report.refusals)

    row_1965 = next(item for item in report.rows if item.section_key == "38:1965")
    assert row_1965.disposition == DISPOSITION_MISSING_SOURCE
    assert row_1965.disposition != DISPOSITION_LAWVM_WRONG
    assert row_1965.rule_id == US_DRY_RUN_RESIDUAL_TEXT_TARGET_NODE_ABSENT_RULE_ID
    assert any(
        "for Reserves" in refusal.message
        for refusal in report.refusals
        if "title:38/section:1965" in refusal.target_address
    )


@pytest.mark.skipif(
    not _usc_editions_present((2010, 2012), 42),
    reason="canonical USC 2010/2012 Title 42 editions not present in the archive",
)
def test_real_title42_11319_inverted_tail_strike_insert_replays() -> None:
    """PL 112-10 §2255 must cut the stale tail after ``on``.

    The instruction's inverted order (``striking all that follows "on" and
    inserting ...``) previously fell through to an ordinary phrase swap,
    leaving the old date in the materialized section.  This archive-backed
    production-path assertion pins the source instruction and the final
    section row, not just the synthetic parser witness.
    """
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        read_plaw,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=42, before_year=2010, after_year=2012
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=42,
            before_year=2010,
            after_year=2012,
            plaw_locators=locators,
        )
        pl11210 = read_plaw(archive, 112, 10)
    finally:
        archive.close()

    assert pl11210 is not None
    lowered = lower_plaw_amendatory(
        pl11210,
        statute_id="PL 112-10",
        enacted="2011-03-02",
        proof_title="42",
    )
    instruction = next(
        item
        for item in lowered.instructions
        if item.instruction_id == "PL 112-10#instr69"
    )
    assert instruction.operation is not None
    assert instruction.witness_rule_id == RULE_STRIKE_INSERT_TAIL
    assert instruction.operation.text_patch is not None
    assert instruction.operation.text_patch.selector.match_text == "on"
    assert instruction.operation.text_patch.replacement == "on October 1, 2013."

    row = next(item for item in report.rows if item.section_key == "42:11319")
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_LAWVM_WRONG
    assert row.materialized_text == (
        "The Council shall cease to exist, and the requirements of this subchapter "
        "shall terminate, on October 1, 2013."
    )
    assert "October 1, 2010" not in row.materialized_text
    assert "October 1, 2015" in row.oracle_text


@pytest.mark.skipif(
    not _usc_editions_present((2020, 2022), 42),
    reason="canonical USC 2020/2022 Title 42 editions not present in the archive",
)
def test_real_title42_11302_subsection_replacement_keeps_section_siblings() -> None:
    # Full production-path witness: PL 117-103 §605(a)(1) replaces only
    # subsection (b) of 42 U.S.C. §11302.  Before the non-positive resolver
    # carried the direct ``amending subsection (b)`` anchor through, replay
    # replaced the entire section and was billed as lawvm_wrong.  The corrected
    # row retains the pre-existing section text and is no longer a granularity
    # failure, while the source-truncated residual remains visible for separate
    # payload-accounting work.
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=42,
            before_year=2020,
            after_year=2022,
            plaw_locators={"PL 117-103": plaw_locator(117, 103)},
            enacted="2022-03-15",
        )
    finally:
        archive.close()

    row = next(item for item in report.rows if item.section_key == "42:11302")
    assert row.target_address == "title:42/section:11302/subsection:b"
    assert row.disposition != DISPOSITION_LAWVM_WRONG
    assert "For purposes of this chapter" in row.materialized_text
    assert "Domestic Violence, Dating Violence" in row.materialized_text


@pytest.mark.skipif(
    not _usc_editions_present((2020, 2022), 42),
    reason="canonical USC 2020/2022 Title 42 editions not present in the archive",
)
def test_real_title42_2992d_act_reference_typo_is_oracle_projection() -> None:
    """PL 117-2 §11004(a) exposes OLRC's 803C/2291b–3 label defect."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=42,
            before_year=2020,
            after_year=2022,
            plaw_locators={"PL 117-2": plaw_locator(117, 2)},
            enacted="2021-03-11",
        )
    finally:
        archive.close()

    row = next(item for item in report.rows if item.section_key == "42:2992d")
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_ACT_SECTION_REFERENCE_TYPO_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "section 803C(g) of this Act" in row.materialized_text
    assert "section 2291b–3(g) of this title" in row.oracle_text
    assert report.effect_execution_authorization is False
    assert report.summary()["replay_claims"] is False


@pytest.mark.skipif(
    not _usc_editions_present((2020, 2022), 42),
    reason="canonical USC 2020/2022 Title 42 editions not present in the archive",
)
def test_real_title42_15908_typed_insert_usc_reference_is_oracle_projection() -> None:
    """PL 117-58 §40203 projects the enacted Energy Act citation in OLRC."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=42,
            before_year=2020,
            after_year=2022,
            plaw_locators={"PL 117-58": plaw_locator(117, 58)},
            enacted="2021-11-15",
        )
    finally:
        archive.close()

    row = next(item for item in report.rows if item.section_key == "42:15908")
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_TYPED_INSERT_USC_REFERENCE_PROJECTION_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "section 7002(a) of the Energy Act of 2020" in row.materialized_text
    assert "section 1606(a) of title 30" in row.oracle_text
    assert report.effect_execution_authorization is False
    assert report.summary()["replay_claims"] is False


@pytest.mark.skipif(
    not _usc_editions_present((2020, 2022), 42),
    reason="canonical USC 2020/2022 Title 42 editions not present in the archive",
)
def test_real_title42_10303_compound_subsection_catchlines_are_oracle_projection() -> None:
    """PL 117-58 §40221 keeps typed nested catchlines out of oracle text."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=42,
            before_year=2020,
            after_year=2022,
            plaw_locators={"PL 117-58": plaw_locator(117, 58)},
            enacted="2021-11-15",
        )
    finally:
        archive.close()

    row = next(item for item in report.rows if item.section_key == "42:10303")
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_TYPED_SUBSECTION_CATCHLINE_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "Grants.—“(1) In general.—" in row.materialized_text
    assert "Evaluation of Water Resources Research Program.—“(1) In general.—" in row.materialized_text
    assert "Grants.—“(1) In general.—" not in row.oracle_text
    assert "Evaluation of Water Resources Research Program.—“(1) In general.—" not in row.oracle_text
    assert report.effect_execution_authorization is False
    assert report.summary()["replay_claims"] is False


@pytest.mark.skipif(
    not _usc_editions_present((2020, 2022), 42),
    reason="canonical USC 2020/2022 Title 42 editions not present in the archive",
)
def test_real_title42_15882_heading_insert_and_subsection_heading_projection() -> None:
    """PL 117-58 §40332 keeps a compact heading edit out of body replay."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=42,
            before_year=2020,
            after_year=2022,
            plaw_locators={"PL 117-58": plaw_locator(117, 58)},
            enacted="2021-11-15",
        )
        pl11758 = read_plaw(archive, 117, 58)
    finally:
        archive.close()

    assert pl11758 is not None
    lowered = lower_plaw_amendatory(
        pl11758,
        statute_id="PL 117-58",
        enacted="2021-11-15",
        proof_title="42",
    )
    heading_instruction = next(
        item
        for item in lowered.instructions
        if item.instruction_id.endswith("/s40332/a/1")
    )
    assert heading_instruction.operation is None
    assert heading_instruction.finding is not None
    assert heading_instruction.finding.rule_id == HEADING_INSERT_FINDING_RULE_ID

    row = next(item for item in report.rows if item.section_key == "42:15882")
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_SUBSECTION_HEADING_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "capital improvement concerned" in row.materialized_text
    assert "improvement incentives" not in row.materialized_text
    assert "Authorization of Appropriations.—" in row.materialized_text
    assert "Authorization of Appropriations.—" not in row.oracle_text
    assert report.effect_execution_authorization is False
    assert report.summary()["replay_claims"] is False


@pytest.mark.skipif(
    not _usc_editions_present((2016, 2018), 11),
    reason="canonical USC 2016/2018 Title 11 editions not present in the archive",
)
def test_real_title11_2016_2018_applicability_at_enactment_is_not_deferred() -> None:
    """PL 115-72 §1005 stays in the replay claim set at the 2018 edition.

    Its ``Effective Date`` subsection governs bankruptcy-case applicability on
    enactment.  Before the typed scope distinction, all four changed sections
    were classified as deferred and the mutation-boundary proof was unresolved.
    """
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=11, before_year=2016, after_year=2018
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=11,
            before_year=2016,
            after_year=2018,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    assert set(report.claimed_sections) == {
        "11:1222",
        "11:1228",
        "11:1229",
        "11:1232",
    }
    north_star = report.north_star()
    assert north_star["deferred_op_sections"] == []
    assert report.boundary_proof.boundary_proof_status == "proved"
    assert any(
        finding.rule_id == APPLICABILITY_AT_ENACTMENT_RULE_ID
        for finding in report.lowering_findings
    )
    # §1228's two direct typed punctuation-insert children must replay in source
    # order as two comma patches; the prior generic two-quoted branch swapped the
    # anchors and made LawVM wrong.  §1232 is intentionally kept separate: its
    # remaining quote-glyph/wrapper mismatch is an oracle-suspect projection
    # residual, not evidence for a replay quote-stripping fallback.
    row1228 = next(row for row in report.rows if row.section_key == "11:1228")
    assert row1228.row_status is USDryRunRowStatus.AGREE
    assert row1228.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    row1232 = next(row for row in report.rows if row.section_key == "11:1232")
    assert row1232.row_status is USDryRunRowStatus.RESIDUAL
    assert row1232.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row1232.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_TYPED_INSERT_QUOTE_WRAPPER_RULE_ID
    assert "debtor’s" in row1232.materialized_text
    assert "debtor's" in row1232.oracle_text
    assert row1232.materialized_text != row1232.oracle_text
    assert report.effect_execution_authorization is False


@pytest.mark.skipif(
    not _usc_editions_present((2022, 2023), 50),
    reason="canonical USC 2022/2023 Title 50 editions not present in the archive",
)
def test_real_title50_98g_compound_tail_preserves_later_paragraphs() -> None:
    """PL 118-31 §1411(e)(2)(B) must not tank §98g after paragraph (2)."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=50, before_year=2022, after_year=2023
        )
        assert locators is not None
        assert locators == {"PL 118-31": "us://plaw/118/publ31.xml"}
        report = build_us_dry_run_from_archive(
            archive,
            title=50,
            before_year=2022,
            after_year=2023,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["50:98g"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert row.materialized_text == row.oracle_text
    assert "(3) Investigations under paragraph (1)" in row.materialized_text
    assert "determine and develop new domestic sources" not in row.materialized_text
    assert "/us/pl/118/31/dA/tXIV/stB/s1411/e/2/B/i" in row.op_id
    assert "/us/pl/118/31/dA/tXIV/stB/s1411/e/2/B/ii" in row.op_id
    assert not any(
        "/us/pl/118/31/dA/tXIV/stB/s1411/e/2/B/" in refusal.op_id
        for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2022, 2023), 50),
    reason="canonical USC 2022/2023 Title 50 editions not present in the archive",
)
def test_real_title50_98e_add_at_end_normalizes_typed_marker_wrappers() -> None:
    """PL 118-31 §1411(b)(4) carries typed ``(g)/(h)`` append children."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=50, before_year=2022, after_year=2023
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=50,
            before_year=2022,
            after_year=2023,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["50:98e"]
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_SOURCE_TRUNCATED_PAYLOAD_RULE_ID
    assert "“(g)" not in row.materialized_text
    assert "“(2)" not in row.materialized_text
    assert any(
        finding.rule_id == STRUCTURAL_QUOTE_MARKER_NORMALIZATION_FINDING_RULE_ID
        and finding.instruction_id.endswith("/s1411/b/4")
        for finding in report.lowering_findings
    )


@pytest.mark.skipif(
    not _usc_editions_present((2022, 2023), 50),
    reason="canonical USC 2022/2023 Title 50 editions not present in the archive",
)
def test_real_title50_98h6_projects_slip_law_catchline_before_replay() -> None:
    """PL 118-31 §1411(e)(1) keeps ``SEC. 15.`` out of the USC body payload.

    The source chapeau names Section 15 of the National Strategic and Critical
    Materials Stock Piling Act, while the typed target is 50 U.S.C. §98h–6.  The
    Statutes-at-Large catchline is therefore source metadata; this end-to-end
    assertion drives the archive → lowerer → replay path and guards against a
    late dry-run text rescan reintroducing it.
    """
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=50, before_year=2022, after_year=2023
        )
        assert locators is not None
        assert locators == {"PL 118-31": "us://plaw/118/publ31.xml"}
        report = build_us_dry_run_from_archive(
            archive,
            title=50,
            before_year=2022,
            after_year=2023,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["50:98h–6"]
    assert "/us/pl/118/31/dA/tXIV/stB/s1411/e/1" == row.op_id
    assert "SEC. 15. DEVELOPMENT" not in row.materialized_text
    assert "(a) Duties.—" in row.materialized_text
    assert "“(a)" not in row.materialized_text
    assert "“(1)" not in row.materialized_text
    assert any(
        finding.rule_id == RULE_AMEND_TO_READ_SOURCE_CATCHLINE
        for finding in report.lowering_findings
    )
    assert any(
        finding.rule_id == STRUCTURAL_QUOTE_MARKER_NORMALIZATION_FINDING_RULE_ID
        and finding.instruction_id == row.op_id
        for finding in report.lowering_findings
    )


@pytest.mark.skipif(
    not _usc_editions_present((2022, 2023), 50),
    reason="canonical USC 2022/2023 Title 50 editions not present in the archive",
)
def test_real_title50_98h3_citation_suffix_is_oracle_projection() -> None:
    """PL 118-31 §1411(e)(2)(C) carries one OLRC citation-suffix cleanup."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=50, before_year=2022, after_year=2023
        )
        assert locators is not None
        assert locators == {"PL 118-31": "us://plaw/118/publ31.xml"}
        report = build_us_dry_run_from_archive(
            archive,
            title=50,
            before_year=2022,
            after_year=2023,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["50:98h–3"]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_CITATION_SUFFIX_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "section 4801 of title 10, United States Code" in row.materialized_text
    assert "section 4801 of title 10, United States Code" not in row.oracle_text


@pytest.mark.skipif(
    not _usc_editions_present((2022, 2023), 50),
    reason="canonical USC 2022/2023 Title 50 editions not present in the archive",
)
def test_real_title50_98a_act_section_reference_is_oracle_projection() -> None:
    """PL 118-31 §1411(a) retains an Act-relative section 6 citation."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=50, before_year=2022, after_year=2023
        )
        assert locators is not None
        assert locators == {"PL 118-31": "us://plaw/118/publ31.xml"}
        report = build_us_dry_run_from_archive(
            archive,
            title=50,
            before_year=2022,
            after_year=2023,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["50:98a"]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_ACT_SECTION_REFERENCE_REKEY_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "section 6(a)(5)" in row.materialized_text
    assert "section 98e(a)(5) of this title" in row.oracle_text


@pytest.mark.skipif(
    not _usc_editions_present((2022, 2023), 50),
    reason="canonical USC 2022/2023 Title 50 editions not present in the archive",
)
def test_real_title50_3032_act_reference_and_catchline_projection() -> None:
    """PL 118-31 §7310(a) proves 103K→3034b while OLRC drops the catchline."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=50, before_year=2022, after_year=2023
        )
        assert locators is not None
        assert locators == {"PL 118-31": "us://plaw/118/publ31.xml"}
        report = build_us_dry_run_from_archive(
            archive,
            title=50,
            before_year=2022,
            after_year=2023,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["50:3032"]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_ACT_SECTION_INSERT_CATCHLINE_REKEY_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "(d) Prohibition on Simultaneous Service" in row.materialized_text
    assert "section 103K" in row.materialized_text
    assert "(d) Prohibition on Simultaneous Service" not in row.oracle_text
    assert "section 3034b of this title" in row.oracle_text
    mapping = next(
        item
        for item in report.act_section_reference_mappings
        if item.act_section == "103K"
    )
    assert mapping.target == LegalAddress(
        path=(("title", "50"), ("section", "3034b"))
    )


@pytest.mark.skipif(
    not _usc_editions_present((2022, 2023), 50),
    reason="canonical USC 2022/2023 Title 50 editions not present in the archive",
)
def test_real_title50_1528_subsection_heading_is_oracle_projection() -> None:
    """PL 118-31 §1061(f) carries a subsection catchline outside the oracle body."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=50, before_year=2022, after_year=2023
        )
        assert locators is not None
        assert locators == {"PL 118-31": "us://plaw/118/publ31.xml"}
        report = build_us_dry_run_from_archive(
            archive,
            title=50,
            before_year=2022,
            after_year=2023,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["50:1528"]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_SUBSECTION_HEADING_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "(a) Notification.—" in row.materialized_text
    assert "(a) Notification.—" not in row.oracle_text


@pytest.mark.skipif(
    not _usc_editions_present((2022, 2023), 50),
    reason="canonical USC 2022/2023 Title 50 editions not present in the archive",
)
def test_real_title50_98h1_absent_text_anchor_is_a_source_gap_not_replay_bug() -> None:
    """PL 118-31 §1411(c)(i) names an Act-relative anchor absent in the USC edition.

    The neighboring §1411(c)(ii) patch still lands on §98h–1, so the section is
    materially composed.  The refused c(i) anchor must remain visible and type the
    surviving mismatch as a source-footing gap; billing the whole row as
    ``lawvm_wrong`` would erase the exact lowering/frontier witness.
    """
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=50, before_year=2022, after_year=2023
        )
        assert locators is not None
        assert locators == {"PL 118-31": "us://plaw/118/publ31.xml"}
        report = build_us_dry_run_from_archive(
            archive,
            title=50,
            before_year=2022,
            after_year=2023,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["50:98h–1"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_TARGET_NODE_ABSENT_RULE_ID
    assert row.disposition == DISPOSITION_MISSING_SOURCE
    assert row.materialized_text != ""
    assert row.materialized_text != row.oracle_text
    assert "/us/pl/118/31/dA/tXIV/stB/s1411/c/1/C/ii" in row.op_id
    refusal = next(
        item
        for item in report.refusals
        if item.op_id.endswith("/s1411/c/1/C/i")
    )
    assert refusal.rule_id == US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID
    assert "required by section 11(a)(2) of this Act" in refusal.message


@pytest.mark.skipif(
    not _usc_editions_present((2022, 2023), 50),
    reason="canonical USC 2022/2023 Title 50 editions not present in the archive",
)
def test_real_title50_3519_boundary_space_is_oracle_projection() -> None:
    """PL 118-31 §7901(g)(5) leaves one source replacement boundary unspaced."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=50, before_year=2022, after_year=2023
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=50,
            before_year=2022,
            after_year=2023,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["50:3519"]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_BOUNDARY_SPACE_AFTER_SOURCE_PATCH_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "titleas a participant" in row.materialized_text
    assert "title as a participant" in row.oracle_text
    assert "/us/pl/118/31/dG/tIX/s7901/g/5" in row.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2022, 2023), 50),
    reason="canonical USC 2022/2023 Title 50 editions not present in the archive",
)
def test_real_title50_3368_enacted_date_is_oracle_projection() -> None:
    """PL 118-31 §7327(d) resolves an enacted-date phrase in the OLRC text."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=50, before_year=2022, after_year=2023
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=50,
            before_year=2022,
            after_year=2023,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["50:3368"]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_ENACTED_DATE_EXPANSION_AFTER_SOURCE_PATCH_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "until the date of the enactment" in row.materialized_text
    assert "until December 22, 2023" in row.oracle_text
    assert "/us/pl/118/31/dG/tIII/stA/s7327/d" in row.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2006, 2008), 11),
    reason="canonical USC 2006/2008 Title 11 editions not present in the archive",
)
def test_real_title11_783_probable_intent_note_is_oracle_suspect() -> None:
    # PL 110-289 §1604(b)(3) says only "striking bridge bank and inserting bridge
    # depository institution".  The 2008 USC note records that OLRC executed the
    # substitution in both the introductory provision and subparagraph (A) "to
    # reflect the probable intent of Congress".  Preserve the source operation's
    # first-match materialization and classify the editorial expansion as a typed
    # oracle residual; never widen the operation from the annual-edition text.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive,
            title=11,
            before_year=2006,
            after_year=2008,
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=11,
            before_year=2006,
            after_year=2008,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["11:783"]
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_PROBABLE_INTENT_SUBSTITUTION_RULE_ID
    assert "bridge bank" in row.materialized_text
    assert "bridge bank" not in row.oracle_text
    finding = next(
        item for item in report.oracle_editorial_findings if item.section_key == "11:783"
    )
    assert finding.operation_ids == (row.op_id,)
    assert "probable intent of Congress" in finding.note_text
    assert "11:783" in report.section_partition().oracle_suspect
    assert report.effect_execution_authorization is False


@pytest.mark.skipif(
    not _usc_editions_present((2006, 2008), 11),
    reason="canonical USC 2006/2008 Title 11 editions not present in the archive",
)
def test_real_title11_104_nested_redesignation_materializes_in_agreement() -> None:
    # Real-corpus witness: PL 110-406 §7 redesignates subsection (b)(1) as
    # subsection (a), its subparagraphs as paragraphs, and the remaining nested
    # paragraphs as subsections (b)/(c).  The first move owns a flattened ``(b)(1)``
    # run-in span, so the materializer must project the typed cross-level marker
    # move and retain every child migration before comparing with the 2008 oracle.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive,
            title=11,
            before_year=2006,
            after_year=2008,
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=11,
            before_year=2006,
            after_year=2008,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["11:104"]
    assert row.row_status == USDryRunRowStatus.AGREE
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert "#n0" in row.op_id and "#n1" in row.op_id and "#n2" in row.op_id
    assert "11:104" in report.section_partition().agreement
    assert any(
        observation.rule_id == US_DRY_RUN_RENUMBER_RUN_IN_MARKER_PROJECTION_RULE_ID
        and observation.state == "materialized"
        and observation.to_address.endswith("subsection:a")
        for observation in report.migration_observations
    )
    assert not any(
        "y69f310a" in refusal.op_id and "104" in refusal.target_address
        for refusal in report.refusals
    )
    assert report.effect_execution_authorization is False


@pytest.mark.skipif(
    not _usc_editions_present((2020, 2022), 18),
    reason="canonical USC 2020/2022 Title 18 editions not present in the archive",
)
def test_real_pl117_81_title18_1385_uses_contextual_strike_insert_boundary():
    # Real-corpus witness: PL 117-81 §1045(1) amends 18 U.S.C. §1385 with
    # "striking 'or' after 'Army' and inserting ', the Navy, the Marine Corps,'".
    # The operation must carry the exact context-bound selector; the old generic
    # lowering replaced "or" with "Army" and produced a billable lawvm_wrong row.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 117, 81)
    finally:
        archive.close()
    assert blob is not None
    lowered = lower_plaw_amendatory(
        blob, statute_id="PL 117-81", enacted="2021-12-27", proof_title="18"
    )
    matches = [
        instr
        for instr in lowered.instructions
        if instr.target_address == LegalAddress(
            path=(("title", "18"), ("section", "1385"))
        )
        and "after" in instr.raw_text.lower()
        and "Army" in instr.raw_text
    ]
    assert matches, "PL 117-81 §1045(1) contextual amendment was not extracted"
    instr = matches[0]
    assert instr.witness_rule_id == RULE_STRIKE_INSERT_CONTEXTUAL
    assert instr.operation is not None
    assert instr.operation.text_patch is not None
    assert instr.operation.text_patch.selector.match_text == "Army or"
    assert instr.operation.text_patch.replacement == "Army, the Navy, the Marine Corps,"


@pytest.mark.skipif(
    not _usc_editions_present((2020, 2022), 18),
    reason="canonical USC 2020/2022 Title 18 editions not present in the archive",
)
def test_real_pl117_103_title18_2242_preserves_terminal_semicolon_word_boundary():
    # Real-corpus witness: PL 117-103 §1202(b)(2) inserts ``or`` after the
    # semicolon in paragraph (2)(B) of 18 U.S.C. §2242.  The source's terminal
    # punctuation anchor is a word boundary, so the lowered operation must carry
    # ``; or`` into replay rather than the old ``;or`` collapse.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw, read_usc_annual

    archive = open_us_federal_farchive(readonly=True)
    try:
        before_blob = read_usc_annual(archive, 2020, 18)
        pl_blob = read_plaw(archive, 117, 103)
    finally:
        archive.close()
    assert before_blob is not None
    assert pl_blob is not None

    before_doc = parse_usc_title_document(before_blob, title=18, year="2020")
    before_section = before_doc.section_by_number("2242")
    assert before_section is not None
    lowered = lower_plaw_amendatory(
        pl_blob, statute_id="PL 117-103", enacted="2022-03-15", proof_title="18"
    )
    matches = [
        instr
        for instr in lowered.instructions
        if instr.operation is not None
        and instr.operation.witness_rule_id == RULE_INSERT_END_PUNCT
        and instr.operation.target.path[-2:]
        == (("paragraph", "2"), ("subparagraph", "B"),)
    ]
    assert matches, "PL 117-103 §1202(b)(2) terminal semicolon insert was not lowered"
    operation = matches[0].operation
    assert operation is not None and operation.text_patch is not None
    assert operation.text_patch.selector.match_text == ";"
    assert operation.text_patch.replacement == "; or"

    node_overrides = {
        _subsection_segments(node.address): node.text
        for node in split_statutory_subsections(before_section)[0]
    }
    outcome = _materialize_one(
        operation,
        before_section.statutory_text,
        before_section=before_section,
        node_overrides=node_overrides,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert "; or" in materialized
    assert ";or" not in materialized


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl117_103_title18_2242_insert_precedes_flush_tail_in_full_window():
    # Full production-path witness: PL 117-103 §1202(b)(1)-(3) first edits the
    # terminal ``or``/semicolon and then inserts paragraph (3) after paragraph
    # (2).  The annual source exposes the trailing ``or attempts ...`` as an
    # unlabeled flush node, so the new paragraph must land before that tail.
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=18,
            before_year=2020,
            after_year=2022,
            plaw_locators={"PL 117-103": plaw_locator(117, 103)},
            enacted="2022-03-15",
        )
    finally:
        archive.close()

    row = {r.section_key: r for r in report.rows}["18:2242"]
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert (
        "(B) physically incapable of declining participation in, or "
        "communicating unwillingness to engage in, that sexual act; or (3) engages "
        "in a sexual act with another person without that other person’s consent"
    ) in row.materialized_text
    assert "; or (3) engages" in row.materialized_text
    assert "; (3) engages" not in row.materialized_text
    assert "; or or attempts to do so" not in row.materialized_text
    observations = [
        observation
        for observation in report.insert_after_tail_observations
        if observation.anchor_address.endswith("/paragraph:2")
    ]
    assert len(observations) == 1
    assert (
        observations[0].rule_id
        == US_DRY_RUN_INSERT_AFTER_NODE_BEFORE_UNLABELED_TAIL_RULE_ID
    )
    assert observations[0].preserved_tail.startswith("or attempts to do so")


@pytest.mark.skipif(
    not _usc_editions_present((2020, 2022), 18),
    reason="canonical USC 2020/2022 Title 18 editions not present in the archive",
)
def test_real_pl117_176_title18_2255_replaces_the_entire_subsection_subtree() -> None:
    # Real-corpus witness: PL 117-176 §2 strikes subsection (b) of 18 U.S.C. §2255
    # and inserts a new subsection with no child paragraphs. The old subsection's
    # limitation paragraphs must disappear with their parent; retaining them was
    # the source of the former 18:2255 lawvm_wrong materialization.
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw, read_usc_annual

    archive = open_us_federal_farchive(readonly=True)
    try:
        before_blob = read_usc_annual(archive, 2020, 18)
        after_blob = read_usc_annual(archive, 2022, 18)
        pl_blob = read_plaw(archive, 117, 176)
    finally:
        archive.close()
    assert before_blob is not None
    assert after_blob is not None
    assert pl_blob is not None

    before_doc = parse_usc_title_document(before_blob, title=18, year="2020")
    after_doc = parse_usc_title_document(after_blob, title=18, year="2022")
    before_section = before_doc.section_by_number("2255")
    after_section = after_doc.section_by_number("2255")
    assert before_section is not None
    assert after_section is not None

    lowered = lower_plaw_amendatory(
        pl_blob, statute_id="PL 117-176", enacted="2022-09-15", proof_title="18"
    )
    matches = [
        instr
        for instr in lowered.instructions
        if instr.operation is not None
        and instr.operation.target.path
        == (
            ("title", "18"),
            ("section", "2255"),
            ("subsection", "b"),
        )
    ]
    assert matches, "PL 117-176 §2 subsection (b) replacement was not lowered"
    instr = matches[0]
    assert instr.operation is not None
    assert instr.operation.action is StructuralAction.REPLACE
    assert instr.operation.payload is not None
    assert "There shall be no time limit" in instr.operation.payload.text

    node_overrides = {
        _subsection_segments(node.address): node.text
        for node in split_statutory_subsections(before_section)[0]
    }
    outcome = _materialize_one(
        instr.operation,
        before_section.statutory_text,
        before_section=before_section,
        node_overrides=node_overrides,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert "There shall be no time limit for the filing of a complaint" in materialized
    assert "There shall be no time limit for the filing of a complaint" in after_section.statutory_text
    assert materialized == after_section.statutory_text


@pytest.mark.skipif(
    not _usc_editions_present((2018, 2020), 11),
    reason="USC 2018/2020 Title 11 editions not present in the canonical archive",
)
def test_real_title11_2018_2020_window_composes_multi_law_amendments() -> None:
    # The richer 116th-Congress window: real substantive Title 11 textual
    # amendments across eight Public Laws. This pins the HONEST numbers and the
    # decomposition into typed residual classes — no agreement is forced.
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=11,
            before_year=2018,
            after_year=2020,
            plaw_locators={
                f"PL 116-{n}": plaw_locator(116, n) for n in _WINDOW_2018_2020_LAWS
            },
        )
    finally:
        archive.close()

    summary = report.summary()
    # 40 sections genuinely changed across the two editions (a fact of the source).
    assert summary["oracle_changed_section_count"] == 40
    # Sub-section structural redesignations (paragraph/clause REPLACE/INSERT, the
    # SBRA subchapter-V form) are now materialized at SUB-SECTION granularity: the
    # edit is scoped to the targeted node located by the pinned address convention,
    # and synthetic child nodes introduced by earlier sibling ops are indexed so
    # later amendments can locate them.  No composition phase now fails with the
    # `subsection_target_node_not_located` residual for this window.
    node_not_located = [
        r
        for r in report.residual_rows()
        if r.rule_id == US_DRY_RUN_RESIDUAL_SUBSECTION_NODE_NOT_LOCATED_RULE_ID
    ]
    assert not node_not_located, "SBRA structural redesignations should compose without node-not-located residuals"
    # §101 is amended by FIVE window ops (116-51/52/92/136); they compose into ONE
    # row, not five. (PL 116-51's each-place debt-limit strike materializes; the
    # SBRA/PL 116-136 structural redesignations now compose.)
    s101_rows = [r for r in report.rows if r.section_key == "11:101"]
    assert len(s101_rows) == 1
    # Every published residual is typed (no blank disposition) and the gate is shut.
    for row in report.residual_rows():
        assert row.disposition in (
            DISPOSITION_LAWVM_WRONG,
            DISPOSITION_ORACLE_SUSPECT,
        )
    assert report.effect_execution_authorization is False

    # Residual regression fence: these sections previously fell into lawvm_wrong
    # because of redesignate-range mis-typing, mis-applied conditional/sunset
    # effective scopes, or container-level token replacement missing the deeper
    # descendants (§365's 120->210 strike in paragraph (4) only reaches the
    # actual occurrences through subparagraph/clause nodes).
    lawvm_wrong_sections = {
        r.section_key
        for r in report.rows
        if r.disposition == DISPOSITION_LAWVM_WRONG
    }
    assert "11:103" not in lawvm_wrong_sections
    assert "11:503" not in lawvm_wrong_sections
    assert "11:1182" not in lawvm_wrong_sections
    assert "11:365" not in lawvm_wrong_sections
    assert "11:541" not in lawvm_wrong_sections

    # §101 had a remaining lawvm_wrong caused by a USLM XML-truncated SBRA
    # redesignation clause (PL 116-54 /s4/a/1/B/ii/II: "(i) any member").  It is
    # now classified as oracle_suspect under the source-truncated-payload rule
    # rather than lawvm_wrong, because our materialization is source-faithful.
    assert "11:101" not in lawvm_wrong_sections
    s101 = {r.section_key: r for r in report.rows}.get("11:101")
    assert s101 is not None
    assert s101.disposition == DISPOSITION_ORACLE_SUSPECT
    assert s101.rule_id == US_DRY_RUN_RESIDUAL_SOURCE_TRUNCATED_PAYLOAD_RULE_ID

    # Oracle-suspect residuals are now numerous (editorial quote shapes, dropped
    # marginal notes, etc.). We only assert a stable floor rather than pinning a
    # single section: the exact section representative can shift as composition
    # improves.
    disp = summary["residual_disposition_counts"]
    assert disp.get(DISPOSITION_ORACLE_SUSPECT, 0) >= 3
    # §1329 now reaches exact agreement: the PL 116-136 insert
    # of subsection (d) and the PL 116-260 insert of subsection (e) both carry
    # future effective dates (1 year after enactment for the (d) sunset package;
    # the (e) package is also after 2020-12-31). The temporal guard defers the
    # sunset strike that would remove (d), so the materialized text keeps both
    # temporary subsections and matches the 2020 after-edition.
    s1329 = {r.section_key: r for r in report.rows}.get("11:1329")
    assert s1329 is not None
    assert s1329.row_status == USDryRunRowStatus.AGREE
    assert s1329.disposition == ""
    assert s1329.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    # §547(b) (PL 116-54 §3(a)) is "inserting '<due-diligence clause>' after 'may'"
    # with NO striking — an insert-after, not a strike_insert. The lowering now
    # classifies it correctly and finds the anchor "may" in the 2018 edition, so it
    # is no longer a match-not-found residual. It stays a residual only because the
    # section also acquired a "(j)" subsection via another window amendment not
    # lowered here — honest incompleteness, never repaired to the oracle.
    s547 = {r.section_key: r for r in report.rows}.get("11:547")
    assert s547 is not None
    assert s547.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    # The insert-after materialization and the (j) subsection quote-shape differences
    # both fall under OLRC editorial projection once quote/spacing normalization is
    # applied, so the residual is oracle_suspect rather than lawvm_wrong.
    assert s547.disposition == DISPOSITION_ORACLE_SUSPECT
    # The insert-after materialized the clause AT the "may" anchor (not inverted).
    assert "may, based on reasonable due diligence" in s547.materialized_text
    # The fixes turn the first real substantive textual amendment into an
    # AGREEMENT: §525's add-at-end (PL 116-260) materializes exactly the oracle.
    agreements = [
        r.section_key
        for r in report.rows
        if r.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    ]
    assert "11:525" in agreements
    assert report.north_star()["sections_materialized_in_agreement"] >= 1
    # PL 116-260 contains future-effective provisions (e.g. §502(b)(9)(C)) whose
    # effective date is 2021-12-27. They must not be applied against the 2020
    # after-edition, so they surface as typed deferred refusals rather than
    # lawvm_wrong materializations. (§541's structural composition gap was fixed
    # separately by anchoring the paragraph (11) insertion after the full paragraph
    # (10) subtree, including its subparagraphs.)
    deferred = [
        r
        for r in report.refusals
        if r.rule_id == US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID
    ]
    assert deferred, "expected deferred-op refusals for PL 116-260 future-effective provisions"
    for section in ("502",):
        row = {r.section_key: r for r in report.rows}.get(f"11:{section}")
        if row is not None:
            assert row.disposition != DISPOSITION_LAWVM_WRONG, (
                f"{section} should not stay lawvm_wrong after delayed ops are skipped"
            )


@pytest.mark.skipif(
    not _usc_editions_present((2020, 2022), 11),
    reason="USC 2020/2022 Title 11 editions not present in the canonical archive",
)
def test_real_title11_1329_expired_overlay_is_typed_sunset_reversion() -> None:
    # PL 117-5's only 2020->2022 operation edits §1329(d)(1), but the after
    # edition has removed the temporary (d)/(e) overlays and exactly matches the
    # 2018 permanent section.  The claimed operation must therefore be carried as
    # a temporal sunset residual, not billed as a replay defect.  The materialized
    # text remains source-faithful and replay stays blocked.
    from lawvm.tools.us_anchor_manifest import _repo_root
    from lawvm.us_federal.bench import DEFAULT_CORPUS_PATH, derive_window_law_locators, load_corpus
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    window = next(
        item
        for item in load_corpus(_repo_root() / DEFAULT_CORPUS_PATH)
        if item.key == "title11:2020->2022"
    )
    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive,
            title=window.title,
            before_year=window.before_year,
            after_year=window.after_year,
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=window.title,
            before_year=window.before_year,
            after_year=window.after_year,
            plaw_locators=locators,
            prior_edition_years=window.prior_edition_years,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["11:1329"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.rule_id == US_SUNSET_REVERSION_RULE_ID
    assert row.disposition == DISPOSITION_SUNSET_REVERSION
    assert "(d)(1)" in row.materialized_text
    assert "(d)(1)" not in row.oracle_text
    classification = next(
        item for item in report.sunset_reversions if item.section == "1329"
    )
    assert classification.witness.reverts_to_edition_year == "2018"
    assert classification.witness.sunset_date == "2022-03-27"
    assert report.effect_execution_authorization is False


@pytest.mark.skipif(
    not _canonical_archive_available(),
    reason="canonical us_federal.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
def test_real_pl118_42_lowers_one_title11_text_replace_op() -> None:
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        blob = read_plaw(archive, 118, 42)
    finally:
        archive.close()
    assert blob is not None
    report = lower_plaw_amendatory(blob, statute_id="PL 118-42", enacted="2024-03-09")
    title11_ops = [
        op
        for op in report.operations()
        if op.target.path and op.target.path[0] == ("title", "11")
    ]
    assert len(title11_ops) == 1
    op = title11_ops[0]
    assert op.action is StructuralAction.TEXT_PATCH
    assert op.text_patch is not None
    assert op.text_patch.kind is TextPatchKindEnum.REPLACE


def test_relative_sibling_title_scope_replays_only_the_named_subparagraph() -> None:
    # Synthetic end-to-end witness for PL 116-283 §501(c)(1)/(2): lowering must
    # obtain title 10 from the explicit sibling, then replay the relative §526
    # patch only inside (b)(3)(A), leaving the neighboring 20/68/144 values intact.
    pl = (
        '<lawDoc xmlns="http://schemas.gpo.gov/xml/uslm">'
        '<meta><congress>116</congress><docNumber>900</docNumber>'
        '<approvedDate>2021-01-01</approvedDate></meta><main>'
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
        '</subsection></section></main></lawDoc>'
    ).encode()
    lowered = lower_plaw_amendatory(
        pl, statute_id="PL 116-283", enacted="2021-01-01", proof_title="10"
    )
    instr = next(i for i in lowered.instructions if i.instruction_id.endswith("/s1/c/2"))
    assert instr.operation is not None
    assert RULE_RELATIVE_SIBLING_TITLE_SCOPE in instr.operation.provenance_tags

    section = synthetic_usc_section(
        title=10,
        section="526",
        text=(
            "(a) General provisions. "
            "(b) Strength limitations. "
            "(1) The first limit. "
            "(2) The second limit. "
            "(3) (A) The grade of general may not exceed 20; "
            "(B) The grade of lieutenant may not exceed 68; "
            "(C) The grade of colonel may not exceed 144."
        ),
    )
    nodes, _ = split_statutory_subsections(section)
    node_overrides = {_subsection_segments(node.address): node.text for node in nodes}
    outcome = _materialize_one(
        instr.operation,
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert "may not exceed 19;" in materialized
    assert "may not exceed 68;" in materialized
    assert "may not exceed 144." in materialized


@pytest.mark.skipif(
    not _usc_editions_present((2018, 2020), 10),
    reason="USC 2018/2020 Title 10 editions not present in the canonical archive",
)
def test_real_title10_526_strike_is_node_scoped_and_source_typo_fix_replays() -> None:
    # §526(b)(3)(A) "may not exceed 20" -> "may not exceed 19" (NDAA FY2021,
    # PL 116-283 §501). The strike anchor "20" recurs all over the section
    # (122004, 120 days, January 1, 2014, December 31, 2022, ...). A whole-section
    # string replace would hit the wrong "20". The op is node-scoped to (b)(3)(A),
    # so ONLY that clause's "20" becomes "19" and every other "20" is untouched.
    #
    # The sibling-title scope resolver supplies title 10 for §501(c)(2), so the
    # section-level operation is now lowered.  PL 116-92 §1731(a)(17), also in
    # this window, independently supplies the subsection-(k) ``number of`` →
    # ``the number of`` correction; the source witness is replayed rather than
    # treated as an editorial oracle change.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.sources import open_us_federal_farchive
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2018, after_year=2020
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2018,
            after_year=2020,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    rows = {row.section_key: row for row in report.rows}
    assert "10:526" in rows, "section 526 must be claimed (the (b)(3)(A) op lowers)"
    row = rows["10:526"]
    # The (b)(3)(A) clause was node-scoped: exactly one "20" became "19".
    assert "in the grade of general or admiral may not exceed 19;" in row.materialized_text
    # The (b)(3)(B)/(C) limits keeping "68" and "144" prove no over-broad strike.
    assert "may not exceed 68;" in row.materialized_text
    assert "may not exceed 144." in row.materialized_text
    # PL 116-92 §1731(a)(17) is in this 2018→2020 window and explicitly inserts
    # ``the`` before ``number of general officers`` in subsection (k).  The
    # source-backed text patch must therefore replay to agreement; treating it as
    # an OLRC-only correction would be over-retention of a legal amendment.
    assert row.row_status == USDryRunRowStatus.AGREE
    assert row.disposition == ""
    assert "shall not apply to the number of" in row.oracle_text
    assert "shall not apply to the number of" in row.materialized_text


@pytest.mark.skipif(
    not _usc_editions_present((2010, 2012), 35),
    reason="USC 2010/2012 Title 35 editions not present in the canonical archive",
)
def test_real_title35_section123_does_not_duplicate_already_present_insert() -> None:
    """PL 112-29's new §123 plus PL 112-274's clerical insert compose once."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=35, before_year=2010, after_year=2012
        )
        assert locators
        report = build_us_dry_run_from_archive(
            archive,
            title=35,
            before_year=2010,
            after_year=2012,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["35:123"]
    assert row.disposition != DISPOSITION_LAWVM_WRONG
    assert "For purposes of this title of this title" not in row.materialized_text
    matching = [
        observation
        for observation in report.idempotent_text_insertions
        if observation.target_address == "title:35/section:123/subsection:a"
        and observation.anchor_text == "For purposes"
        and observation.inserted_text == " of this title"
    ]
    assert len(matching) == 1


@pytest.mark.skipif(
    not _usc_editions_present((2010, 2012), 35),
    reason="USC 2010/2012 Title 35 editions not present in the canonical archive",
)
def test_real_title35_whole_title_each_place_strike_replays_before_comparison() -> None:
    """PL 112-29 §20(j)'s title-wide strike is not an unresolved residual.

    The source chapeau is flattened without a target ref.  Its typed title-scope
    resolver must fan the operation onto §121, where the enacted strike and the
    later AIA patch compose to the after-edition body.
    """
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=35, before_year=2010, after_year=2012
        )
        assert locators
        report = build_us_dry_run_from_archive(
            archive,
            title=35,
            before_year=2010,
            after_year=2012,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["35:121"]
    assert row.row_status == USDryRunRowStatus.AGREE
    assert row.disposition == ""
    assert "PL 112-29#instr153@s121" in row.op_id
    assert "of this title" not in row.materialized_text
    assert "of this title" not in row.oracle_text


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_usc_reference_rekeys_are_oracle_projections() -> None:
    """PL 113-291's complete U.S.C. rekeys explain two OLRC-only residuals.

    Sections 231 and 2409 retain the old cross-references in the enacted
    materialization, while the same active source window explicitly rekeys
    those citations elsewhere.  The source-faithful text stays untouched; only
    the comparison row is classified as an oracle projection.
    """
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    rows = {row.section_key: row for row in report.rows}
    section231 = rows["10:231"]
    assert section231.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_CROSS_REFERENCE_REKEY_RULE_ID
    assert section231.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "50 U.S.C. 404a" in section231.materialized_text
    assert "50 U.S.C. 3043" in section231.oracle_text

    section2409 = rows["10:2409"]
    assert section2409.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_CROSS_REFERENCE_REKEY_RULE_ID
    assert section2409.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "50 U.S.C. 401a(4)" in section2409.materialized_text
    assert "50 U.S.C. 3003(4)" in section2409.oracle_text


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2926_catchline_only_insert_is_source_truncated() -> None:
    # Real-corpus witness: PL 113-291 §901(g)(1)(A) carries only the §2926
    # catchline in its typed whole-section INSERT.  The 2014 Code supplies the
    # statutory body, so the residual must stay on the source/oracle surface
    # instead of treating the catchline-only materialization as a replay failure.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:2926"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_SOURCE_TRUNCATED_PAYLOAD_RULE_ID
    assert row.before_text == ""
    assert row.materialized_text == "§ 2926. Operational energy activities"
    assert row.oracle_text.startswith("(a) Alternative Fuel Activities.—")
    assert "/us/pl/113/291/dA/tIX/stA/s901/g/1/A" in row.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="USC 2014/2016 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2330a_section_terminal_payload_replays_in_window() -> None:
    # Production-path witness: PL 114-328 §812(b) replaces §2330a's terminal
    # period with a typed quotedContent block.  The section row must include that
    # source operation and the inserted service-acquisition text; it must not
    # silently disappear merely because the payload has nested paragraphs.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2014, after_year=2016
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:2330a"]
    assert "/us/pl/114/328/dA/tVIII/stC/s812/b" in row.op_id
    assert (
        "for services in the following service acquisition portfolio groups:"
        in row.materialized_text
    )
    assert "Logistics management services." in row.materialized_text
    assert row.oracle_changed is True


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="USC 2014/2016 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2481_relative_section_head_beats_title_only_href() -> None:
    """PL 114-328 §661(f)'s ``Section 2481(a) of such title`` reaches §2481(a).

    The USLM source carries only a title-level converter href on the instruction;
    its typed relative prose supplies the section/subsection identity.  The
    source patch must land and remain visible even though OLRC re-renders the
    inserted quotation marks on the comparison surface.
    """
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={
                "PL 114-92": plaw_locator(114, 92),
                "PL 114-328": plaw_locator(114, 328),
            },
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:2481"]
    assert "/us/pl/114/328/dA/tVI/stE/s661/f" in row.op_id
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "Any reference in this chapter" in row.materialized_text
    assert "Any reference in this chapter" in row.oracle_text
    assert not any(
        refusal.op_id == "/us/pl/114/328/dA/tVI/stE/s661/f"
        for refusal in report.refusals
    )
    occurrence = next(
        item
        for item in report.source_occurrences
        if item.operation_id == "/us/pl/114/328/dA/tVI/stE/s661/f"
    )
    assert "Section 2481(a) of such title" in occurrence.normalized_surface


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="USC 2014/2016 Title 10 editions not present in the canonical archive",
)
def test_real_title10_1513_relative_such_title_head_replays() -> None:
    """The same quoted-heading target family also owns §1513(3)(B)."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={"PL 114-328": plaw_locator(114, 328)},
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:1513"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.disposition == ""
    assert "/us/pl/114/328/dA/tIX/stF/s953/c" in row.op_id
    assert row.target_address == "title:10/section:1513/paragraph:3/subparagraph:B"
    assert "are recovered to the extent practicable" in row.materialized_text


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="USC 2014/2016 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2199_definition_body_anchor_replays() -> None:
    """PL 114-329 §501(e)(1)(A) edits §2199(3)'s definition body, not its label."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={"PL 114-329": plaw_locator(114, 329)},
        )
        plaw = read_plaw_locator(archive, plaw_locator(114, 329))
    finally:
        archive.close()

    assert plaw is not None
    lowered = lower_plaw_amendatory(
        plaw,
        statute_id="PL 114-329",
        enacted="2016-12-13",
        proof_title="10",
    )
    instruction = next(
        item
        for item in lowered.instructions
        if item.instruction_id.endswith("/s501/e/1/A")
    )
    assert instruction.operation is not None
    patch = instruction.operation.text_patch
    assert patch is not None
    assert patch.selector.occurrence == 1
    assert RULE_DEFINITION_BODY_ANCHOR_OCCURRENCE in instruction.operation.provenance_tags
    assert instruction.finding is not None
    assert instruction.finding.rule_id == RULE_DEFINITION_BODY_ANCHOR_OCCURRENCE

    row = {item.section_key: item for item in report.rows}["10:2199"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.disposition == ""
    assert row.materialized_text == row.oracle_text
    assert (
        '"regional center for the transfer of manufacturing technology" means '
        "a manufacturing extension center"
    ) in row.materialized_text


@pytest.mark.skipif(
    not _usc_editions_present((2023, 2024), 10),
    reason="USC 2023/2024 Title 10 editions not present in the canonical archive",
)
def test_real_title10_3222_duplicate_through_tail_operand_replays() -> None:
    """PL 118-159 §806(b)(3)(B) carries one published ``for the`` duplicate."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2023,
            after_year=2024,
            plaw_locators={"PL 118-159": plaw_locator(118, 159)},
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:3222"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.disposition == ""
    assert row.materialized_text == row.oracle_text
    assert "/us/pl/118/159/dA/tVIII/stA/s806/b/3/B" in row.op_id
    finding = next(
        item
        for item in report.lowering_findings
        if item.instruction_id.endswith("/s806/b/3/B")
    )
    assert finding.rule_id == RULE_STRIKE_INSERT_THROUGH_TAIL_DUPLICATE_FOR_THE


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="USC 2014/2016 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2282_effective_as_of_repeal_is_deferred() -> None:
    """PL 114-328 §1241(d)(5) must not repeal §2282 before 270 days elapse."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={"PL 114-328": plaw_locator(114, 328)},
        )
    finally:
        archive.close()

    assert "10:2282" not in report.claimed_sections
    assert not any(row.section_key == "10:2282" for row in report.rows)
    refusal = next(
        item
        for item in report.refusals
        if item.op_id.endswith("/s1241/d/5")
    )
    assert refusal.rule_id == US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID
    finding = next(
        item
        for item in report.lowering_findings
        if item.instruction_id.endswith("/s1241/d/5")
    )
    assert finding.rule_id == RULE_EFFECTIVE_AS_OF_AFTER_ENACTMENT


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="USC 2014/2016 Title 10 editions not present in the canonical archive",
)
def test_real_title10_350_codification_body_joins_cited_public_law() -> None:
    """PL 114-328 §1241(k)(1) carries PL 113-291 §1268(a)-(f) into §350."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={"PL 114-328": plaw_locator(114, 328)},
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:350"]
    # The source body is complete and source-faithful.  OLRC renders two quote
    # marks and two spaces differently, so retain the comparison as oracle-suspect
    # rather than mutating the enacted payload to match the projection.
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert len(row.materialized_text) > 1800
    assert row.materialized_text.startswith("(a) Operation.—")
    assert "(f) Funding.—" in row.materialized_text
    assert "10:350" in report.claimed_sections
    finding = next(
        item
        for item in report.lowering_findings
        if item.instruction_id.endswith("/s1241/k/1")
    )
    assert finding.rule_id == RULE_CODIFICATION_TEXT_FROM_UNDERLYING_ACT


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="USC 2014/2016 Title 10 editions not present in the canonical archive",
)
def test_real_title10_383_cross_act_renumber_moves_inserted_section_body() -> None:
    """PL 114-92 §1082(a)'s new §383 follows PL 114-328's §283 rekey."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={
                "PL 114-92": plaw_locator(114, 92),
                "PL 114-328": plaw_locator(114, 328),
            },
        )
    finally:
        archive.close()

    rows = {item.section_key: item for item in report.rows}
    row = rows["10:283"]
    # The moved source body is byte-for-byte source-faithful; the annual edition
    # re-renders two typographic details (curly quote marks and a hyphenated
    # compound). Keep that comparison residual on the oracle-suspect lane rather
    # than mutating the enacted payload to make it look identical.
    assert row.op_id.endswith("@destination")
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert (
        row.rule_id
        == US_DRY_RUN_RESIDUAL_ORACLE_CREATED_SECTION_DASH_PROJECTION_RULE_ID
    )
    assert row.target_address == "title:10/section:283"
    assert row.materialized_text.startswith("(a) In General.—Upon the request")
    assert "10:283" in report.claimed_sections
    assert "10:383" not in rows
    migration = [
        observation
        for observation in report.migration_observations
        if observation.from_address == "title:10/section:383"
        and observation.to_address == "title:10/section:283"
    ]
    assert len(migration) == 1
    assert (
        migration[0].rule_id
        == US_DRY_RUN_SECTION_RENUMBER_CREATED_DESTINATION_RULE_ID
    )
    assert not any(
        refusal.op_id.endswith("/s1241/a/2#s21")
        and refusal.rule_id == US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID
        for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="USC 2014/2016 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2380_plural_paragraph_amend_to_read_preserves_intro():
    # Production-path witness: PL 114-92 §851(a)(1) creates §2380 with the
    # introductory ``The Secretary of Defense shall—`` text, then PL 114-328
    # §873 amends only paragraphs (1) and (2).  A section-level replacement
    # would erase that intro; the typed flat-section lowerer must emit two
    # paragraph replacements and leave the source-faithful row on the known
    # quote-wrapper oracle projection only.
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={
                "PL 114-92": plaw_locator(114, 92),
                "PL 114-328": plaw_locator(114, 328),
            },
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:2380"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert "/us/pl/114/92/dA/tVIII/stE/s851/a/1" in row.op_id
    assert "/us/pl/114/328/dA/tVIII/stF/s873#p0" in row.op_id
    assert "/us/pl/114/328/dA/tVIII/stF/s873#p1" in row.op_id
    assert "The Secretary of Defense shall" in row.materialized_text
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert not any(
        "/us/pl/114/328/dA/tVIII/stF/s873#p" in refusal.op_id
        for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="USC 2014/2016 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2576a_prior_sibling_scope_precedes_paragraph_anchor() -> None:
    """PL 114-92 §1051 keeps inherited subsection edits inside §2576a(b)."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={
                "PL 114-92": plaw_locator(114, 92),
                "PL 114-328": plaw_locator(114, 328),
            },
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:2576a"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert "/us/pl/114/92/dA/tX/stE/s1051/b/1" in row.op_id
    assert "/us/pl/114/92/dA/tX/stE/s1051/b/2" in row.op_id
    assert "/us/pl/114/92/dA/tX/stE/s1051/b/3" in row.op_id
    assert "; and (5) the recipient" in row.materialized_text
    assert ". and (c) Consideration" not in row.materialized_text
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="USC 2014/2016 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2642_named_act_child_scope_is_not_claimed() -> None:
    """PL 114-92 §1073(g) must not repeal USC §2642(b) via an Act-note root."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={
                "PL 114-92": plaw_locator(114, 92),
                "PL 114-328": plaw_locator(114, 328),
            },
        )
        plaw = read_plaw_locator(archive, plaw_locator(114, 92))
    finally:
        archive.close()

    assert plaw is not None
    lowered = lower_plaw_amendatory(
        plaw,
        statute_id="PL 114-92",
        enacted="2015-11-25",
        proof_title="10",
    )
    instruction = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/s1073/g")
    )
    assert instruction.target_address is None
    assert instruction.operation is None
    assert instruction.finding is not None
    assert instruction.finding.rule_id == NAMED_ACT_SUBUNIT_SCOPE_UNPROVEN_FINDING_RULE_ID
    rows = {item.section_key: item for item in report.rows}
    assert "10:2642" not in rows
    assert "10:2642" not in report.claimed_sections


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="canonical USC 2014/2016 Title 10 editions not present in the archive",
)
def test_real_title10_2374a_technical_amendment_supersedes_directory_pair() -> None:
    """PL 114-328 §1081(c)(6) is an as-if-included correction to PL 114-92 §1079(a)."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={
                "PL 114-92": plaw_locator(114, 92),
                "PL 114-328": plaw_locator(114, 328),
            },
        )
        technical_blob = read_plaw_locator(archive, plaw_locator(114, 328))
    finally:
        archive.close()

    assert technical_blob is not None
    lowered = lower_plaw_amendatory(
        technical_blob,
        statute_id="PL 114-328",
        enacted="2016-12-23",
        proof_title="10",
    )
    assert len(lowered.technical_overrides) == 1
    row = {item.section_key: item for item in report.rows}["10:2374a"]
    assert row.disposition != DISPOSITION_LAWVM_WRONG
    assert row.rule_id != US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert row.row_status in (USDryRunRowStatus.AGREE, USDryRunRowStatus.RESIDUAL)
    assert "/us/pl/114/328/dA/tX/stG/s1081/c/6/technical/" in row.op_id
    assert "Biennial Report" not in row.materialized_text
    assert "Period" in row.materialized_text
    assert not any(
        refusal.rule_id
        == US_DRY_RUN_REFUSED_TECHNICAL_AMENDMENT_OVERRIDE_UNPROVEN_RULE_ID
        for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="canonical USC 2014/2016 Title 10 editions not present in the canonical archive",
)
def test_real_title10_1449_paragraph_heading_body_pair_replays_in_source_order() -> None:
    """PL 114-328 §643(c)(1) separates a heading insert from a body insert."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={
                "PL 114-92": plaw_locator(114, 92),
                "PL 114-328": plaw_locator(114, 328),
            },
        )
        plaw = read_plaw_locator(archive, plaw_locator(114, 328))
    finally:
        archive.close()

    assert plaw is not None
    lowered = lower_plaw_amendatory(
        plaw,
        statute_id="PL 114-328",
        enacted="2016-12-23",
        proof_title="10",
    )
    body_insert = next(
        item
        for item in lowered.instructions
        if item.instruction_id.endswith("/s643/c/1/B")
    )
    assert body_insert.operation is not None
    assert body_insert.operation.text_patch is not None
    assert body_insert.operation.text_patch.selector.occurrence == 1
    assert RULE_PARAGRAPH_BODY_ANCHOR_OCCURRENCE in body_insert.operation.provenance_tags

    row = {item.section_key: item for item in report.rows}["10:1449"]
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_CASE_PROJECTION_RULE_ID
    assert row.materialized_text.casefold() == row.oracle_text.casefold()
    assert "Deductions from retired pay or crsc" in row.materialized_text
    assert (
        "Any deduction made from retired pay or combat-related special compensation"
        in row.materialized_text
    )
    assert "from retired pay or combat-related special compensation or crsc" not in (
        row.materialized_text
    )


@pytest.mark.skipif(
    not _usc_editions_present((2023, 2024), 10),
    reason="USC 2023/2024 Title 10 editions not present in the canonical archive",
)
def test_real_title10_1558_each_place_punctuation_replays() -> None:
    """PL 118-159 §1701(a)(23)(A) replaces every doubled comma in §1558."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2023,
            after_year=2024,
            plaw_locators={"PL 118-159": plaw_locator(118, 159)},
            enacted="2024-12-23",
        )
        blob = read_plaw(archive, 118, 159)
    finally:
        archive.close()

    assert blob is not None
    lowered = lower_plaw_amendatory(
        blob,
        statute_id="PL 118-159",
        enacted="2024-12-23",
        proof_title="10",
    )
    instruction = next(
        item
        for item in lowered.instructions
        if item.instruction_id.endswith("/s1701/a/23/A")
    )
    assert instruction.operation is not None
    assert instruction.operation.text_patch is not None
    selector = instruction.operation.text_patch.selector
    assert selector.match_text == ",,"
    assert selector.occurrence == -1
    assert selector.occurrence_mode == "Auto"

    row = {item.section_key: item for item in report.rows}["10:1558"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.disposition == ""
    assert ",," not in row.materialized_text
    assert ",," not in row.oracle_text
    assert "/us/pl/118/159/dA/tXVII/s1701/a/23/A" in row.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2022, 2023), 10),
    reason="USC 2022/2023 Title 10 editions not present in the canonical archive",
)
def test_real_title10_pl118_31_contextual_space_force_strikes_preserve_other_services() -> None:
    """PL 118-31's ``Regular`` strikes are scoped to the named Space Force phrase."""

    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2022,
            after_year=2023,
            plaw_locators={"PL 118-31": plaw_locator(118, 31)},
            enacted="2023-12-22",
        )
    finally:
        archive.close()

    rows = {item.section_key: item for item in report.rows}
    for section_key in ("10:531", "10:533", "10:9344", "10:9138", "10:9160", "10:9252"):
        row = rows[section_key]
        assert row.row_status is USDryRunRowStatus.AGREE
        assert row.disposition == ""
        assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
        assert row.materialized_text == row.oracle_text
        if section_key in {"10:531", "10:533"}:
            assert "Regular Army" in row.materialized_text
        elif section_key in {"10:9138", "10:9160", "10:9252"}:
            assert "Regular Air Force" in row.materialized_text
        assert "Regular Space Force" not in row.materialized_text
    assert "/us/pl/118/31/dA/tXVII/stA/s1716/b/2" in rows["10:531"].op_id
    assert "/us/pl/118/31/dA/tXVII/stA/s1716/b/4" in rows["10:533"].op_id


@pytest.mark.skipif(
    not _usc_editions_present((2023, 2024), 10),
    reason="USC 2023/2024 Title 10 editions not present in the canonical archive",
)
def test_real_title10_pl118_159_contextual_before_strike_removes_only_named_word() -> None:
    """PL 118-159 §1701(a)(5) scopes ``the`` to its named following phrase."""

    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2023,
            after_year=2024,
            plaw_locators={"PL 118-159": plaw_locator(118, 159)},
            enacted="2024-12-23",
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:222a"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.disposition == ""
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert row.materialized_text == row.oracle_text
    assert "receipt of all of the reports" in row.materialized_text
    assert "receipt of the all of the reports" not in row.materialized_text
    assert "/us/pl/118/159/dA/tXVII/s1701/a/5" in row.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2016, 2018), 10),
    reason="USC 2016/2018 Title 10 editions not present in the canonical archive",
)
def test_real_title10_pl115_91_terminal_child_strike_preserves_following_and() -> None:
    """PL 115-91 §1081(a)(43) strikes ``and`` only in paragraph (4)."""

    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2016,
            after_year=2018,
            plaw_locators={"PL 115-91": plaw_locator(115, 91)},
            enacted="2017-12-12",
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:2576a"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.disposition == ""
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert row.materialized_text == row.oracle_text
    assert "recipient; (5)" in row.materialized_text
    assert "recipient; and (5)" not in row.materialized_text
    assert "/us/pl/115/91/dA/tX/stH/s1081/a/43" in row.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2018, 2020), 10),
    reason="USC 2018/2020 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2890a_titled_anchor_insert_is_accounted_in_window() -> None:
    # Production-path witness: PL 116-92 §3012(a) inserts new §2890a after
    # §2890 ``of such title``.  The 2020 oracle does not expose a §2890a row, so
    # this test deliberately asserts the typed over-materialization residual:
    # the source operation is present and materialized, while the oracle gap is
    # charged as a LawVM-side comparison residual rather than laundered as an
    # agreement or silently dropped.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2018, after_year=2020
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2018,
            after_year=2020,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    assert "10:2890a" in report.claimed_sections
    row = {item.section_key: item for item in report.rows}["10:2890a"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_OVER_MATERIALIZED
    assert row.rule_id == US_DRY_RUN_RESIDUAL_OVER_MATERIALIZED_MIS_ROUTE_RULE_ID
    assert row.oracle_changed is False
    assert "/us/pl/116/92/dB/tXXX/stA/s3012/a" in row.op_id
    assert "Chief Housing Officer" in row.materialized_text
    assert row.oracle_text == ""


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_retained_source_patch_is_oracle_projection() -> None:
    # PL 113-67 §403(b) explicitly changes the unique ``paragraph (3)``
    # reference in §1410(1).  PL 113-76 §10001(b)(1) supplies two source-backed
    # replacements in §1413a(b)(3).  The after-edition retains both exact before
    # texts; the source-faithful patches are therefore oracle-retention residuals.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:1410"]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_RETAINED_SOURCE_TEXT_PATCH_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "paragraph (3) or (4)" in row.materialized_text
    assert "paragraph (3) or (4)" not in row.oracle_text
    assert "/us/pl/113/67/dA/tIV/s403/b" in row.op_id

    row_1413a = {item.section_key: item for item in report.rows}["10:1413a"]
    assert row_1413a.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_RETAINED_SOURCE_TEXT_PATCH_RULE_ID
    assert row_1413a.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "with adjustment under paragraph (2) of section 1401a(b)" in row_1413a.materialized_text
    assert "with adjustment under paragraph (2) of section 1401a(b)" not in row_1413a.oracle_text
    assert "/us/pl/113/76/dC/tX/s10001/b/1/A" in row_1413a.op_id
    assert "/us/pl/113/76/dC/tX/s10001/b/1/B" in row_1413a.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_source_patch_boundary_comma_is_oracle_projection() -> None:
    # PL 113-291 §1071(c)(5)(A) supplies the source replacement ending at
    # ``(50 U.S.C. 3024)``.  The enacted text retains the following comma while
    # OLRC removes exactly that boundary comma and re-renders quotes.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:429"]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_PUNCTUATION_AFTER_SOURCE_PATCH_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "(50 U.S.C. 3024), and transfers" in row.materialized_text
    assert "(50 U.S.C. 3024) and transfers" in row.oracle_text
    assert "/us/pl/113/291/dA/tX/stG/s1071/c/5/A" in row.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_8744_nested_relative_sibling_scope_replays() -> None:
    # PL 113-66 §562(b) carries the Air Force target as ``Section 8744 of such
    # title`` on a sibling subsection. Its nested leaves name paragraph/subsection
    # operands but omit the section; the typed sibling-title scope must thread the
    # section through that parent so the 3→5 and 2→3 changes are not lost.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:8744"]
    assert row.row_status == USDryRunRowStatus.AGREE
    assert row.disposition == ""
    assert "within five years after the date of the act" in row.materialized_text
    assert "within three years after the distinguished service" in row.materialized_text
    assert "/us/pl/113/66/dA/tV/stG/s562/b/1/A" in row.op_id
    assert "/us/pl/113/66/dA/tV/stG/s562/b/2" in row.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_533_explicit_subunit_list_replays_each_named_scope() -> None:
    # PL 113-66 §502(1) owns two distinct phrase edits: ``subsection (a)(2)``
    # and ``subsection (c)``.  The source-faithful materialization therefore
    # contains both ``subsection (b) or (g)`` changes and now reaches exact
    # agreement with the annual edition.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:533"]
    assert row.row_status == USDryRunRowStatus.AGREE
    assert row.disposition == ""
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert row.materialized_text.count("subsection (b) or (g)") == 2
    assert "/us/pl/113/66/dA/tV/stA/s502/1#t0" in row.op_id
    assert "/us/pl/113/66/dA/tV/stA/s502/1#t1" in row.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_1044e_section_insert_preserves_all_subsections() -> None:
    """PL 113-66 §1716's new §1044e remains addressable through later edits.

    The quoted section contains (a)--(h), including prose references such as
    ``subsection (a)(2)``.  The typed synthetic seed must keep those references
    inside their parent and must not let the later subsection-(a) replacement
    erase (b)--(h).  PL 113-291's subsection-(f) each-place patch also reaches
    the nested paragraph occurrence.  The remaining quote/spacing difference is
    the known OLRC editorial projection, not a replay mutation.
    """
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:1044e"]
    assert row.row_status == USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert all(f"({label})" in row.materialized_text for label in "abcdefgh")
    assert row.materialized_text.count(
        "eligible for military legal assistance under section 1044"
    ) == 1
    assert row.materialized_text.count("described in subsection (a)(2)") == 2
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "/us/pl/113/66/dA/tXVII/stB/s1716/a/1" in row.op_id
    assert "/us/pl/113/291/dA/tV/stD/s533/a" in row.op_id
    assert "/us/pl/113/291/dA/tV/stD/s533/b" in row.op_id


def test_parent_qualified_plural_target_list_lowers_only_named_children() -> None:
    """A parent-qualified paragraph list must retain both typed path levels."""
    body = (
        '<section identifier="/us/pl/114/92/dA/tII/stB/s215">'
        '<chapeau><ref href="/us/usc/t10/s2365">Section 2365 of title 10, '
        'United States Code</ref>, <amendingAction type="amend">is amended'
        '</amendingAction>.</chapeau>'
        '<paragraph identifier="/us/pl/114/92/dA/tII/stB/s215/1">'
        '<num>(1) </num><content>in paragraphs (1) and (2) of subsection (b), '
        'by <amendingAction type="insert">inserting</amendingAction> '
        '&quot;<quotedText>and private sector persons</quotedText>&quot; after '
        '&quot;<quotedText>foreign nations</quotedText>&quot; both places it appears;'
        '</content></paragraph></section>'
    )
    xml = (
        '<lawDoc xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        '<congress>114</congress><docNumber>92</docNumber>'
        '<approvedDate>2015-11-25</approvedDate></meta><main>'
        f"{body}</main></lawDoc>"
    ).encode()

    lowered = lower_plaw_amendatory(
        xml, statute_id="PL 114-92", enacted="2015-11-25", proof_title="10"
    )
    instruction = lowered.instructions[0]
    operations = tuple(
        operation
        for operation in (instruction.operation, *instruction.extra_operations)
        if operation is not None
    )
    assert [operation.target.path for operation in operations] == [
        (
            ("title", "10"),
            ("section", "2365"),
            ("subsection", "b"),
            ("paragraph", "1"),
        ),
        (
            ("title", "10"),
            ("section", "2365"),
            ("subsection", "b"),
            ("paragraph", "2"),
        ),
    ]
    assert all(
        operation.text_patch is not None
        and operation.text_patch.selector.occurrence == 0
        and RULE_EXPLICIT_SUBUNIT_TARGET_LIST in operation.provenance_tags
        for operation in operations
    )
    assert instruction.finding is None


def test_parent_qualified_plural_target_list_rejects_section_parent() -> None:
    """An unsupported section parent remains a typed residual, not a list match."""
    assert (
        _parse_explicit_subunit_target_list(
            "in paragraphs (1) and (2) of section 2365, by inserting X"
        )
        is None
    )


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="USC 2014/2016 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2365_parent_qualified_plural_scope_replays_only_named_paragraphs() -> None:
    """PL 114-92 §215 must patch only paragraphs (b)(1) and (b)(2)."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2014, after_year=2016
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:2365"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.disposition == ""
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert row.materialized_text.count(
        "foreign nations and private sector persons"
    ) == 2
    assert row.materialized_text.count("foreign nations") == 3
    assert "/us/pl/114/92/dA/tII/stB/s215/1#t0" in row.op_id
    assert "/us/pl/114/92/dA/tII/stB/s215/1#t1" in row.op_id

    embedded = {item.section_key: item for item in report.rows}["10:1505"]
    assert embedded.row_status is USDryRunRowStatus.AGREE
    assert embedded.disposition == ""
    assert embedded.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert "/us/pl/114/328/dA/tIX/stF/s953/b#t0" in embedded.op_id
    assert "/us/pl/114/328/dA/tIX/stF/s953/b#t1" in embedded.op_id
    assert "/us/pl/114/328/dA/tIX/stF/s953/b#t2" in embedded.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2484_named_subsection_replace_preserves_section_body() -> None:
    """PL 113-291 §631 replaces §2484(f), not the enclosing section.

    The flat USLM section starts with a ``SEC. 631`` catchline before the
    operative content.  Target refinement must read the typed content carrier;
    otherwise the replacement leaves only the new (f) body and silently deletes
    subsections (a)--(e).  Curly-quote/spacing projection remains editorial.
    """
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:2484"]
    assert row.row_status == USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert "(a) In General" in row.materialized_text
    assert "(b) Authorized Commissary Merchandise Categories" in row.materialized_text
    assert "(f) Procurement of Commercial Items Using Procedures" in row.materialized_text
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "/us/pl/113/291/dA/tVI/stD/s631" in row.op_id
    assert not any(
        "/us/pl/113/291/dA/tVI/stD/s631" in refusal.op_id
        for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2020, 2022), 10),
    reason="USC 2020/2022 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2925_parent_replace_consumes_renumbered_tail() -> None:
    """PL 117-81's (8)->(10) tail is inside PL 117-263's later §2925(a) replace."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2020, after_year=2022
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2020,
            after_year=2022,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:2925"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert "(10) At the discretion of the Secretary of Defense" not in row.materialized_text
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "/us/pl/117/81/dA/tIII/stB/s311/i/1/A" in row.op_id
    assert "/us/pl/117/263/dA/tIII/stB/s314/b/1/B#r0" in row.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2229_nested_paragraph_patch_uses_typed_replacement_payload() -> None:
    # PL 113-66 §321 replaces subsection (a) of §2229 with typed paragraphs;
    # PL 113-291 §322 then patches paragraph (1).  The replacement payload's
    # paragraph (2) cites paragraph (1), so a flattened marker scan would index
    # that prose reference as the target and refuse §322.  The source-owned typed
    # descendants keep the follow-on patch scoped to paragraph (1).
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
        pl113291 = read_plaw(archive, 113, 291)
    finally:
        archive.close()

    assert pl113291 is not None
    lowered = lower_plaw_amendatory(
        pl113291,
        statute_id="PL 113-291",
        enacted="2014-12-19",
        proof_title="10",
    )
    patch_instruction = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/s322")
    )
    assert patch_instruction.operation is not None
    assert patch_instruction.operation.target == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2229"),
            ("subsection", "a"),
            ("paragraph", "1"),
        )
    )
    row = {item.section_key: item for item in report.rows}["10:2229"]
    assert row.row_status == USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert "support for crisis response elements" in row.materialized_text
    assert "service requirements, support for crisis response elements, and" in row.materialized_text
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "/us/pl/113/291/dA/tIII/stC/s322" in row.op_id
    assert not any(
        "/us/pl/113/291/dA/tIII/stC/s322" in refusal.op_id
        for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="canonical USC 2014/2016 Title 10 editions not present in the archive",
)
def test_real_title10_14502_sentence_parent_scope_preserves_original_anchor() -> None:
    """PL 114-92 §512(2) stays in paragraph (3) after a sibling inserts an anchor."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={"PL 114-92": plaw_locator(114, 92)},
        )
        pl11492 = read_plaw_locator(archive, plaw_locator(114, 92))
    finally:
        archive.close()

    assert pl11492 is not None
    lowered = lower_plaw_amendatory(
        pl11492,
        statute_id="PL 114-92",
        enacted="2015-11-25",
        proof_title="10",
    )
    sentence_ops = {
        instruction.instruction_id: instruction.operation
        for instruction in lowered.instructions
        if "/s512/2/" in instruction.instruction_id
    }
    expected_target = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "14502"),
            ("subsection", "b"),
            ("paragraph", "3"),
        )
    )
    assert sentence_ops
    typed_sentence_ops = tuple(
        operation for operation in sentence_ops.values() if operation is not None
    )
    assert len(typed_sentence_ops) == len(sentence_ops)
    assert all(operation.target == expected_target for operation in typed_sentence_ops)
    assert all(
        RULE_SENTENCE_PARENT_SCOPE in operation.provenance_tags
        for operation in typed_sentence_ops
    )

    row = {item.section_key: item for item in report.rows}["10:14502"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert row.materialized_text == row.oracle_text
    recoveries = [
        recovery
        for recovery in report.text_anchor_recoveries
        if recovery.op_id.endswith("/s512/2/B")
    ]
    assert len(recoveries) == 1
    assert recoveries[0].reason_code == "sentence_parent_original_occurrence"


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="USC 2014/2016 Title 10 editions not present in the canonical archive",
)
def test_real_title10_115_explicit_roman_scope_replays_in_named_paragraph() -> None:
    """PL 114-328 §416(2) changes only §115(i)(7)'s 502(f)(1) citation."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )
    from lawvm.us_federal.amendatory import RULE_ROMAN_SUBUNIT_EXPLICIT_SCOPE

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={"PL 114-328": plaw_locator(114, 328)},
        )
        plaw = read_plaw_locator(archive, plaw_locator(114, 328))
    finally:
        archive.close()

    assert plaw is not None
    lowered = lower_plaw_amendatory(
        plaw,
        statute_id="PL 114-328",
        enacted="2016-12-23",
        proof_title="10",
    )
    instruction = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/s416/2")
    )
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "115"),
            ("subsection", "i"),
            ("paragraph", "7"),
        )
    )
    assert instruction.operation is not None
    assert instruction.operation.target == expected
    assert RULE_ROMAN_SUBUNIT_EXPLICIT_SCOPE in instruction.operation.provenance_tags

    row = {item.section_key: item for item in report.rows}["10:115"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert row.materialized_text == row.oracle_text


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="canonical USC 2014/2016 Title 10 editions not present in the archive",
)
def test_real_title10_2194_each_place_patch_consumes_renumbered_descendants() -> None:
    """PL 114-92 §213's ``both places`` patch follows paragraph redesignations."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={
                "PL 114-92": plaw_locator(114, 92),
                "PL 114-95": plaw_locator(114, 95),
            },
        )
        plaw = read_plaw_locator(archive, plaw_locator(114, 92))
    finally:
        archive.close()

    assert plaw is not None
    lowered = lower_plaw_amendatory(
        plaw,
        statute_id="PL 114-92",
        enacted="2015-11-25",
        proof_title="10",
    )
    instruction = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/s213/2/C")
    )
    assert instruction.operation is not None
    assert instruction.operation.target == LegalAddress(
        path=(("title", "10"), ("section", "2194"), ("subsection", "b"))
    )
    assert instruction.operation.text_patch is not None
    assert instruction.operation.text_patch.selector.occurrence == -1

    row = {item.section_key: item for item in report.rows}["10:2194"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert row.materialized_text == row.oracle_text
    assert row.materialized_text.count(
        "projects, including research and technology transfer or transition projects"
    ) == 2
    assert "research projects" not in row.materialized_text
    assert "/us/pl/114/92/dA/tII/stB/s213/2/C" in row.op_id
    assert not any(
        "/us/pl/114/92/dA/tII/stB/s213/2/C" in refusal.op_id
        for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="canonical USC 2014/2016 Title 10 editions not present in the archive",
)
def test_real_title10_2373_prior_sibling_scope_beats_chapter_heading_target() -> None:
    """PL 114-92 §814(b) inherits §2373 beneath a chapter-only heading/ref."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={"PL 114-92": plaw_locator(114, 92)},
        )
        plaw = read_plaw_locator(archive, plaw_locator(114, 92))
    finally:
        archive.close()

    assert plaw is not None
    lowered = lower_plaw_amendatory(
        plaw,
        statute_id="PL 114-92",
        enacted="2015-11-25",
        proof_title="10",
    )
    instruction = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/s814/b")
    )
    expected = LegalAddress(
        path=(("title", "10"), ("section", "2373"), ("subsection", "b"))
    )
    assert instruction.target_address == expected
    assert instruction.operation is not None
    assert instruction.operation.target == expected
    assert RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING in instruction.operation.provenance_tags
    assert instruction.finding is not None
    assert instruction.finding.rule_id == RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING

    row = {item.section_key: item for item in report.rows}["10:2373"]
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.materialized_text.replace(" ", "") == row.oracle_text.replace(" ", "")
    assert "/us/pl/114/92/dA/tVIII/stB/s814/b" in row.op_id
    assert not any(
        "/us/pl/114/92/dA/tVIII/stB/s814/b" in refusal.op_id
        for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="canonical USC 2014/2016 Title 10 editions not present in the archive",
)
def test_real_title10_2377_redesignate_then_destination_strike_insert_replays() -> None:
    """PL 114-328 §871(1) patches subsection (e) after renumbering (d)→(e)."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={
                "PL 114-92": plaw_locator(114, 92),
                "PL 114-328": plaw_locator(114, 328),
            },
        )
        plaw = read_plaw_locator(archive, plaw_locator(114, 328))
    finally:
        archive.close()

    assert plaw is not None
    lowered = lower_plaw_amendatory(
        plaw,
        statute_id="PL 114-328",
        enacted="2016-12-23",
        proof_title="10",
    )
    instruction = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/s871/1")
    )
    ops = tuple(
        operation
        for operation in (instruction.operation, *instruction.extra_operations)
        if operation is not None
    )
    assert instruction.witness_rule_id == RULE_REDESIGNATE_STRIKE_INSERT_COMPOUND
    assert instruction.finding is not None
    assert instruction.finding.rule_id == RULE_REDESIGNATE_STRIKE_INSERT_COMPOUND
    assert [operation.action for operation in ops] == [
        StructuralAction.RENUMBER,
        StructuralAction.TEXT_PATCH,
    ]
    assert str(ops[0].target) == "title:10/section:2377/subsection:d"
    assert str(ops[0].destination) == "title:10/section:2377/subsection:e"
    assert str(ops[1].target) == "title:10/section:2377/subsection:e"
    assert ops[1].text_patch is not None
    assert ops[1].text_patch.replacement == "subsections (c) and (d)"
    assert len({operation.group_id for operation in ops}) == 1

    row = {item.section_key: item for item in report.rows}["10:2377"]
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "/us/pl/114/328/dA/tVIII/stF/s871/1#patch" in row.op_id
    assert not any(
        "/us/pl/114/328/dA/tVIII/stF/s871/1" in refusal.op_id
        for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="canonical USC 2014/2016 Title 10 editions not present in the archive",
)
def test_real_title10_2688_redesignate_such_subparagraph_replays() -> None:
    """PL 114-92 §2813 relabels B/D before patching their new A/B destinations."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, plaw_locator

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={"PL 114-92": plaw_locator(114, 92)},
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:2688"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.disposition == ""
    assert "/us/pl/114/92/dB/tXXVIII/stB/s2813/2/B#patch" in row.op_id
    assert "/us/pl/114/92/dB/tXXVIII/stB/s2813/2/C#patch" in row.op_id
    assert not any("/us/pl/114/92/dB/tXXVIII/stB/s2813" in refusal.op_id for refusal in report.refusals)


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="canonical USC 2014/2016 Title 10 editions not present in the archive",
)
def test_real_title10_2313a_subsection_effective_date_defers_overlay() -> None:
    """PL 114-328 §824(d)(2) defers its subsection-local amendments to 2018."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={
                "PL 114-92": plaw_locator(114, 92),
                "PL 114-328": plaw_locator(114, 328),
            },
        )
        plaw = read_plaw_locator(archive, plaw_locator(114, 328))
    finally:
        archive.close()

    assert plaw is not None
    lowered = lower_plaw_amendatory(
        plaw,
        statute_id="PL 114-328",
        proof_title="10",
    )
    scoped_ops = tuple(
        operation
        for instruction in lowered.instructions
        if "/s824/d/1/" in instruction.instruction_id
        for operation in (instruction.operation, *instruction.extra_operations)
        if operation is not None
    )
    assert len(scoped_ops) == 3
    assert all(operation.source is not None for operation in scoped_ops)
    assert all(operation.source.effective == "2018-10-01" for operation in scoped_ops if operation.source)
    assert all(
        RULE_SIBLING_SUBSECTION_EFFECTIVE_SCOPE in operation.provenance_tags
        for operation in scoped_ops
    )

    row = {item.section_key: item for item in report.rows}["10:2313a"]
    assert row.disposition == DISPOSITION_DEFERRED_OP
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert "/us/pl/114/328/dA/tVIII/stC/s824/d/1" not in row.op_id
    refusals = [
        refusal
        for refusal in report.refusals
        if "/us/pl/114/328/dA/tVIII/stC/s824/d/1/" in refusal.op_id
    ]
    assert len(refusals) == 3
    assert all(
        refusal.rule_id == US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID
        for refusal in refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="canonical USC 2014/2016 Title 10 editions not present in the archive",
)
def test_real_title10_1099_application_beginning_scope_defers_overlay() -> None:
    """PL 114-328 §701(k) defers the §1099/TRICARE amendments to 2018."""
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )

    archive = open_us_federal_farchive(readonly=True)
    try:
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators={"PL 114-328": plaw_locator(114, 328)},
        )
        plaw = read_plaw_locator(archive, plaw_locator(114, 328))
    finally:
        archive.close()

    assert plaw is not None
    lowered = lower_plaw_amendatory(
        plaw,
        statute_id="PL 114-328",
        proof_title="10",
    )
    scoped_ops = tuple(
        operation
        for instruction in lowered.instructions
        if "/s701/" in instruction.instruction_id
        for operation in (instruction.operation, *instruction.extra_operations)
        if operation is not None
    )
    assert scoped_ops
    assert all(operation.source is not None for operation in scoped_ops)
    assert all(operation.source.effective == "2018-01-01" for operation in scoped_ops if operation.source)
    assert all(
        RULE_APPLICATION_BEGINNING_SCOPE in operation.provenance_tags
        for operation in scoped_ops
    )
    assert "10:1099" in report.deferred_op_section_keys()
    refusals = [
        refusal
        for refusal in report.refusals
        if "/s701/d/1" in refusal.op_id or "/s701/j/1/E" in refusal.op_id
    ]
    assert len(refusals) >= 2
    assert all(
        refusal.rule_id == US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID
        for refusal in refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_1553_relative_section_and_second_occurrence_replay() -> None:
    # PL 113-291 §521(b)(1) says to strike the phrase in the second place it
    # appears; §521(b)(2) then says ``Such section`` and therefore remains on
    # §1553, not the preceding §1552 branch.  Both source-owned facts must reach
    # replay: the first phrase stays unchanged, the second changes, and the new
    # subsection (e) is appended to §1553.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
        pl113291 = read_plaw(archive, 113, 291)
    finally:
        archive.close()

    assert pl113291 is not None
    lowered = lower_plaw_amendatory(
        pl113291,
        statute_id="PL 113-291",
        enacted="2014-12-19",
        proof_title="10",
    )
    b1 = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/s521/b/1")
    )
    b2 = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/s521/b/2")
    )
    expected = LegalAddress(path=(("title", "10"), ("section", "1553")))
    assert b1.target_address == expected
    assert b2.target_address == expected
    assert b1.operation is not None and b1.operation.text_patch is not None
    assert b1.operation.text_patch.selector.occurrence == 1
    assert RULE_EXPLICIT_TEXT_OCCURRENCE in b1.operation.provenance_tags
    assert b2.operation is not None and b2.operation.target == expected

    row = {item.section_key: item for item in report.rows}["10:1553"]
    assert row.row_status == USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert "diagnosed by a physician, clinical psychologist, or psychiatrist" in row.materialized_text
    assert "shall include a member who is a clinical psychologist or psychiatrist, or a physician" in row.materialized_text
    assert "(e) In the case of a former member" in row.materialized_text
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "/us/pl/113/291/dA/tV/stC/s521/b/1" in row.op_id
    assert "/us/pl/113/291/dA/tV/stC/s521/b/2" in row.op_id
    assert not any(
        "/us/pl/113/291/dA/tV/stC/s521/b/2" in refusal.op_id
        for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2872a_through_tail_payload_does_not_retain_old_tail() -> None:
    # PL 113-66 §2804(1) replaces paragraph (c)(2) through the quoted
    # ``was paid.`` anchor with a typed quotedContent block.  The payload form
    # must use the same bounded through-tail dispatcher as the all-quoted form;
    # otherwise the old ``credited ... was paid`` tail survives in addition to
    # the enacted replacement.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:2872a"]
    assert row.row_status == USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert "under subsection (a). (3) Amounts credited under paragraph (2)" in row.materialized_text
    assert "under subsection (a). credited to the appropriation" not in row.materialized_text
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "/us/pl/113/66/dB/tXXVIII/stA/s2804/1" in row.op_id
    assert "/us/pl/113/66/dB/tXXVIII/stA/s2804/2" in row.op_id
    assert not any(
        "/us/pl/113/66/dB/tXXVIII/stA/s2804/1" in refusal.op_id
        for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2364_cross_kind_redesignation_with_lineage_layout_tail_replays() -> None:
    # PL 113-291 §213(2)(C) redesignates subparagraphs (A)/(B) as paragraphs
    # (1)/(2).  The enacted sentence appends the presentation-only clause
    # ``and moving such paragraphs, as so redesignated, 2 ems to the left``;
    # that lineage marker must be stripped by the formatting-tail recognizer,
    # while the two typed RENUMBER operations remain source-authorized.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
        pl113291 = read_plaw(archive, 113, 291)
    finally:
        archive.close()

    assert pl113291 is not None
    lowered = lower_plaw_amendatory(
        pl113291,
        statute_id="PL 113-291",
        enacted="2014-12-19",
        proof_title="10",
    )
    instruction = next(
        item
        for item in lowered.instructions
        if item.instruction_id.endswith("/s213/2/C")
    )
    assert instruction.operation is not None
    assert instruction.finding is None
    ops = (instruction.operation, *instruction.extra_operations)
    assert [
        (str(op.target), str(op.destination))
        for op in ops
    ] == [
        (
            "title:10/section:2364/subsection:c/subparagraph:A",
            "title:10/section:2364/subsection:c/paragraph:1",
        ),
        (
            "title:10/section:2364/subsection:c/subparagraph:B",
            "title:10/section:2364/subsection:c/paragraph:2",
        ),
    ]

    row = {item.section_key: item for item in report.rows}["10:2364"]
    assert row.row_status == USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert "— (1) basic research; or (2) applied research" in row.materialized_text
    assert "— (A) basic research; or (B) applied research" not in row.materialized_text
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "/us/pl/113/291/dA/tII/stB/s213/2/C" in row.op_id
    assert not any(
        "/us/pl/113/291/dA/tII/stB/s213/2/C" in refusal.op_id
        for refusal in report.refusals
    )

    note_instruction = next(
        item
        for item in lowered.instructions
        if item.instruction_id.endswith("/s538")
    )
    assert note_instruction.operation is None
    assert note_instruction.target_address is None
    assert note_instruction.finding is not None
    assert note_instruction.finding.rule_id == NAMED_ACT_TARGET_UNRESOLVED_FINDING_RULE_ID
    assert "classification row was not used" in note_instruction.finding.message
    assert "10:854" not in {item.section_key for item in report.rows}


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_849_article_citation_keeps_subsection_scope() -> None:
    """PL 113-291 §532's article parenthetical does not widen §849(a)."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:849"]
    assert row.row_status == USDryRunRowStatus.AGREE
    assert row.disposition == ""
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert "(a)(1) At any time after charges" in row.materialized_text
    assert "(3) If a deposition is to be taken" in row.materialized_text
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "/us/pl/113/291/dA/tV/stD/s532" in row.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_691_range_strike_insert_preserves_subsection_lead_in() -> None:
    # PL 113-66 §402 and PL 113-291 §402 each strike only paragraphs (1)--(4)
    # of §691(b).  The lead-in sentence in subsection (b) is outside that range
    # and must survive both child-level replacements.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:691"]
    assert row.row_status == USDryRunRowStatus.AGREE
    assert row.disposition == ""
    assert "Unless otherwise provided by law" in row.materialized_text
    assert "(1) For the Army, 490,000." in row.materialized_text
    assert "(4) For the Air Force, 310,900." in row.materialized_text
    assert "/us/pl/113/66/dA/tIV/stA/s402/a#p0" in row.op_id
    assert "/us/pl/113/291/dA/tIV/stA/s402#p0" in row.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_9362_list_strike_insert_preserves_untouched_subsections() -> None:
    # PL 113-291 §554 strikes only subsections (e)--(g), then supplies new
    # subsections (e)--(i).  The typed child list must retain existing (a)--(d)
    # and anchor the new (h)/(i) siblings after the replaced (g), rather than
    # replacing the whole §9362 body with the quoted block.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:9362"]
    assert row.row_status == USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    for label in "abcdefghi":
        assert f"({label})" in row.materialized_text
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "/us/pl/113/291/dA/tV/stE/s554#r0" in row.op_id
    assert "/us/pl/113/291/dA/tV/stE/s554#i4" in row.op_id
    assert not any(
        "/us/pl/113/291/dA/tV/stE/s554" in refusal.op_id
        for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_1501_named_subsection_scope_preserves_other_subsections() -> None:
    # PL 113-291 §916(a) amends only subsection (a) of §1501.  The source
    # citation names the enclosing section, so a section-wide REPLACE would
    # silently delete the surviving (b)–(f) text.  The typed explicit-scope
    # refinement keeps the source-owned subsection target; the remaining
    # smart-quote wrapper is an OLRC projection residual, not replay authority.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
        pl113291 = read_plaw(archive, 113, 291)
    finally:
        archive.close()

    assert pl113291 is not None
    lowered = lower_plaw_amendatory(
        pl113291,
        statute_id="PL 113-291",
        enacted="2014-12-19",
        proof_title="10",
    )
    instruction = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/s916/a")
    )
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "1501"),
            ("subsection", "a"),
        )
    )
    assert instruction.target_address == expected
    assert instruction.operation is not None
    assert instruction.operation.target == expected
    assert instruction.operation.action is StructuralAction.REPLACE
    assert RULE_EXPLICIT_SUBUNIT_SCOPE in instruction.operation.provenance_tags

    row = {item.section_key: item for item in report.rows}["10:1501"]
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert len(row.materialized_text) > 6000
    for label in ("(b) Uniform DoD Procedures", "(c)", "(d) Primary Next of Kin", "(e) Termination", "(f) Secretary Concerned"):
        assert label in row.materialized_text
    assert "/us/pl/113/291/dA/tIX/stB/s916/a" in row.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_14701_nested_paragraph_amendments_stay_inside_paragraph_one() -> None:
    # PL 113-291 §511's parent chapeau explicitly scopes subsection (a)(1),
    # while its three child edits omit the target.  A section-level fallback
    # appends new subparagraphs (B)/(C) after unrelated paragraphs (2)--(7),
    # and leaves the preceding replacement as ``(1) (A)``.  Threading the typed
    # parent scope keeps all three edits in paragraph (1); the remaining quote
    # wrappers are the known OLRC projection residual.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
        pl113291 = read_plaw(archive, 113, 291)
    finally:
        archive.close()

    assert pl113291 is not None
    lowered = lower_plaw_amendatory(
        pl113291,
        statute_id="PL 113-291",
        enacted="2014-12-19",
        proof_title="10",
    )
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "14701"),
            ("subsection", "a"),
            ("paragraph", "1"),
        )
    )
    for suffix in ("/s511/a/1", "/s511/a/2", "/s511/a/3"):
        instruction = next(
            item for item in lowered.instructions if item.instruction_id.endswith(suffix)
        )
        assert instruction.target_address == expected
        assert instruction.operation is not None
        assert instruction.operation.target == expected
        assert RULE_EXPLICIT_SUBUNIT_SCOPE in instruction.operation.provenance_tags

    row = {item.section_key: item for item in report.rows}["10:14701"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    text = row.materialized_text
    assert text.index("(B) A reserve officer covered") < text.index(
        "(2) A reserve officer"
    )
    assert text.index("(C) The consideration") < text.index("(2) A reserve officer")
    assert text.index("(b) Continuation of Health Professions Officers") < text.index(
        "(c) Regulations"
    )
    assert "/us/pl/113/291/dA/tV/stB/s511/a/3" in row.op_id
    assert not any(
        "/us/pl/113/291/dA/tV/stB/s511" in refusal.op_id
        for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_437_bare_insert_preserves_through_tail_replacement() -> None:
    # PL 113-66 §921(c)(2)(A) types only ``striking`` and spells the replacement
    # connector as the bare infinitive ``and insert``.  The classifier must keep
    # this in the bounded strike-insert family; pure-strike routing would delete
    # the span and lose ``The Secretary`` from subsection (b).
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
        pl11366 = read_plaw(archive, 113, 66)
    finally:
        archive.close()

    assert pl11366 is not None
    lowered = lower_plaw_amendatory(
        pl11366,
        statute_id="PL 113-66",
        enacted="2013-12-26",
        proof_title="10",
    )
    instruction = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/s921/c/2/A")
    )
    assert instruction.action == "strike_insert"
    assert instruction.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_TAIL
    assert instruction.operation is not None
    patch = instruction.operation.text_patch
    assert patch is not None
    assert patch.kind is TextPatchKindEnum.REPLACE
    assert patch.replacement == "The Secretary"

    row = {item.section_key: item for item in report.rows}["10:437"]
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "(b) Current Information.—The Secretary of Defense shall ensure" in row.materialized_text


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2419_rekey_moves_old_section_before_reinsertion() -> None:
    """PL 113-66 §1611(a) vacates §2419 before inserting the new §2419."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    rows = {row.section_key: row for row in report.rows}
    new_section = rows["10:2419"]
    old_section = rows["10:2420"]
    assert new_section.before_text == ""
    assert "The Secretary of Defense shall prescribe regulations" not in (
        new_section.materialized_text
    )
    assert _norm_editorial(new_section.materialized_text) == _norm_editorial(
        new_section.oracle_text
    )
    assert old_section.row_status == USDryRunRowStatus.AGREE
    assert old_section.materialized_text == (
        "The Secretary of Defense shall prescribe regulations to carry out this chapter."
    )
    assert any(
        observation.rule_id
        == US_DRY_RUN_SECTION_RENUMBER_VACATED_DESTINATION_RULE_ID
        and observation.from_address.endswith("section:2419")
        and observation.to_address.endswith("section:2420")
        for observation in report.migration_observations
    )
    assert not any(
        "s1611/a/1/A" in refusal.op_id for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2413_2414_nested_relative_scopes_and_lists_replay() -> None:
    """PL 113-66 §1611/§1612 keeps nested relative scopes and paragraph lists.

    The ``of such title`` chapeaux in §1611 are nested under an earlier explicit
    Title 10 sibling.  §1612 then names paragraphs (1) and (4) together; both
    typed targets must land before the section-level comparison is made.
    """
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    rows = {row.section_key: row for row in report.rows}
    section_2413 = rows["10:2413"]
    assert section_2413.disposition == DISPOSITION_ORACLE_SUSPECT
    assert _norm_editorial(
        section_2413.materialized_text
    ) == _norm_editorial(section_2413.oracle_text)
    assert "not more than one-half" not in section_2413.materialized_text
    assert section_2413.materialized_text.count("65 percent") == 2
    assert "75 percent" in section_2413.materialized_text
    assert "/s1611/c/1/A" in section_2413.op_id
    assert "/s1611/c/2" in section_2413.op_id

    section_2414 = rows["10:2414"]
    assert section_2414.row_status is USDryRunRowStatus.AGREE
    assert section_2414.disposition == ""
    assert section_2414.materialized_text == section_2414.oracle_text
    assert section_2414.materialized_text.count("$750,000") == 2
    assert "$600,000" not in section_2414.materialized_text
    assert "/s1612/b/1#t0" in section_2414.op_id
    assert "/s1612/b/1#t1" in section_2414.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_949f_949m_add_at_end_subunit_scopes_replay() -> None:
    """PL 113-66 §1031 appends new text inside subsection (b), not section tails."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
        pl11366 = read_plaw(archive, 113, 66)
    finally:
        archive.close()

    assert pl11366 is not None
    lowered = lower_plaw_amendatory(
        pl11366,
        statute_id="PL 113-66",
        enacted="2013-12-26",
        proof_title="10",
    )
    for suffix, expected_target in (
        (
            "/s1031/b/2",
            LegalAddress(
                path=(("title", "10"), ("section", "949f"), ("subsection", "b"))
            ),
        ),
        (
            "/s1031/c/2",
            LegalAddress(
                path=(("title", "10"), ("section", "949m"), ("subsection", "b"))
            ),
        ),
    ):
        instruction = next(
            item for item in lowered.instructions if item.instruction_id.endswith(suffix)
        )
        assert instruction.operation is not None
        assert instruction.operation.target == expected_target
        assert RULE_EXPLICIT_SUBUNIT_SCOPE in instruction.operation.provenance_tags

    rows = {row.section_key: row for row in report.rows}
    section_949f = rows["10:949f"]
    assert section_949f.row_status is USDryRunRowStatus.AGREE
    assert section_949f.materialized_text == section_949f.oracle_text
    assert "justice. (c) Challenges Against Additional Members" in section_949f.materialized_text
    assert "/s1031/b/2" in section_949f.op_id

    section_949m = rows["10:949m"]
    assert section_949m.row_status is USDryRunRowStatus.AGREE
    assert section_949m.materialized_text == section_949m.oracle_text
    assert "vote is taken. (4) The primary members present" in section_949m.materialized_text
    assert "/s1031/c/2" in section_949m.op_id
    assert not any(
        suffix in refusal.op_id
        for suffix in ("/s1031/b/2", "/s1031/c/2")
        for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_142_conditional_subsection_repeal_is_deferred_before_effective_date() -> None:
    """PL 113-291 §901(j)(1)(B) is gated by §901(a)(1)'s later date."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:142"]
    # The 2014 edition predates the source's §901(a)(1) commencement date, so
    # the conditional subsection repeal remains a typed deferred refusal. Its
    # retained (c) text is source-faithful; only OLRC quote normalization remains.
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "(c) The Chief Information Officer takes precedence" in row.materialized_text
    assert not any(
        item.section_key == "10:142" and item.disposition == DISPOSITION_LAWVM_WRONG
        for item in report.rows
    )
    refusals = [
        refusal
        for refusal in report.refusals
        if refusal.op_id.endswith("/s901/j/1/B")
    ]
    assert len(refusals) == 1
    assert refusals[0].rule_id == US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_488_rekeys_and_reinserts_the_vacated_subsection() -> None:
    """PL 113-66 §1072(a)(2) composes a rekey with a new subsection (b)."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:488"]
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "(b) Periods Covered by Strategic Plan" in row.materialized_text
    assert "/s1072/a/2" in row.op_id
    assert not any("/s1072/a/2" in refusal.op_id for refusal in report.refusals)


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_138c_relative_section_repeal_materializes_absence() -> None:
    """PL 113-291 §901(g)(2) repeals 10 U.S.C. §138c by relative title scope."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:138c"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.materialized_text == ""
    assert row.oracle_text == ""
    assert "/s901/g/2" in row.op_id
    assert not any("/s901/g/2" in refusal.op_id for refusal in report.refusals)


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="canonical USC 2014/2016 Title 10 editions not present in the archive",
)
def test_real_title10_5022_compound_run_in_child_repeal_materializes_in_agreement() -> None:
    """PL 114-328 §502(u) keeps the omitted parent scope source-auditable.

    The source first strikes the run-in ``(1)`` marker at section scope, then
    strikes paragraph ``(2)`` without repeating subsection ``(a)``.  The typed
    before-edition tree proves that the earliest run-in paragraph is ``(a)(1)``
    and that its ``(2)`` sibling is unique; the dry-run may therefore recover
    exactly ``subsection:a/paragraph:2`` while preserving the original bare
    target and recovery witness.
    """
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2014, after_year=2016
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:5022"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.materialized_text == row.oracle_text
    assert report.effect_execution_authorization is False
    assert "(2) Unless appointed" not in row.materialized_text
    recovery = next(
        item
        for item in report.target_recoveries
        if item.op_id.endswith("/s502/u/2")
    )
    assert recovery.rule_id == US_DRY_RUN_RECOVERED_COMPOUND_SECTION_CHILD_SCOPE_RULE_ID
    assert recovery.target_segments == (("paragraph", "2"),)
    assert recovery.resolved_node_segments == (
        ("subsection", "a"),
        ("paragraph", "2"),
    )
    assert not any(
        refusal.op_id.endswith("/s502/u/2") for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="canonical USC 2014/2016 Title 10 editions not present in the archive",
)
def test_real_title10_2434_bare_section_repeal_materializes_absence() -> None:
    """PL 114-328 §842(c)(1) repeals §2434 by its bare section number.

    The enacted 'by striking section 2434' has no 'of title' tail, while
    the PLAW preamble supplies a unique title-10 scope. The typed lowering must
    therefore authorize exactly that section-level repeal; the 2016 USC's
    explicit Repealed node is the independent end-to-end witness.
    """
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2014, after_year=2016
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators=locators,
        )
        plaw = read_plaw(archive, 114, 328)
    finally:
        archive.close()

    assert plaw is not None
    lowered = lower_plaw_amendatory(
        plaw,
        statute_id="PL 114-328",
        enacted="2016-12-23",
        proof_title="10",
    )
    instruction = next(
        item
        for item in lowered.instructions
        if item.instruction_id.endswith("/s842/c/1")
    )
    assert instruction.operation is not None
    assert instruction.witness_rule_id == RULE_REPEAL_SECTION_NUMBER
    assert instruction.operation.action is StructuralAction.REPEAL
    assert instruction.operation.target == LegalAddress(
        path=(("title", "10"), ("section", "2434"))
    )

    row = {item.section_key: item for item in report.rows}["10:2434"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.disposition == ""
    assert row.materialized_text == ""
    assert row.oracle_text == ""
    assert "/us/pl/114/328/dA/tVIII/stD/s842/c/1" in row.op_id
    assert not any(
        "/us/pl/114/328/dA/tVIII/stD/s842/c/1" in refusal.op_id
        for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="canonical USC 2014/2016 Title 10 editions not present in the archive",
)
def test_real_title10_2674_subsection_repeal_does_not_delete_section() -> None:
    """PL 114-328 §2829E(a)(4) repeals only §2674(g), not §2674 itself."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2014, after_year=2016
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators=locators,
        )
        plaw = read_plaw(archive, 114, 328)
    finally:
        archive.close()

    assert plaw is not None
    lowered = lower_plaw_amendatory(
        plaw,
        statute_id="PL 114-328",
        enacted="2016-12-23",
        proof_title="10",
    )
    repeal = next(
        item
        for item in lowered.instructions
        if item.instruction_id.endswith("/s2829E/a/4")
    )
    expected = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2674"),
            ("subsection", "g"),
        )
    )
    assert repeal.target_address == expected
    assert repeal.operation is not None
    assert repeal.operation.target == expected
    assert repeal.operation.action is StructuralAction.REPEAL
    row = {item.section_key: item for item in report.rows}["10:2674"]
    assert row.materialized_text
    assert "Pentagon Reservation" in row.materialized_text
    assert "(g) For purposes of subsections" not in row.materialized_text
    assert "/us/pl/114/328/dB/tXXVIII/stC/s2829E/a/4" in row.op_id
    assert not any(
        "/us/pl/114/328/dB/tXXVIII/stC/s2829E/a/4" in refusal.op_id
        for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 10),
    reason="canonical USC 2014/2016 Title 10 editions not present in the archive",
)
def test_real_title10_2802_subunit_repeal_note_is_oracle_suspect() -> None:
    """PL 114-328 §2811(b) leaves an OLRC repealed-subsection stub only."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2014, after_year=2016
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2014,
            after_year=2016,
            plaw_locators=locators,
        )
        plaw = read_plaw(archive, 114, 328)
    finally:
        archive.close()

    assert plaw is not None
    lowered = lower_plaw_amendatory(
        plaw,
        statute_id="PL 114-328",
        enacted="2016-12-23",
        proof_title="10",
    )
    instruction = next(
        item
        for item in lowered.instructions
        if item.instruction_id.endswith("/s2811/b")
    )
    assert instruction.operation is not None
    assert instruction.operation.action is StructuralAction.REPEAL
    assert instruction.operation.target == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2802"),
            ("subsection", "d"),
        )
    )

    row = {item.section_key: item for item in report.rows}["10:2802"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_REPEALED_SUBUNIT_NOTE_RULE_ID
    assert "(d) Repealed." not in row.materialized_text
    assert "(d) Repealed." in row.oracle_text
    assert "/us/pl/114/328/dB/tXXVIII/stB/s2811/b" in row.op_id
    assert not any(
        "/us/pl/114/328/dB/tXXVIII/stB/s2811/b" in refusal.op_id
        for refusal in report.refusals
    )
    assert report.effect_execution_authorization is False


@pytest.mark.skipif(
    not _usc_editions_present((2016, 2018), 10),
    reason="canonical USC 2016/2018 Title 10 editions not present in the archive",
)
def test_real_title10_2881a_subunit_repeal_note_is_oracle_suspect() -> None:
    """PL 115-91 §1051(a)(25) leaves an OLRC repealed-subsection stub."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2016, after_year=2018
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2016,
            after_year=2018,
            plaw_locators=locators,
        )
        plaw = read_plaw(archive, 115, 91)
    finally:
        archive.close()

    assert plaw is not None
    lowered = lower_plaw_amendatory(
        plaw,
        statute_id="PL 115-91",
        enacted="2017-12-12",
        proof_title="10",
    )
    instruction = next(
        item
        for item in lowered.instructions
        if item.instruction_id.endswith("/s1051/a/25")
    )
    assert instruction.operation is not None
    assert instruction.operation.action is StructuralAction.REPEAL
    assert instruction.operation.target == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2881a"),
            ("subsection", "e"),
        )
    )

    row = {item.section_key: item for item in report.rows}["10:2881a"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_REPEALED_SUBUNIT_NOTE_RULE_ID
    assert "(e) Repealed." not in row.materialized_text
    assert "(e) Repealed." in row.oracle_text
    assert "/us/pl/115/91/dA/tX/stF/s1051/a/25" in row.op_id
    assert not any(
        "/us/pl/115/91/dA/tX/stF/s1051/a/25" in refusal.op_id
        for refusal in report.refusals
    )
    assert report.effect_execution_authorization is False


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_2695_sentence_replacement_stays_missing_source() -> None:
    """PL 113-291 §2812's first-sentence replacement is held out explicitly.

    The source also patches the second sentence.  The first instruction names a
    sentence ordinal and carries its replacement in ``<quotedContent>``; treating
    that block as a whole-subsection replacement would erase the surviving second
    sentence and turn a lowering frontier into a replay bug.
    """
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:2695"]
    assert row.disposition == DISPOSITION_MISSING_SOURCE
    assert row.rule_id == SENTENCE_STRIKE_FINDING_RULE_ID
    assert "/us/pl/113/291/dB/tXXVIII/stB/s2812/a/2" in row.op_id
    assert "/us/pl/113/291/dB/tXXVIII/stB/s2812/a/1" not in row.op_id
    assert "Amounts collected under subsection (a)" in row.materialized_text
    assert "Amounts collected by the Secretary" not in row.materialized_text
    assert "10:2695" in report.lowering_sentence_strike_sections


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_407_nested_scope_and_punctuation_strike_replay() -> None:
    """PL 113-291 §1041/§1071 stays inside §407's named child nodes."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
        pl113291 = read_plaw(archive, 113, 291)
    finally:
        archive.close()

    assert pl113291 is not None
    lowered = lower_plaw_amendatory(
        pl113291,
        statute_id="PL 113-291",
        enacted="2014-12-19",
        proof_title="10",
    )
    nested = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/s1041/b/1")
    )
    expected_target = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "407"),
            ("subsection", "e"),
            ("paragraph", "2"),
        )
    )
    assert nested.target_address == expected_target
    assert nested.operation is not None
    assert nested.operation.target == expected_target
    assert RULE_EXPLICIT_SUBUNIT_SCOPE in nested.operation.provenance_tags

    row = {item.section_key: item for item in report.rows}["10:407"]
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "small arms, and light weapons, including man-portable air-defense systems" in row.materialized_text
    assert "as applicable, (unless" not in row.materialized_text
    assert "as applicable (unless" in row.materialized_text


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_491_subsection_repeal_removes_nested_paragraphs() -> None:
    """PL 113-66 §1052(b)(1) repeals §491(c), including its child paragraphs."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:491"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.disposition == ""
    assert "Notification of Anomalies" not in row.materialized_text
    assert "In this subsection, the term “anomaly”" not in row.materialized_text
    assert (
        "(c) Reports on 2010 Nuclear Posture Review Implementation Study Decisions"
        in row.materialized_text
    )
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "/us/pl/113/66/dA/tX/stF/s1052/b/1" in row.op_id
    assert not any(
        refusal.op_id.endswith("/s1052/b/1") for refusal in report.refusals
    )


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_1482_relative_such_title_amendments_replay() -> None:
    """PL 113-66 §651(b)/(c) resolves through §651(a)(1)'s nested title witness."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
        pl11366 = read_plaw(archive, 113, 66)
    finally:
        archive.close()

    assert pl11366 is not None
    lowered = lower_plaw_amendatory(
        pl11366,
        statute_id="PL 113-66",
        enacted="2013-12-26",
        proof_title="10",
    )
    b = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/s651/b")
    )
    c = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/s651/c")
    )
    assert b.operation is not None
    assert RULE_RELATIVE_SIBLING_TITLE_SCOPE in b.operation.provenance_tags
    assert c.operation is None
    assert c.finding is not None
    assert c.finding.rule_id == SENTENCE_STRIKE_FINDING_RULE_ID
    assert c.target_address == LegalAddress(
        path=(('title', '10'), ('section', '1482'), ('subsection', 'f'))
    )

    row = {item.section_key: item for item in report.rows}["10:1482"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_MISSING_SOURCE
    assert row.rule_id == SENTENCE_STRIKE_FINDING_RULE_ID
    assert "or inurnment" in row.materialized_text
    # §651(c) is an ordinal sentence surgery held out by the lowerer; the
    # unresolved first sentence must remain source-faithful rather than being
    # replaced at subsection granularity.
    assert "all other expenses authorized to be paid under this subsection" in row.materialized_text
    assert "/us/pl/113/66/dA/tVI/stF/s651/b" in row.op_id
    assert "/us/pl/113/66/dA/tVI/stF/s651/c" not in row.op_id
    assert "10:1482" in report.lowering_sentence_strike_sections


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_7306_nested_such_section_edits_replay() -> None:
    """PL 113-66 §1022(c) inherits §7306 across child-target witnesses."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
        pl11366 = read_plaw(archive, 113, 66)
    finally:
        archive.close()

    assert pl11366 is not None
    lowered = lower_plaw_amendatory(
        pl11366,
        statute_id="PL 113-66",
        enacted="2013-12-26",
        proof_title="10",
    )
    expected_subsection = LegalAddress(
        path=(("title", "10"), ("section", "7306"), ("subsection", "c"))
    )
    for suffix in ("/s1022/c/1/A", "/s1022/c/1/B", "/s1022/c/2"):
        instruction = next(
            item for item in lowered.instructions if item.instruction_id.endswith(suffix)
        )
        assert instruction.target_address == expected_subsection
        assert instruction.operation is not None
        assert instruction.operation.target == expected_subsection
        assert RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING in instruction.operation.provenance_tags

    heading_instruction = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/s1022/e/1")
    )
    assert heading_instruction.target_address == LegalAddress(
        path=(("title", "10"), ("section", "7306"))
    )
    assert heading_instruction.operation is None
    assert heading_instruction.finding is not None
    assert heading_instruction.finding.rule_id == HEADING_REPLACE_FINDING_RULE_ID

    row = {item.section_key: item for item in report.rows}["10:7306"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert "No Cost to United States" not in row.materialized_text
    assert "No Cost to Department of Defense" in row.materialized_text
    assert "maintenance and preservation of that vessel" in row.materialized_text
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "/us/pl/113/66/dA/tX/stC/s1022/c/1/A" in row.op_id
    assert "/us/pl/113/66/dA/tX/stC/s1022/c/1/B" in row.op_id
    assert "/us/pl/113/66/dA/tX/stC/s1022/c/2" in row.op_id
    assert "/us/pl/113/66/dA/tX/stC/s1022/e/1" not in row.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_846_prefix_insert_composes_before_heading_gap() -> None:
    """PL 113-66 §1704's adjacent quote boundary must preserve the anchor.

    The first operation is serialized as ``</quotedText>”before “`` and was
    previously misclassified as add-at-end, dropping ``The trial counsel`` and
    leaving the later subsection-(b) insert after ``(c)``.  The typed phrase
    patch now composes all three source operations in order.  PL 113-291's
    heading-only change remains an explicit, strict-rejectable capability gap;
    it is carried as a heading projection rather than guessed into body text.
    """
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:846"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_MISSING_SOURCE
    assert row.rule_id == US_DRY_RUN_RESIDUAL_HEADING_NOT_SECTION_REPRESENTABLE_RULE_ID
    assert row.materialized_text.startswith(
        "(a) Opportunity To Obtain Witnesses and Other Evidence.—The counsel"
    )
    assert row.materialized_text.find("(b) Defense Counsel Interview") < row.materialized_text.find(
        "(c) Process"
    )
    assert "/us/pl/113/66/dA/tXVII/stA/s1704/1" in row.op_id
    assert "/us/pl/113/66/dA/tXVII/stA/s1704/3" in row.op_id
    heading = [
        item for item in report.heading_projections if item.section_key == "10:846"
    ]
    assert len(heading) == 1
    assert heading[0].old_text == "Defense Counsel"
    assert heading[0].new_text == "Counsel for Accused"


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_1488_before_following_heading_inserts_replay() -> None:
    """PL 113-291 §594's before/following headings stay inside §1488.

    The two source instructions carry one typed quotedText anchor and a
    quotedContent heading payload.  They previously fell into the generic
    unsupported insert receipt, so §1488 retained its old unlabelled body.
    The new relative recognizer composes both headings with the existing strike
    and append operations; the remaining quote around ``(2)`` is an editorial
    projection residual.
    """
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
        pl113291 = read_plaw(archive, 113, 291)
    finally:
        archive.close()

    assert pl113291 is not None
    lowered = lower_plaw_amendatory(
        pl113291,
        statute_id="PL 113-291",
        enacted="2014-12-19",
        proof_title="10",
    )
    for suffix, anchor, heading in (
        (
            "/s594/b/1",
            "If a cemetery",
            "(a) Removal Upon Discontinuance of Installation Cemetery.—",
        ),
        (
            "/s594/b/3",
            "With respect to",
            "(b) Removal From Temporary Interment or Abandoned Grave or Cemetery.—",
        ),
    ):
        instruction = next(
            item for item in lowered.instructions if item.instruction_id.endswith(suffix)
        )
        assert instruction.instruction_status == "accepted"
        assert instruction.witness_rule_id == RULE_INSERT_BEFORE_QUOTED_CONTENT
        assert instruction.operation is not None
        patch = instruction.operation.text_patch
        assert patch is not None
        assert patch.selector.match_text == anchor
        assert patch.replacement == heading + anchor

    row = {item.section_key: item for item in report.rows}["10:1488"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert row.materialized_text.startswith(
        "(a) Removal Upon Discontinuance of Installation Cemetery.—If a cemetery"
    )
    assert row.materialized_text.find("(b) Removal From Temporary Interment") < row.materialized_text.find(
        "(c) Removal of Remains"
    )
    assert "/us/pl/113/291/dA/tV/stI/s594/b/1" in row.op_id
    assert "/us/pl/113/291/dA/tV/stI/s594/b/3" in row.op_id


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_5942_nested_marker_spacing_is_oracle_suspect() -> None:
    """PL 113-291 §507's marker insertion is an OLRC spacing projection."""
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["10:5942"]
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)
    assert "(a) (1)" in row.materialized_text
    assert "(a)(1)" in row.oracle_text


@pytest.mark.skipif(
    not _usc_editions_present((2012, 2014), 10),
    reason="USC 2012/2014 Title 10 editions not present in the canonical archive",
)
def test_real_title10_638a_nested_such_section_scope_replays_both_subparagraphs() -> None:
    # PL 113-66 §503(a)(2) says ``Subparagraph (B) of such section`` inside the
    # same amendatory branch whose prior sibling explicitly targets §638a(b)(2).
    # The source-owned direct-sibling recovery and compact §638a(b)(2) scope keep
    # both child replacements inside their named subparagraphs.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive, read_plaw

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=10, before_year=2012, after_year=2014
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2012,
            after_year=2014,
            plaw_locators=locators,
        )
        pl11366 = read_plaw(archive, 113, 66)
    finally:
        archive.close()

    assert pl11366 is not None
    lowered = lower_plaw_amendatory(
        pl11366,
        statute_id="PL 113-66",
        enacted="2013-12-26",
        proof_title="10",
    )
    a1 = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/s503/a/1")
    )
    a2 = next(
        item for item in lowered.instructions if item.instruction_id.endswith("/s503/a/2")
    )
    expected_a1 = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "638a"),
            ("subsection", "b"),
            ("paragraph", "2"),
            ("subparagraph", "a"),
        )
    )
    expected_a2 = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "638a"),
            ("subsection", "b"),
            ("paragraph", "2"),
            ("subparagraph", "b"),
        )
    )
    assert a1.target_address == expected_a1
    assert a2.target_address == expected_a2
    assert a1.operation is not None
    assert a2.operation is not None
    assert a1.operation.target == expected_a1
    assert a2.operation.target == expected_a2
    assert RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING in a2.operation.provenance_tags
    assert a2.finding is not None
    assert a2.finding.rule_id == RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING

    row = {item.section_key: item for item in report.rows}["10:638a"]
    assert row.row_status == USDryRunRowStatus.AGREE
    assert row.disposition == ""
    assert "/us/pl/113/66/dA/tV/stA/s503/a/2" in row.op_id

    # The same 2012→2014 window carries PL 113-291 §502(b)'s paragraph
    # replacement on §638.  Its run-in source node starts ``(b)(1)`` while the
    # quoted child payload starts ``(1)(A)``; preserve the parent marker and
    # classify the remaining quote/spacing projection on the oracle side.
    row638 = {item.section_key: item for item in report.rows}["10:638"]
    assert row638.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "(b)(1)(A)" in row638.materialized_text
    assert _norm_editorial(row638.materialized_text) == _norm_editorial(row638.oracle_text)
    projections = {
        observation.target_address: observation
        for observation in report.structural_projections
    }
    projection = projections["title:10/section:638/subsection:b/paragraph:1"]
    assert projection.rule_id == US_DRY_RUN_PRESERVED_RUN_IN_PARENT_MARKER_RULE_ID
    assert projection.preserved_prefix == "(b)"


@pytest.mark.skipif(
    not _usc_editions_present((2020, 2022), 10),
    reason="USC 2020/2022 Title 10 editions not present in the canonical archive",
)
def test_real_title10_482_sequential_redesignations_follow_the_running_chain() -> None:
    # Real-corpus witness: PL 117-81 redesignates paragraph (10) of §482(b) as
    # paragraph (11), then inserts a new paragraph (10). PL 117-263 subsequently
    # redesignates that newly named paragraph (11) as paragraph (12). Resolving
    # every RENUMBER against the pristine 2020 tree left ``(11)`` in materialized
    # text and was typed lawvm_wrong; the running-node index now carries the chain.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.sources import (
        open_us_federal_farchive,
        plaw_locator,
        read_plaw_locator,
    )
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive

    archive = open_us_federal_farchive(readonly=True)
    try:
        pl11781 = read_plaw_locator(archive, plaw_locator(117, 81))
        pl117263 = read_plaw_locator(archive, plaw_locator(117, 263))
        assert pl11781 is not None
        assert pl117263 is not None
        locators = derive_window_law_locators(
            archive, title=10, before_year=2020, after_year=2022
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=10,
            before_year=2020,
            after_year=2022,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    # PL 117-81 §351(c) is the real ``Subsection (e) of such section, as
    # redesignated by subsection (b)(2)`` witness.  The source's section-level
    # href is refined by the typed singular scope; the lineage qualifier must
    # not leave a whole-section REPLACE candidate behind.
    lowered_351 = lower_plaw_amendatory(
        pl11781,
        statute_id="PL 117-81",
        enacted="2021-12-27",
        proof_title="10",
    )
    c351 = next(
        instruction
        for instruction in lowered_351.instructions
        if instruction.instruction_id.endswith("/s351/c")
    )
    assert c351.target_address == LegalAddress(
        path=(
            ("title", "10"),
            ("section", "2926"),
            ("subsection", "e"),
        )
    )
    assert c351.operation is not None
    assert c351.operation.target == c351.target_address
    assert c351.operation.action is StructuralAction.REPLACE
    assert RULE_EXPLICIT_SUBUNIT_SCOPE in c351.operation.provenance_tags

    # The same real source artifact is inspected at the lowering waist: the
    # section-level href is refined by each singular operand exactly once, while
    # the quoted ``in subparagraph (A)—`` payload in b/1 cannot hijack the prior-
    # sibling section target.
    lowered_263 = lower_plaw_amendatory(
        pl117263,
        statute_id="PL 117-263",
        enacted="2022-12-23",
        proof_title="10",
    )
    a1 = next(i for i in lowered_263.instructions if i.instruction_id.endswith("/s716/a/1"))
    a2 = next(i for i in lowered_263.instructions if i.instruction_id.endswith("/s716/a/2"))
    b1 = next(i for i in lowered_263.instructions if i.instruction_id.endswith("/s716/b/1"))
    heading_1022 = next(i for i in lowered_263.instructions if i.instruction_id.endswith("/s1022/b/1"))
    assert a1.operation is not None
    assert a2.operation is not None
    assert b1.operation is not None
    assert str(a1.operation.target) == "title:10/section:1079b/subsection:b"
    assert str(a2.operation.target) == "title:10/section:1079b/subsection:c"
    assert str(a2.operation.destination) == "title:10/section:1079b/subsection:d"
    assert str(b1.target_address) == "title:10/section:1079b"
    assert str(b1.operation.target) == "title:10/section:1079b/subsection:c"
    assert str(b1.operation.anchor) == "title:10/section:1079b/subsection:b"
    assert "subparagraph:A" not in str(b1.operation.target)
    assert b1.finding is not None
    assert b1.finding.rule_id == "us_amend_target_inherited_from_prior_sibling"
    assert heading_1022.operation is None
    assert heading_1022.instruction_status.value == "unsupported"
    assert heading_1022.finding is not None
    assert heading_1022.finding.rule_id == HEADING_INSERT_FINDING_RULE_ID

    # The paired §1022(a) body insertion remains the sole legal-state mutation.
    # The heading-only sibling must not patch the first body occurrence a second
    # time; this node-level witness prevents the old duplicated phrase from
    # returning under a later parser refactor.
    section_8026 = {item.section_key: item for item in report.rows}["10:8026"]
    assert section_8026.row_status is USDryRunRowStatus.AGREE
    phrase = "or amphibious force structure and capability"
    assert section_8026.materialized_text.count(phrase) == 1
    assert section_8026.materialized_text == section_8026.oracle_text

    # §556(a)(2) replaces the complete subsection (a) subtree after §556(a)(1)
    # grows the same node's text.  The live-span resolver must use the typed
    # ``(b)`` boundary, not the stale pre-patch length, or it leaves a duplicate
    # terminal ``that degree.`` tail behind.
    section_2168 = {item.section_key: item for item in report.rows}["10:2168"]
    assert section_2168.disposition != DISPOSITION_LAWVM_WRONG
    assert "degree.that degree." not in section_2168.materialized_text
    assert _norm_editorial(section_2168.materialized_text) == _norm_editorial(
        section_2168.oracle_text
    )

    # The 2022 annual edition carries two distinct §4094 bodies under the same
    # label (the new PL 117-263 insertion and the older transferred §2358c body).
    # The source-faithful insertion matches one candidate; retaining both source
    # candidates keeps the residual on the oracle side instead of charging a
    # last-write dictionary projection as a replay defect.
    section_4094 = {item.section_key: item for item in report.rows}["10:4094"]
    assert section_4094.row_status is USDryRunRowStatus.RESIDUAL
    assert section_4094.disposition == DISPOSITION_ORACLE_SUSPECT
    assert (
        section_4094.rule_id
        == US_DRY_RUN_RESIDUAL_ORACLE_DUPLICATE_SECTION_LABEL_RULE_ID
    )
    duplicate_4094 = [
        witness
        for witness in report.duplicate_section_witnesses
        if witness.section_key == "10:4094" and witness.edition_year == "2022"
    ]
    assert len(duplicate_4094) == 1
    assert duplicate_4094[0].candidate_count == 2

    row = {item.section_key: item for item in report.rows}["10:482"]
    assert row.row_status == USDryRunRowStatus.RESIDUAL
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert "(12) Such other information" in row.materialized_text
    assert "/us/pl/117/263/dA/tIII/stE/s353/1" in row.op_id
    # The remaining residual is the source/oracle curly-apostrophe editorial
    # difference; the structural chain itself now agrees under the projection.
    assert _norm_editorial(row.materialized_text) == _norm_editorial(row.oracle_text)

    # §2926 no longer refuses the c/whole-section candidate as an absent
    # ancestor.  Its remaining source-truncated payload is an honest
    # oracle-suspect residual, not a target-resolution failure.
    section_2926 = {item.section_key: item for item in report.rows}["10:2926"]
    assert section_2926.row_status == USDryRunRowStatus.RESIDUAL
    assert section_2926.disposition == DISPOSITION_ORACLE_SUSPECT
    assert section_2926.rule_id == US_DRY_RUN_RESIDUAL_SOURCE_TRUNCATED_PAYLOAD_RULE_ID
    assert not any(
        refusal.rule_id == US_DRY_RUN_RESIDUAL_TARGET_ANCESTOR_ABSENT_IN_SOURCE_TREE_RULE_ID
        and "s351/c" in refusal.op_id
        for refusal in report.refusals
    )

    # PL 117-81 §631 is the real run-in ``(1)(A)`` source-tree witness.  The
    # nested marker chain now locates paragraph (5), so both §631 operations
    # compose.  The remaining residual is the source-truncated quoted payload,
    # not a parser ambiguity that blocks an unrelated node.
    section_2484 = {item.section_key: item for item in report.rows}["10:2484"]
    assert section_2484.row_status == USDryRunRowStatus.RESIDUAL
    assert section_2484.disposition == DISPOSITION_ORACLE_SUSPECT
    assert section_2484.rule_id == US_DRY_RUN_RESIDUAL_SOURCE_TRUNCATED_PAYLOAD_RULE_ID
    assert "/us/pl/117/81/dA/tVI/stD/s631/1" in section_2484.op_id
    assert "/us/pl/117/81/dA/tVI/stD/s631/2" in section_2484.op_id

    # PL 117-81 §1042 is the companion source-container witness: the annual
    # edition renders (A)/(B) under a run-in paragraph, while the amendment
    # redesignates those subparagraphs directly as paragraphs (1)/(2) after
    # repealing the incumbent paragraph (2).  The parent add-at-end must not
    # rebuild the mutated subsection from prose and lose that lineage.
    section_130f = {item.section_key: item for item in report.rows}["10:130f"]
    assert section_130f.row_status == USDryRunRowStatus.AGREE
    assert section_130f.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert "(1) a lethal operation or capture operation" in section_130f.materialized_text
    assert "(2) an operation conducted by the armed forces" in section_130f.materialized_text
    assert "(3) an operation conducted by the armed forces to free" in section_130f.materialized_text
    assert {
        recovery.rule_id
        for recovery in report.target_recoveries
        if "s1042/3#p" in recovery.op_id
    } == {
        US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_INTERVENING_SOURCE_CONTAINER_RULE_ID
    }

    # Real-corpus heading-placement witnesses from PL 117-81 §716(a)(2) and
    # §215(a): §1110 receives the new subsection at the body start, while §4121 is
    # seeded from the statutory subchapter-heading payload.  The source-renumbered
    # exemption subsection remains faithful; the annual edition additionally
    # copies a phrase from the updated section catchline into that renamed
    # subsection, so the residual is an owned oracle-side projection.
    heading_insert_row = {item.section_key: item for item in report.rows}["10:1110"]
    assert heading_insert_row.row_status == USDryRunRowStatus.RESIDUAL
    assert heading_insert_row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert (
        heading_insert_row.rule_id
        == US_DRY_RUN_RESIDUAL_ORACLE_REDESIGNATED_SUBSECTION_CATCHLINE_RULE_ID
    )
    assert "/us/pl/117/81/dA/tVII/stB/s716/a/2" in heading_insert_row.op_id
    oracle_without_copied_catchline = heading_insert_row.oracle_text.replace(
        " From Anthrax Vaccine Immunization Program", "", 1
    )
    assert _norm_editorial(heading_insert_row.materialized_text) == _norm_editorial(
        oracle_without_copied_catchline
    )
    section_1079b = {item.section_key: item for item in report.rows}["10:1079b"]
    assert section_1079b.disposition == DISPOSITION_ORACLE_SUSPECT
    assert _norm_editorial(section_1079b.materialized_text) == _norm_editorial(
        section_1079b.oracle_text
    )
    migration_witnesses = [
        observation
        for observation in report.migration_observations
        if "/us/pl/117/81/dA/tVII/stB/s716/a/1#p0" in observation.op_id
    ]
    assert {observation.state for observation in migration_witnesses} == {
        "pending",
        "activated",
    }
    container_insert_row = {item.section_key: item for item in report.rows}["10:4121"]
    assert container_insert_row.row_status == USDryRunRowStatus.RESIDUAL
    assert container_insert_row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert container_insert_row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert "/us/pl/117/81/dA/tII/stB/s215/a" in container_insert_row.op_id
    assert _norm_editorial(container_insert_row.materialized_text) == _norm_editorial(
        container_insert_row.oracle_text
    )
    assert not any(
        "/us/pl/117/81/dA/tII/stB/s215/a" in refusal.op_id
        for refusal in report.refusals
    )

    # PL 117-81 §511 is the real case-normalization witness: the lowerer emits
    # lowercase subparagraph labels (j-m), while the 2020 source tree renders
    # uppercase markers (J-M).  The four redesignations must land, retain the
    # source marker style, and expose one typed recovery each rather than being
    # refused as absent targets.
    case_row = {item.section_key: item for item in report.rows}["10:2036"]
    assert case_row.row_status == USDryRunRowStatus.AGREE
    assert "(J) quantum information sciences" in case_row.materialized_text
    assert "(N) other subjects" in case_row.materialized_text
    assert "/us/pl/117/81/dA/tV/stB/s511/1#r0" in case_row.op_id
    case_recoveries = [
        recovery
        for recovery in report.target_recoveries
        if "/us/pl/117/81/dA/tV/stB/s511/1" in recovery.op_id
    ]
    assert len(case_recoveries) == 4
    assert {
        recovery.rule_id for recovery in case_recoveries
    } == {US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_CASE_NORMALIZED_LABEL_RULE_ID}

    # PL 117-81 §539C is a non-amendatory effective-date section in Part 1.  It
    # governs §533's §801 amendments, whose source date is after the 2022
    # edition's enacted-through cutoff.  The two §533 operations must therefore
    # remain visible as typed deferred refusals; applying them would falsely
    # claim a §801 change that is absent from the after-edition.
    section_801_refusals = [
        refusal
        for refusal in report.refusals
        if "/us/pl/117/81/dA/tV/stD/pt1/s533/" in refusal.op_id
    ]
    assert len(section_801_refusals) == 2
    assert {
        refusal.rule_id for refusal in section_801_refusals
    } == {US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID}
    assert {refusal.detail["effective"] for refusal in section_801_refusals} == {
        "2023-12-27"
    }
    assert "10:801" not in {item.section_key for item in report.rows}

    # PL 117-81 §621 uses the same family with a one-year period (2022-12-27),
    # which is already in force for this after-edition.  It must not remain on
    # the temporal-refusal lane merely because the source spells out ``one``.
    assert not any(
        refusal.op_id.startswith("/us/pl/117/81/dA/tVI/stC/s621/")
        and refusal.rule_id == US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID
        for refusal in report.refusals
    )

    # PL 117-81 §1702(k)(3)(A) supplies an explicit source witness for the
    # codification rekey ``section 2432`` -> ``section 4351``.  §1734 itself
    # retains the enacted old reference, while OLRC projects the rekey into the
    # 2022 edition.  This is an oracle-only cross-reference residual, not a
    # license to rewrite the source-faithful materialization.
    cross_reference_row = {item.section_key: item for item in report.rows}["10:1734"]
    assert cross_reference_row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert cross_reference_row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_CROSS_REFERENCE_REKEY_RULE_ID
    assert "section 2432" in cross_reference_row.materialized_text
    assert "section 4351" in cross_reference_row.oracle_text

    # The same window carries an occupied-destination chain in §619: source
    # paragraphs (4) and (5) are mapped to (5) and (6), respectively. The live
    # crosswalk must not overwrite the original paragraph (5), and the complete
    # chain remains source-faithful against the 2022 edition.
    occupied_row = {item.section_key: item for item in report.rows}["10:619"]
    assert occupied_row.row_status == USDryRunRowStatus.AGREE
    assert "/us/pl/117/81/dA/tV/stA/s502/2#p0" in occupied_row.op_id
    assert "/us/pl/117/81/dA/tV/stA/s502/2#p1" in occupied_row.op_id

    # PL 117-263 §553 is the real-corpus witness for explicit singular sub-unit
    # scope.  The edits must remain confined to their named sub-units: the
    # surrounding subsection/paragraph structure survives even though the rows
    # retain independent source/oracle residuals (curly-quote and apostrophe
    # editorial differences are not replay authority).
    for key, person in (("10:7448", "cadet"), ("10:8459", "midshipman"), ("10:9448", "cadet")):
        scoped_row = {item.section_key: item for item in report.rows}[key]
        assert f"with respect to a {person}" in scoped_row.materialized_text
        assert "(a) Each" in scoped_row.materialized_text
        assert "(b)(1)" in scoped_row.materialized_text
        assert "(c)" in scoped_row.materialized_text
        assert scoped_row.disposition == DISPOSITION_ORACLE_SUSPECT
        assert _norm_editorial(scoped_row.materialized_text) == _norm_editorial(
            scoped_row.oracle_text
        )

    # PL 117-263 §545(a)(3) is future/conditional at this edition cutoff, so
    # the temporal refusal must retain the new subsection's typed target rather
    # than collapsing back to the host section §1044f.  This is the replay-path
    # witness for the insert-after sibling-target elaboration.
    sibling_refusal = next(
        refusal
        for refusal in report.refusals
        if refusal.op_id.endswith("/s545/a/3")
    )
    assert sibling_refusal.target_address == (
        "title:10/section:1044f/subsection:c"
    )

    # PL 117-263 separately adds two incompatible whole-section bodies under
    # the same enacted §398 catchline.  The dry-run must preserve both source
    # candidates as typed refusals; selecting one or concatenating both would
    # make the result depend on source sequence order.
    section_398_refusals = [
        refusal
        for refusal in report.refusals
        if refusal.rule_id
        == US_DRY_RUN_REFUSED_CONFLICTING_WHOLE_SECTION_INSERTS_RULE_ID
        and refusal.target_address == "title:10/section:398"
    ]
    assert {refusal.op_id for refusal in section_398_refusals} == {
        "/us/pl/117/263/dA/tX/stF/s1052/a",
        "/us/pl/117/263/dA/tXV/stD/s1551/a",
    }
    assert "10:398" not in report.claimed_sections
    assert "10:398" not in {row.section_key for row in report.rows}


@pytest.mark.skipif(
    not _usc_editions_present((2022, 2023), 7),
    reason="USC 2022/2023 Title 7 editions not present in the canonical archive",
)
def test_real_title7_3222a_markerless_node_stays_a_typed_residual_not_a_sibling_match() -> None:
    # §3222a is an OLRC "hanging-indent" section: its (a)/(b) subsection and (1)/(2)/(3)
    # paragraph enumerators are NOT printed in the body (the structure is carried by
    # indent depth alone). An op targeting (a)(3) therefore cannot locate a clean node
    # — and we must NOT fuzzy-match onto a sibling paragraph. The section stays a typed
    # source-footing-gap residual, exactly the Prime-Directive-safe refusal.
    #
    # SHARED MID-CHAIN RESOLVER (this session): §3222a is a partial-composition chain —
    # its op1 (a clean text_patch on the (a)(3) paragraph) lands, then op2/op3 (an
    # amend-to-read + insert on (b)(1)) carry the ``target_ancestor_absent_in_source_tree``
    # source-footing signal (the (b) ancestor is elided). Historically op2's empty return
    # BROKE the loop and DISCARDED op1's legitimate composition, emptying the section. The
    # shared resolver now SKIPS op2/op3 and PRESERVES op1's composition. The residual keeps
    # its PRECISE source-footing rule id (``target_ancestor_absent``, more informative than
    # the generic mid-chain gap) and the honest ``missing_source`` disposition; the guard
    # this test exists for — no fuzzy sibling match onto a guessed node — still holds. The
    # materialized text is now op1's non-empty composition (over-retention is the §0-safe
    # wrong), not the old empty tank.
    #
    # RESIDUAL RE-TYPING (was ``subsection_target_node_not_located`` /
    # ``lawvm_wrong``): the refusal is unchanged — still a residual, still empty
    # materialization, still NO sibling match — but the residual is now typed more
    # honestly. The op's target ``(a)(3)`` has an ancestor subsection ``(a)`` that the
    # parsed before-section never renders (the enumerators are elided by the
    # hanging-indent style), so ``_source_tree_gap_rule_for_address`` diagnoses a
    # ``target_ancestor_absent_in_source_tree`` gap. That is a SOURCE-side footing gap,
    # not a lowering bug (we lowered the op correctly to (a)(3)); the disposition is
    # therefore the honest ``missing_source`` rather than ``lawvm_wrong``. The guard
    # this test exists for — no fuzzy sibling match, no wrong materialization — holds.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.sources import open_us_federal_farchive
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=7, before_year=2022, after_year=2023
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=7,
            before_year=2022,
            after_year=2023,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    rows = {row.section_key: row for row in report.rows}
    assert "7:3222a" in rows
    row = rows["7:3222a"]
    assert row.row_status == "residual"
    # The precise source-footing diagnosis is preserved through the shared mid-chain
    # resolver (the ancestor-absent signal is missing_source-typed, so its exact rule id
    # survives rather than collapsing to the generic mid-chain gap).
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TARGET_ANCESTOR_ABSENT_IN_SOURCE_TREE_RULE_ID
    assert row.disposition == DISPOSITION_MISSING_SOURCE
    # No wrong materialization: we did not splice a guessed sibling node. The composed
    # text is op1's legitimate (a)(3) text_patch, preserved by the shared resolver rather
    # than discarded to an empty tank (the unresolvable (b)(1) ops were skipped, not
    # fuzzy-matched). The section still diverges from the oracle (a genuine source gap).
    assert row.materialized_text != ""
    assert row.materialized_text != row.oracle_text


def test_committed_synthetic_fixtures_round_trip_through_source_tree() -> None:
    # Defence: the committed before/after htm parse to the expected section sets.
    from lawvm.us_federal.source_tree import parse_usc_title_document

    before = parse_usc_title_document(BEFORE_HTM, title=99, year="2023")
    after = parse_usc_title_document(AFTER_HTM, title=99, year="2024")
    assert [s.section for s in before.sections] == ["10", "20"]
    assert [s.section for s in after.sections] == ["10", "20", "30"]


def _title11_before_with_section_10() -> bytes:
    return (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b'<title>T11 before</title><!-- AUTHORITIES-USC-TITLE-ENUM:11 --></head><body><div>'
        b'<!-- expcite:TITLE 11!@!CHAPTER 1!@!Sec. 10 -->'
        b'<!-- field-start:head --><h3 class="section-head">&sect;10. Existing</h3>'
        b'<!-- field-end:head --><!-- field-start:statute -->'
        b'<p class="statutory-body">Base body.</p>'
        b'<!-- field-end:statute --></div></body></html>'
    )


def _title11_after_with_new_section_12() -> bytes:
    return (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b'<title>T11 after</title><!-- AUTHORITIES-USC-TITLE-ENUM:11 --></head><body><div>'
        b'<!-- expcite:TITLE 11!@!CHAPTER 1!@!Sec. 10 -->'
        b'<!-- field-start:head --><h3 class="section-head">&sect;10. Existing</h3>'
        b'<!-- field-end:head --><!-- field-start:statute -->'
        b'<p class="statutory-body">Base body.</p>'
        b'<!-- field-end:statute -->'
        b'<!-- expcite:TITLE 11!@!CHAPTER 1!@!Sec. 12 -->'
        b'<!-- field-start:head --><h3 class="section-head">&sect;12. New section</h3>'
        b'<!-- field-end:head --><!-- field-start:statute -->'
        b'<p class="statutory-body">(a) New body.</p>'
        b'<!-- field-end:statute --></div></body></html>'
    )


def _title11_plaw_insert_section_12() -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<uslm xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        '<congress>116</congress><docNumber>900</docNumber>'
        '<approvedDate>2024-01-01</approvedDate></meta><main>'
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/c1">Chapter 1 of title 11, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="insert">inserting</amendingAction> after section '
        '10 the following new section:<quotedContent><section><num value="12">'
        '“§ 12. </num><heading>New section</heading><content>“ (a) New body.</content>'
        '</section></quotedContent>.</content></section>'
        '</main></uslm>'
    ).encode()


def _title11_plaw_insert_section_12_flattened_catchline() -> bytes:
    """USLM transport witness with a section catchline but no typed child."""
    flat = _title11_plaw_insert_section_12().replace(
        b'after section 10 the following new section:',
        b'at the end the following new section:',
    ).replace(
        b'<quotedContent><section><num value="12">'
        b'\xe2\x80\x9c\xc2\xa7 12. </num><heading>New section</heading><content>\xe2\x80\x9c (a) New body.</content>'
        b'</section></quotedContent>',
        b'<quotedContent>\xe2\x80\x9c\xc2\xa7 12. New section\xe2\x80\x9c(a) New body.</quotedContent>',
    )
    return flat


def _title10_before_with_section_4501() -> bytes:
    return (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b'<title>T10 before</title><!-- AUTHORITIES-USC-TITLE-ENUM:10 --></head><body><div>'
        b'<!-- expcite:TITLE 10!@!CHAPTER 220!@!Sec. 4501 -->'
        b'<!-- field-start:head --><h3 class="section-head">&sect;4501. Host</h3>'
        b'<!-- field-end:head --><!-- field-start:statute -->'
        b'<p class="statutory-body">(a) (1) Existing.</p>'
        b'<!-- field-end:statute --></div></body></html>'
    )


def _title10_after_with_section_4502() -> bytes:
    return (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b'<title>T10 after</title><!-- AUTHORITIES-USC-TITLE-ENUM:10 --></head><body><div>'
        b'<!-- expcite:TITLE 10!@!CHAPTER 220!@!Sec. 4501 -->'
        b'<!-- field-start:head --><h3 class="section-head">&sect;4501. Host</h3>'
        b'<!-- field-end:head --><!-- field-start:statute -->'
        b'<p class="statutory-body">(a) (1) Existing.</p>'
        b'<!-- field-end:statute -->'
        b'<!-- expcite:TITLE 10!@!CHAPTER 220!@!Sec. 4502 -->'
        b'<!-- field-start:head --><h3 class="section-head">&sect;4502. New matter</h3>'
        b'<!-- field-end:head --><!-- field-start:statute -->'
        b'<p class="statutory-body">Text.</p>'
        b'<!-- field-end:statute --></div></body></html>'
    )


def _title10_before_with_section_2350m() -> bytes:
    return (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b'<title>T10 before</title><!-- AUTHORITIES-USC-TITLE-ENUM:10 --></head><body><div>'
        b'<!-- expcite:TITLE 10!@!CHAPTER 138!@!SUBCHAPTER II!@!Sec. 2350m -->'
        b'<!-- field-start:head --><h3 class="section-head">&sect;2350m. Existing</h3>'
        b'<!-- field-end:head --><!-- field-start:statute -->'
        b'<p class="statutory-body">Existing body.</p>'
        b'<!-- field-end:statute --></div></body></html>'
    )


def _title10_after_with_section_2350n() -> bytes:
    return (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b'<title>T10 after</title><!-- AUTHORITIES-USC-TITLE-ENUM:10 --></head><body><div>'
        b'<!-- expcite:TITLE 10!@!CHAPTER 138!@!SUBCHAPTER II!@!Sec. 2350m -->'
        b'<!-- field-start:head --><h3 class="section-head">&sect;2350m. Existing</h3>'
        b'<!-- field-end:head --><!-- field-start:statute -->'
        b'<p class="statutory-body">Existing body.</p>'
        b'<!-- field-end:statute -->'
        b'<!-- expcite:TITLE 10!@!CHAPTER 138!@!SUBCHAPTER II!@!Sec. 2350n -->'
        b'<!-- field-start:head --><h3 class="section-head">&sect;2350n. New command</h3>'
        b'<!-- field-end:head --><!-- field-start:statute -->'
        b'<p class="statutory-body">(a) Authorization.</p>'
        b'<!-- field-end:statute --></div></body></html>'
    )


def _title10_plaw_structured_section_2350n_without_period() -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<lawDoc xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        '<congress>116</congress><docNumber>900</docNumber>'
        '<approvedDate>2019-12-20</approvedDate></meta><main>'
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t10/ch138/schII">Subchapter II of chapter '
        '138 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="add">adding</amendingAction> at the end the '
        'following new section:<quotedContent><section>'
        '<num value="2350n">“§ 2350n</num><heading>New command</heading>'
        '<subsection><num value="a">“(a) </num><content>Authorization.</content>'
        '</subsection></section></quotedContent>.</content></section>'
        '</main></lawDoc>'
    ).encode()


def _title10_before_with_section_1110() -> bytes:
    return (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b'<title>T10 before</title><!-- AUTHORITIES-USC-TITLE-ENUM:10 --></head><body><div>'
        b'<!-- expcite:TITLE 10!@!CHAPTER 55!@!Sec. 1110 -->'
        b'<!-- field-start:head --><h3 class="section-head">&sect;1110. Anthrax vaccine procedures</h3>'
        b'<!-- field-end:head --><!-- field-start:statute -->'
        b'<p class="statutory-body">(b) Existing b. (c) Existing c.</p>'
        b'<!-- field-end:statute --></div></body></html>'
    )


def _title10_after_with_section_1110() -> bytes:
    return (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b'<title>T10 after</title><!-- AUTHORITIES-USC-TITLE-ENUM:10 --></head><body><div>'
        b'<!-- expcite:TITLE 10!@!CHAPTER 55!@!Sec. 1110 -->'
        b'<!-- field-start:head --><h3 class="section-head">&sect;1110. Vaccine information and anthrax procedures</h3>'
        b'<!-- field-end:head --><!-- field-start:statute -->'
        b'<p class="statutory-body">(a) New vaccine system. (b) Existing b. (c) Existing c.</p>'
        b'<!-- field-end:statute --></div></body></html>'
    )


def _title10_plaw_insert_after_section_heading() -> bytes:
    return (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<lawDoc xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        b'<congress>117</congress><docNumber>81</docNumber>'
        b'<approvedDate>2021-12-27</approvedDate></meta><main>'
        b'<section identifier="/us/pl/117/81/dA/tVII/stB/s716/a/2">'
        b'<num value="2">(2)</num><content>'
        b'<ref href="/us/usc/t10/s1110">Section 1110 of title 10, United States Code</ref>, '
        b'<amendingAction type="amend">is amended</amendingAction> by '
        b'<amendingAction type="insert">inserting</amendingAction> after the heading '
        b'the following new subsection:<quotedContent><subsection>'
        b'<num value="a">(a) </num><content>New vaccine system.</content>'
        b'</subsection></quotedContent>.</content></section></main></lawDoc>'
    )


def _title10_after_with_section_4121() -> bytes:
    return (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b'<title>T10 after</title><!-- AUTHORITIES-USC-TITLE-ENUM:10 --></head><body><div>'
        b'<!-- expcite:TITLE 10!@!CHAPTER 303!@!Sec. 4121 -->'
        b'<!-- field-start:head --><h3 class="section-head">&sect;4121. Science and technology laboratories</h3>'
        b'<!-- field-end:head --><!-- field-start:statute -->'
        b'<p class="statutory-body">(a) The Secretary may designate a laboratory.</p>'
        b'<!-- field-end:statute --></div></body></html>'
    )


def _title10_plaw_insert_after_container_heading() -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<lawDoc xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        '<congress>117</congress><docNumber>81</docNumber>'
        '<approvedDate>2021-12-27</approvedDate></meta><main>'
        '<section identifier="/us/pl/117/81/dA/tII/stB/s215/a">'
        '<num value="a">(a)</num><content>'
        '<ref href="/us/usc/t10/c303/schIII">Subchapter III of chapter 303 of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after the heading for '
        'subchapter III the following new section:<quotedContent><section>'
        '<num value="4121">§ 4121. Science and technology laboratories</num>'
        '<content>(a) The Secretary may designate a laboratory.</content>'
        '</section></quotedContent>.</content></section></main></lawDoc>'
    ).encode()


def _title11_after_with_new_section_12_and_title_strike() -> bytes:
    return (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b'<title>T11 after</title><!-- AUTHORITIES-USC-TITLE-ENUM:11 --></head><body><div>'
        b'<!-- expcite:TITLE 11!@!CHAPTER 1!@!Sec. 10 -->'
        b'<!-- field-start:head --><h3 class="section-head">&sect;10. Existing</h3>'
        b'<!-- field-end:head --><!-- field-start:statute -->'
        b'<p class="statutory-body">Base body.</p>'
        b'<!-- field-end:statute -->'
        b'<!-- expcite:TITLE 11!@!CHAPTER 1!@!Sec. 12 -->'
        b'<!-- field-start:head --><h3 class="section-head">&sect;12. New section</h3>'
        b'<!-- field-end:head --><!-- field-start:statute -->'
        b'<p class="statutory-body">(a) Same effect as section 252 for reissued patents.</p>'
        b'<!-- field-end:statute --></div></body></html>'
    )


def _title11_after_with_new_section_12_retaining_title_phrase() -> bytes:
    return (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b'<title>T11 after</title><!-- AUTHORITIES-USC-TITLE-ENUM:11 --></head><body><div>'
        b'<!-- expcite:TITLE 11!@!CHAPTER 1!@!Sec. 10 -->'
        b'<!-- field-start:head --><h3 class="section-head">&sect;10. Existing</h3>'
        b'<!-- field-end:head --><!-- field-start:statute -->'
        b'<p class="statutory-body">Base body.</p>'
        b'<!-- field-end:statute -->'
        b'<!-- expcite:TITLE 11!@!CHAPTER 1!@!Sec. 12 -->'
        b'<!-- field-start:head --><h3 class="section-head">&sect;12. New section</h3>'
        b'<!-- field-end:head --><!-- field-start:statute -->'
        b'<p class="statutory-body">(a) Same effect as section 252 of this title '
        b'for reissued patents.</p>'
        b'<!-- field-end:statute --></div></body></html>'
    )


def test_new_section_insert_after_section_materializes_in_agreement() -> None:
    # A section-level insert anchored after an existing section lowers to an INSERT
    # addressed at the new section number, and the dry-run materializes it from an
    # empty before-text (the section did not exist in the before edition).
    report = build_us_dry_run(
        before_htm=_title11_before_with_section_10(),
        after_htm=_title11_after_with_new_section_12(),
        plaw_blobs={"PL 116-900": _title11_plaw_insert_section_12()},
        title=11,
        before_year="2023",
        after_year="2024",
    )
    assert "11:12" in report.claimed_sections
    rows = {row.section_key: row for row in report.rows}
    assert "11:12" in rows
    row = rows["11:12"]
    assert row.row_status == "agree"
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert "(a) New body." in row.materialized_text
    ns = report.north_star()
    assert ns["oracle_changed_section_count"] == 1
    assert ns["sections_materialized_in_agreement"] == 1
    assert ns["coverage_fraction"] == pytest.approx(1.0)
    assert ns["missing_source_sections"] == []


def test_flattened_new_section_catchline_projects_in_full_production_path() -> None:
    """A flat ``§ 12. Heading (a)`` carrier must not leak its catchline.

    This drives the real lower -> Phase 1a seed -> section materializer path;
    the typed projection observation proves the exact body-marker cut and keeps
    the source catchline available for audit.
    """
    report = build_us_dry_run(
        before_htm=_title11_before_with_section_10(),
        after_htm=_title11_after_with_new_section_12(),
        plaw_blobs={
            "PL 116-900": _title11_plaw_insert_section_12_flattened_catchline()
        },
        title=11,
        before_year="2023",
        after_year="2024",
    )
    row = {item.section_key: item for item in report.rows}["11:12"]
    assert row.row_status == USDryRunRowStatus.AGREE
    assert row.materialized_text == "(a) New body."
    # This carrier retains its source quote boundary but has no typed child;
    # the production lowerer may consume the legacy quote projection before the
    # flattened-marker observation lane.  The invariant pinned here is the
    # section-body result, while the direct flat REPLACE witness below asserts
    # the new typed observation itself.


def test_structured_new_section_without_period_materializes_in_agreement() -> None:
    # Full production path: the lowerer uses the typed <section><num> child for
    # the punctuation-incomplete catchline, and Phase 1a seeds the absent
    # section from that same typed body carrier before materialization.
    report = build_us_dry_run(
        before_htm=_title10_before_with_section_2350m(),
        after_htm=_title10_after_with_section_2350n(),
        plaw_blobs={
            "PL 116-900": _title10_plaw_structured_section_2350n_without_period()
        },
        title=10,
        before_year="2018",
        after_year="2020",
    )
    assert "10:2350n" in report.claimed_sections
    rows = {row.section_key: row for row in report.rows}
    row = rows["10:2350n"]
    assert row.row_status == USDryRunRowStatus.AGREE
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert row.materialized_text == "(a) Authorization."
    assert report.north_star()["sections_materialized_in_agreement"] == 1


def test_real_nested_anchor_new_section_materializes_in_agreement() -> None:
    # Full production seam: the real PL 116-283 §1856(d) source lowers through
    # the nested-anchor recovery, Phase 1a seeds the absent §4502, and the section
    # INSERT materializer projects the payload catchline off the body surface.
    report = build_us_dry_run(
        before_htm=_title10_before_with_section_4501(),
        after_htm=_title10_after_with_section_4502(),
        plaw_blobs={
            "PL 116-283": (FIXTURES / "PLAW-116publ283-s1856d.xml").read_bytes()
        },
        title=10,
        before_year="2018",
        after_year="2020",
    )
    assert "10:4502" in report.claimed_sections
    rows = {row.section_key: row for row in report.rows}
    row = rows["10:4502"]
    assert row.row_status == "agree"
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert row.materialized_text == "Text."
    assert all("section:4502" not in refusal.target_address for refusal in report.refusals)
    assert report.north_star()["sections_materialized_in_agreement"] == 1


def test_section_heading_insert_prefixes_typed_subsection_in_production_path() -> None:
    # PL 117-81 §716(a)(2) / 10 U.S.C. §1110: the source places a new subsection
    # after the section heading.  The heading is outside the section-text oracle,
    # so the typed subsection must be the first body sibling, not an append to the
    # old (b)/(c) body and not a phrase-level fallback.
    report = build_us_dry_run(
        before_htm=_title10_before_with_section_1110(),
        after_htm=_title10_after_with_section_1110(),
        plaw_blobs={
            "PL 117-81": _title10_plaw_insert_after_section_heading()
        },
        title=10,
        before_year="2020",
        after_year="2022",
    )
    row = {item.section_key: item for item in report.rows}["10:1110"]
    assert row.row_status == USDryRunRowStatus.AGREE
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert row.materialized_text == "(a) New vaccine system. (b) Existing b. (c) Existing c."
    assert row.action == StructuralAction.INSERT.value
    assert not any(
        refusal.rule_id == US_DRY_RUN_REFUSED_INSERT_DESTINATION_OCCUPIED_RULE_ID
        for refusal in report.refusals
    )


def test_container_heading_insert_seeds_payload_section_without_editorial_fallback() -> None:
    # PL 117-81 §215(a): a statutory subchapter heading places a new section.  The
    # typed container anchor is retained as evidence while the §4121 catchline owns
    # the created section target, reusing the proven whole-section insert path.
    report = build_us_dry_run(
        before_htm=_title10_before_with_section_4501(),
        after_htm=_title10_after_with_section_4121(),
        plaw_blobs={
            "PL 117-81": _title10_plaw_insert_after_container_heading()
        },
        title=10,
        before_year="2020",
        after_year="2022",
    )
    row = {item.section_key: item for item in report.rows}["10:4121"]
    assert row.row_status == USDryRunRowStatus.AGREE
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert row.materialized_text == "(a) The Secretary may designate a laboratory."
    assert report.claimed_sections == ("10:4121",)


def test_heading_of_part_editorial_insert_stays_typed_residual() -> None:
    # Editorial table/chapter placement is deliberately not the statutory
    # section-heading family.  This nearby shape must not gain replay authority by
    # substring similarity alone.
    xml = (
        '<lawDoc xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        '<congress>117</congress><docNumber>81</docNumber>'
        '<approvedDate>2021-12-27</approvedDate></meta><main>'
        '<section identifier="/us/pl/117/81/dA/tXVII/s1701/n/1/B">'
        '<num value="B">(B)</num><content>'
        '<ref href="/us/usc/t10/pt4">Part IV of title 10, United States Code</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="insert">inserting</amendingAction> after the heading of '
        'part IV the following: <quotedContent>Chapter 1—General Provisions</quotedContent>.'
        '</content></section></main></lawDoc>'
    ).encode()
    lowered = lower_plaw_amendatory(
        xml, statute_id="PL 117-81", enacted="2021-12-27", proof_title="10"
    )
    instruction = lowered.instructions[0]
    assert instruction.operation is None
    assert instruction.witness_rule_id != RULE_INSERT_AFTER_SECTION_HEADING
    assert instruction.witness_rule_id != RULE_INSERT_AFTER_CONTAINER_HEADING
    assert instruction.finding is not None
    assert instruction.finding.rule_id != INSERT_AFTER_HEADING_MISSING_PROOF_FINDING_RULE_ID

    # A recognized statutory heading form with an unstructured payload takes the
    # named proof-residual lane and remains strict-rejectable.
    malformed = (
        _title10_plaw_insert_after_section_heading()
        .replace(b"(a) ", b"New vaccine system. ")
    )
    malformed_report = lower_plaw_amendatory(
        malformed, statute_id="PL 117-81", enacted="2021-12-27", proof_title="10"
    )
    malformed_instruction = malformed_report.instructions[0]
    assert malformed_instruction.operation is None
    assert malformed_instruction.finding is not None
    assert malformed_instruction.finding.rule_id == INSERT_AFTER_HEADING_MISSING_PROOF_FINDING_RULE_ID


def test_table_anchored_section_insert_projects_off_payload_catchline() -> None:
    # The table-of-sections anchor is evidence only; the section-level target and
    # payload catchline drive the existing whole-node INSERT materializer. This
    # keeps the kernel path independent of the amendatory lowerer's recognizer.
    op = LegalOperation(
        op_id="insert-after-table-3062",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("title", "10"), ("section", "3062"))),
        anchor=LegalAddress(path=(("title", "10"), ("chapter", "203"))),
        witness_rule_id=RULE_INSERT_AFTER_TABLE_OF_SECTIONS,
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="3062",
            text="§ 3062. Regulations“(a) The Secretary shall prescribe regulations.",
        ),
    )
    outcome = _materialize_one(
        op,
        "",
        before_section=synthetic_usc_section(title=10, section="3062", text=""),
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == "(a) The Secretary shall prescribe regulations."


def test_title_each_place_strike_reaches_same_window_inserted_section(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # AIA §6 + §20(j) witness shape: a section is inserted earlier in the same
    # window with an internal "of this title" cross-reference, then a later
    # title-wide each-place strike removes that term. The container fan-out must
    # include same-window created sections after their creating INSERT, not only
    # sections present in the before edition.
    insert_op = LegalOperation(
        op_id="insert-s12",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("title", "11"), ("section", "12"))),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="12",
            text=(
                "“§ 12. New section“ (a) Same effect as section 252 of this title "
                "for reissued patents."
            ),
        ),
        source=OperationSource(
            statute_id="PL 116-901",
            enacted="2024-01-01",
            raw_text="Chapter 1 of title 11 is amended by inserting after section 10 the following new section",
        ),
    )
    title_each_place_op = LegalOperation(
        op_id="title-strike-of-this-title",
        sequence=2,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "11"),)),
        source=OperationSource(
            statute_id="PL 116-901",
            enacted="2024-01-01",
            raw_text='Title 11, United States Code, is amended by striking "of this title" each place that term appears.',
        ),
        applicability=(
            ScopePredicate(
                dimension=US_EACH_PLACE_STRIKE_EXCEPTION_DIMENSION,
                includes=frozenset(),
            ),
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.DELETE,
            selector=TextSelector(match_text="of this title", occurrence=-1),
        ),
    )

    class _Report:
        enacted = "2024-01-01"
        findings = ()
        title_targets = ("title 11",)

        @staticmethod
        def operations() -> tuple[LegalOperation, ...]:
            return (insert_op, title_each_place_op)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *_args, **_kwargs: _Report(),
    )

    report = build_us_dry_run(
        before_htm=_title11_before_with_section_10(),
        after_htm=_title11_after_with_new_section_12_and_title_strike(),
        plaw_blobs={"PL 116-901": b"<lawDoc/>"},
        title=11,
        before_year="2023",
        after_year="2024",
    )

    row = {row.section_key: row for row in report.rows}["11:12"]
    assert row.row_status == "agree"
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert "section 252 for reissued patents" in row.materialized_text
    assert "of this title" not in row.materialized_text
    assert "title-strike-of-this-title@s12" in row.op_id
    assert not any(
        refusal.rule_id == US_DRY_RUN_REFUSED_EACH_PLACE_NO_APPLICABLE_SECTION_RULE_ID
        for refusal in report.refusals
    )


def test_container_each_place_with_no_matching_before_section_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An owned empty fan-out stays visible instead of silently vanishing.

    The operation is deliberately well-formed (bare-title scope, typed
    all-occurrence predicate, and an explicit ``each place`` source witness),
    but its quoted anchor is absent from every before-edition section.  The
    full dry-run path must retain a typed refusal; treating the empty ``sections``
    tuple as a successful no-op would violate replay conservation (§1.8).
    """
    operation = LegalOperation(
        op_id="PL 116-903/no-matching-anchor",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "11"),)),
        source=OperationSource(
            statute_id="PL 116-903",
            enacted="2024-01-01",
            raw_text=(
                'Title 11, United States Code, is amended by striking '
                '"term absent everywhere" each place that term appears.'
            ),
        ),
        applicability=(
            ScopePredicate(
                dimension=US_EACH_PLACE_STRIKE_EXCEPTION_DIMENSION,
                includes=frozenset(),
            ),
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.DELETE,
            selector=TextSelector(match_text="term absent everywhere", occurrence=-1),
        ),
    )

    class _Report:
        enacted = "2024-01-01"
        findings = ()
        title_targets = ("title 11",)

        @staticmethod
        def operations() -> tuple[LegalOperation, ...]:
            return (operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *_args, **_kwargs: _Report(),
    )

    before = _title11_before_with_section_10()
    report = build_us_dry_run(
        before_htm=before,
        after_htm=before,
        plaw_blobs={"PL 116-903": b"<lawDoc/>"},
        title=11,
        before_year="2023",
        after_year="2024",
    )

    refusals = [
        refusal
        for refusal in report.refusals
        if refusal.rule_id == US_DRY_RUN_REFUSED_EACH_PLACE_NO_APPLICABLE_SECTION_RULE_ID
    ]
    assert len(refusals) == 1
    refusal = refusals[0]
    assert refusal.op_id == operation.op_id
    assert refusal.target_address == "title:11"
    assert refusal.detail == {
        "match_text": "term absent everywhere",
        "considered_sections": ["10"],
        "exempted_sections": [],
        "resolution": "no_applicable_container_section",
    }
    assert report.rows == ()
    assert report.claimed_sections == ()
    assert report.to_jsonable()["summary"]["sections_refused"] == 1


def test_build_us_dry_run_preserves_ordinary_lowering_findings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ordinary lowerer findings survive the dry-run report and account waist."""
    from lawvm.us_federal.amendatory import (
        USAmendatoryFinding,
        USAmendatoryReport,
        USAmendmentInstruction,
        USInstructionStatus,
    )

    finding = USAmendatoryFinding(
        rule_id="us_amendatory_unlowered",
        message="synthetic unsupported source form",
        statute_id="PL 99-905",
        instruction_id="i1",
        target_phrase="Section 10 of title 99, United States Code",
        raw_text="Section 10 is amended by an unsupported source form.",
    )
    instruction = USAmendmentInstruction(
        instruction_id="i1",
        instruction_status=USInstructionStatus.UNSUPPORTED,
        witness_rule_id=finding.rule_id,
        target_phrase=finding.target_phrase,
        target_address=LegalAddress(path=(("title", "99"), ("section", "10"))),
        finding=finding,
        raw_text=finding.raw_text,
    )
    lowered = USAmendatoryReport(
        statute_id="PL 99-905",
        enacted="2024-01-01",
        title_targets=("title 99",),
        instructions=(instruction,),
        findings=(finding,),
    )
    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *_args, **_kwargs: lowered,
    )

    report = build_us_dry_run(
        before_htm=BEFORE_HTM,
        after_htm=BEFORE_HTM,
        plaw_blobs={"PL 99-905": b"<lawDoc/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )

    assert report.lowering_findings == (finding,)
    assert report.summary()["lowering_finding_count"] == 1
    assert report.summary()["lowering_finding_rule_counts"] == {
        "us_amendatory_unlowered": 1
    }
    payload = report.to_jsonable()
    assert payload["lowering_findings"] == [finding.to_jsonable()]
    compact = report.to_jsonable(summary_only=True)
    assert compact["summary"]["lowering_finding_count"] == 1

    account = build_us_dry_run_conserved_account(report)
    assert account.lowering_findings == (finding,)
    assert account.lowering_finding_count == 1


def test_conserved_account_preserves_non_section_findings() -> None:
    """The accounting waist retains temporal and ordering findings too."""
    from lawvm.replay_adjudication import CompileAdjudication
    from lawvm.us_federal.sunset import US_SUNSET_AMBIGUOUS_RULE_ID, SunsetFinding

    same_moment = CompileAdjudication(
        kind=US_SAME_MOMENT_CONFLICT_KIND,
        message="same-moment payload conflict",
        source_statute="",
        blocking=True,
        phase="apply",
        detail={
            "rule_id": US_SAME_MOMENT_CONFLICT_KIND,
            "detail": {
                "effective_date": "2024-01-01",
                "affected_target": "title:99/section:10",
            },
        },
    )
    sunset = SunsetFinding(
        title=99,
        section="40",
        rule_id=US_SUNSET_AMBIGUOUS_RULE_ID,
        reason="temporal note does not prove reversion",
        note_text="A temporary provision may cease to have effect.",
    )
    report = replace(
        _build(),
        sunset_findings=(sunset,),
        same_moment_findings=(same_moment,),
    )

    account = build_us_dry_run_conserved_account(report)
    assert account.sunset_findings == (sunset,)
    assert account.sunset_finding_count == 1
    assert account.same_moment_findings == (same_moment,)
    assert account.same_moment_finding_count == 1


def test_oracle_retained_same_window_title_strike_is_oracle_suspect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Same source facts as the prior test, but the oracle keeps "of this title".
    # The source-authorized title-wide strike is still applied; the retained oracle
    # phrase is classified as oracle_suspect, not as a replay bug and not by
    # suppressing the operation.
    insert_op = LegalOperation(
        op_id="insert-s12",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("title", "11"), ("section", "12"))),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="12",
            text=(
                "“§ 12. New section“ (a) Same effect as section 252 of this title "
                "for reissued patents."
            ),
        ),
        source=OperationSource(statute_id="PL 116-902", enacted="2024-01-01"),
    )
    title_each_place_op = LegalOperation(
        op_id="title-strike-of-this-title",
        sequence=2,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "11"),)),
        source=OperationSource(
            statute_id="PL 116-902",
            enacted="2024-01-01",
            raw_text=(
                'Title 11, United States Code, is amended by striking "of this title" '
                "each place that term appears."
            ),
        ),
        applicability=(
            ScopePredicate(
                dimension=US_EACH_PLACE_STRIKE_EXCEPTION_DIMENSION,
                includes=frozenset(),
            ),
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.DELETE,
            selector=TextSelector(match_text="of this title", occurrence=-1),
        ),
    )

    class _Report:
        enacted = "2024-01-01"
        findings = ()
        title_targets = ("title 11",)

        @staticmethod
        def operations() -> tuple[LegalOperation, ...]:
            return (insert_op, title_each_place_op)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *_args, **_kwargs: _Report(),
    )

    report = build_us_dry_run(
        before_htm=_title11_before_with_section_10(),
        after_htm=_title11_after_with_new_section_12_retaining_title_phrase(),
        plaw_blobs={"PL 116-902": b"<lawDoc/>"},
        title=11,
        before_year="2023",
        after_year="2024",
    )

    row = {row.section_key: row for row in report.rows}["11:12"]
    assert row.row_status == "residual"
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_RETAINED_TITLE_SCOPE_STRIKE_RULE_ID
    assert "of this title" not in row.materialized_text
    assert "of this title" in row.oracle_text
    assert "title-strike-of-this-title@s12" in row.op_id


def _plaw_bytes_with_effective_prefix(
    title: int,
    section: str,
    enacted: str,
    struck: str,
    effective_prefix: str,
    inserted: str = "X",
) -> bytes:
    """A flat PLAW whose section chapeau carries an ``Effective ...`` prefix."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<uslm xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        "<congress>99</congress><docNumber>4</docNumber>"
        f"<approvedDate>{enacted}</approvedDate></meta><main><section><num>1</num>"
        f"<content>{effective_prefix}<ref href=\"/us/usc/t{title}/s{section}\">Section {section} of title "
        f"{title}, United States Code</ref>, <amendingAction type=\"amend\">is amended</amendingAction>"
        ' by <amendingAction type="delete">striking</amendingAction> '
        f"“<quotedText>{struck}</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        f"“<quotedText>{inserted}</quotedText>”.</content></section></main></uslm>"
    ).encode()


def test_effective_date_is_parsed_from_ancestor_chapeau() -> None:
    pl = _plaw_bytes_with_effective_prefix(
        99,
        "10",
        "2024-01-01",
        "15-year",
        effective_prefix="Effective on the date that is 1 year after the date of enactment of this Act, ",
    )
    report = lower_plaw_amendatory(pl, statute_id="PL 99-4", enacted="2024-01-01")
    ops = list(report.operations())
    assert len(ops) == 1
    assert ops[0].source is not None
    assert ops[0].source.effective == "2025-01-01"


def test_cardinal_effective_date_is_parsed_from_ancestor_chapeau() -> None:
    pl = _plaw_bytes_with_effective_prefix(
        99,
        "10",
        "2024-01-01",
        "15-year",
        effective_prefix="Effective on the date that is one year after the date of enactment of this Act, ",
    )
    report = lower_plaw_amendatory(pl, statute_id="PL 99-4", enacted="2024-01-01")
    ops = list(report.operations())
    assert len(ops) == 1
    assert ops[0].source is not None
    assert ops[0].source.effective == "2025-01-01"


def test_future_effective_op_is_refused_not_applied_to_after_edition() -> None:
    pl = _plaw_bytes_with_effective_prefix(
        99,
        "10",
        "2024-01-01",
        "15-year",
        effective_prefix="Effective on the date that is 1 year after the date of enactment of this Act, ",
    )
    report = _build({"PL 99-4": pl})
    deferred = [
        r
        for r in report.refusals
        if r.rule_id == US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID
    ]
    assert len(deferred) == 1
    assert deferred[0].detail["effective"] == "2025-01-01"
    # The delayed instruction is not a claim on the section for the 2024 after-edition.
    assert "99:10" not in {row.section_key for row in report.rows}


def test_immediate_absolute_effective_date_is_applied() -> None:
    # Effective date inside the after-edition window: op is not deferred.
    pl = _plaw_bytes_with_effective_prefix(
        99,
        "10",
        "2024-01-01",
        "15-year",
        effective_prefix="Effective June 15, 2024, ",
    )
    report = _build({"PL 99-5": pl})
    assert not any(
        r.rule_id == US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID
        for r in report.refusals
    )
    rows = {row.section_key: row for row in report.rows}
    assert "99:10" in rows
    assert "the X period" in rows["99:10"].materialized_text


def test_unused_text_selector_import_is_exercised() -> None:
    # Keep the imported IR text-patch constructors covered (defence against an
    # accidental signature drift the dry-run kernel depends on).
    patch = TextPatchSpec(
        kind=TextPatchKindEnum.REPLACE,
        selector=TextSelector(match_text="a", occurrence=0),
        replacement="b",
    )
    assert patch.replacement == "b"


# ---------------------------------------------------------------------------
# Non-positive-law title window (synthetic Title 15): act-section amendment
# materializes through the act-section→USC route; a note-only target is held out.
# ---------------------------------------------------------------------------


def _nonpositive_title15_before() -> bytes:
    # A tiny non-positive Title 15 edition: §77e (a codified act-section landing)
    # and §636 (the holdout-target section, must NOT be claimed/changed).
    return (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b"<title>T15 before</title><!-- AUTHORITIES-USC-TITLE-ENUM:15 --></head><body><div>"
        b"<!-- expcite:TITLE 15!@!CHAPTER 2A!@!Sec. 77e -->"
        b'<!-- field-start:head --><h3 class="section-head">&sect;77e. Securities registration</h3>'
        b"<!-- field-end:head --><!-- field-start:statute -->"
        b'<p class="statutory-body">The registration window under this section is the 15-day period.</p>'
        b"<!-- field-end:statute -->"
        b"<!-- expcite:TITLE 15!@!CHAPTER 14B!@!Sec. 636 -->"
        b'<!-- field-start:head --><h3 class="section-head">&sect;636. Small business loans</h3>'
        b"<!-- field-end:head --><!-- field-start:statute -->"
        b'<p class="statutory-body">This uncodified-note target section is not amended in the window.</p>'
        b"<!-- field-end:statute --></div></body></html>"
    )


def _nonpositive_title15_after() -> bytes:
    # The oracle after edition: §77e's window is now "19-day"; §636 unchanged.
    return (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b"<title>T15 after</title><!-- AUTHORITIES-USC-TITLE-ENUM:15 --></head><body><div>"
        b"<!-- expcite:TITLE 15!@!CHAPTER 2A!@!Sec. 77e -->"
        b'<!-- field-start:head --><h3 class="section-head">&sect;77e. Securities registration</h3>'
        b"<!-- field-end:head --><!-- field-start:statute -->"
        b'<p class="statutory-body">The registration window under this section is the 19-day period.</p>'
        b"<!-- field-end:statute -->"
        b"<!-- expcite:TITLE 15!@!CHAPTER 14B!@!Sec. 636 -->"
        b'<!-- field-start:head --><h3 class="section-head">&sect;636. Small business loans</h3>'
        b"<!-- field-end:head --><!-- field-start:statute -->"
        b'<p class="statutory-body">This uncodified-note target section is not amended in the window.</p>'
        b"<!-- field-end:statute --></div></body></html>"
    )


def _nonpositive_title15_plaw() -> bytes:
    # Two amendatory sections: (1) an act-named §77e target carrying the codified
    # (15 U.S.C. 77e) paren + structural href — resolves via the non-positive route
    # and materializes the 15-day -> 19-day strike-insert; (2) an act-named target
    # whose only USC ref is a §636 ``note`` cross-ref — an UNCODIFIED note, held out
    # (never claimed onto §636).
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<uslm xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        "<congress>117</congress><docNumber>5</docNumber>"
        "<approvedDate>2022-01-01</approvedDate></meta><main>"
        "<section><num>1</num><content>"
        'Section 5 of the Securities Act of 1933 (<ref href="/us/usc/t15/s77e">15 U.S.C. 77e</ref>), '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>15-day</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>19-day</quotedText>”.</content></section>"
        "<section><num>2</num><content>"
        'Section 7(b) of the Small Business Act (<ref href="/us/usc/t15/s636/note">15 U.S.C. 636 note</ref>) '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>old</quotedText>”.</content></section>"
        "</main></uslm>"
    ).encode()


def _nonpositive_title15_flattened_named_act_plaw() -> bytes:
    """A converter-flattened named-act target with no USC ref/href."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<uslm xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        "<congress>117</congress><docNumber>6</docNumber>"
        "<approvedDate>2022-01-01</approvedDate></meta><main>"
        '<section><num value="1">SEC. 1. </num><content>'
        "Section 5 of the Securities Act of 1933 is amended by "
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>15-day</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>19-day</quotedText>”.</content></section>"
        "</main></uslm>"
    ).encode()


def _classification_title15_bare_section_plaw() -> bytes:
    """A bare PL-section target whose USC address comes only from OLRC mapping."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<uslm xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        "<congress>117</congress><docNumber>7</docNumber>"
        "<approvedDate>2022-01-01</approvedDate></meta><main>"
        '<section identifier="/us/pl/117/7/s1"><num value="1">SEC. 1. </num>'
        "<content>Section 7 is amended by "
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>15-day</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>19-day</quotedText>”.</content></section>"
        "</main></uslm>"
    ).encode()


def test_nonpositive_title15_act_section_amendment_materializes_in_agreement() -> None:
    report = build_us_dry_run(
        before_htm=_nonpositive_title15_before(),
        after_htm=_nonpositive_title15_after(),
        plaw_blobs={"PL 117-5": _nonpositive_title15_plaw()},
        title=15,
        before_year="2020",
        after_year="2022",
    )
    # The oracle changed exactly §77e (15-day -> 19-day); §636 is unchanged.
    assert report.oracle_changed_sections == ("15:77e",)
    rows = {row.section_key: row for row in report.rows}
    assert "15:77e" in rows
    row = rows["15:77e"]
    # The act-section target resolved through the non-positive route and the
    # strike-insert materialized exactly the oracle after-text.
    assert row.row_status == "agree"
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert "19-day" in row.materialized_text
    assert "15-day" not in row.materialized_text
    # The note-only §636 target is UNCODIFIED: held out, never claimed (no §636 row
    # and no §636 over-claim in the boundary).
    assert "15:636" not in rows
    assert "15:636" not in report.claimed_sections
    assert report.effect_execution_authorization is False


def test_nonpositive_flattened_named_act_materializes_in_agreement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The ref-less named-act lane survives lowering and section materialization.

    The registry/Table III rows are grounded test witnesses; the dry-run still
    reports ``effect_execution_authorization=False`` and never promotes this
    agreement into replay authority.
    """
    from lawvm.us_federal.act_name_registry import PopularNameRegistry
    from lawvm.us_federal.import_table3 import Table3Record
    from lawvm.us_federal.table3 import Table3Resolver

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

    report = build_us_dry_run(
        before_htm=_nonpositive_title15_before(),
        after_htm=_nonpositive_title15_after(),
        plaw_blobs={"PL 117-6": _nonpositive_title15_flattened_named_act_plaw()},
        title=15,
        before_year="2020",
        after_year="2022",
    )

    rows = {row.section_key: row for row in report.rows}
    assert report.oracle_changed_sections == ("15:77e",)
    assert report.claimed_sections == ("15:77e",)
    assert rows["15:77e"].row_status == "agree"
    assert rows["15:77e"].rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert "19-day" in rows["15:77e"].materialized_text
    assert "15-day" not in rows["15:77e"].materialized_text
    assert report.effect_execution_authorization is False


def test_classification_table_bare_target_materializes_in_agreement() -> None:
    """The classification-only target survives the complete dry-run seam."""
    from lawvm.us_federal.classification_tables import (
        ClassificationEntry,
        ClassificationIndex,
    )

    classification = ClassificationIndex(
        [
            ClassificationEntry(
                pl_congress=117,
                pl_number=7,
                pl_section="1",
                usc_title=15,
                usc_section="77e",
            )
        ]
    )
    report = build_us_dry_run(
        before_htm=_nonpositive_title15_before(),
        after_htm=_nonpositive_title15_after(),
        plaw_blobs={"PL 117-7": _classification_title15_bare_section_plaw()},
        title=15,
        before_year="2020",
        after_year="2022",
        classification_index=classification,
    )
    rows = {row.section_key: row for row in report.rows}
    assert report.oracle_changed_sections == ("15:77e",)
    assert report.claimed_sections == ("15:77e",)
    assert rows["15:77e"].row_status == "agree"
    assert rows["15:77e"].rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert "19-day" in rows["15:77e"].materialized_text
    assert "15-day" not in rows["15:77e"].materialized_text
    assert report.effect_execution_authorization is False


def test_nonpositive_note_only_target_is_an_uncodified_holdout_not_a_claim() -> None:
    # Defence on the lowering side: the §636 ``note`` target lowers to NO op (it is
    # held out as unresolved), so the dry-run never materializes it. The §77e op is
    # the only one that reaches the kernel.
    report = lower_plaw_amendatory(
        _nonpositive_title15_plaw(), statute_id="PL 117-5", enacted="2022-01-01"
    )
    targets = {
        str(op.target.path[:2]) for op in report.operations() if op.target.path
    }
    assert "(('title', '15'), ('section', '77e'))" in targets
    # No op was emitted onto the §636 codified section from the note-only target.
    assert "(('title', '15'), ('section', '636'))" not in targets


# ---------------------------------------------------------------------------
# Multi-op composition per section (the 2018->2020 multi-law window class)
# ---------------------------------------------------------------------------


def _plaw_bytes_strike_insert(
    *, congress: int, number: int, title: int, section: str, struck: str, inserted: str
) -> bytes:
    """A minimal USLM PL striking ``struck`` and inserting ``inserted``."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<uslm xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        f"<congress>{congress}</congress><docNumber>{number}</docNumber>"
        "<approvedDate>2024-01-01</approvedDate></meta><main><section><num>1</num>"
        f'<content><ref href="/us/usc/t{title}/s{section}">Section {section} of title '
        f"{title}, United States Code</ref>, <amendingAction type=\"amend\">is amended</amendingAction>"
        ' by <amendingAction type="delete">striking</amendingAction> '
        f"“<quotedText>{struck}</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        f"“<quotedText>{inserted}</quotedText>”.</content></section></main></uslm>"
    ).encode()


def test_multiple_ops_on_one_section_compose_before_a_single_comparison() -> None:
    # Two separate window laws each strike-and-insert on section 10: 15-year ->
    # 17-year (PL 99-3) and 17-year -> 19-year (PL 99-4). Composed in source order
    # they reach the oracle's 19-year text; compared independently each would fail.
    pl3 = _plaw_bytes_strike_insert(
        congress=99, number=3, title=99, section="10", struck="15-year", inserted="17-year"
    )
    pl4 = _plaw_bytes_strike_insert(
        congress=99, number=4, title=99, section="10", struck="17-year", inserted="19-year"
    )
    report = _build({"PL 99-3": pl3, "PL 99-4": pl4})
    rows = {row.section_key: row for row in report.rows}
    assert "99:10" in rows
    row = rows["99:10"]
    # One composed row for the section, not one per op.
    assert sum(1 for r in report.rows if r.section_key == "99:10") == 1
    assert row.row_status == "agree"
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert "19-year" in row.materialized_text
    assert "15-year" not in row.materialized_text
    # The composed row records both contributing op ids (joined by "+").
    assert "+" in row.op_id
    assert "99-3" in row.op_id and "99-4" in row.op_id


def test_absent_anchor_on_a_later_composed_op_is_refused_not_a_section_tanking_residual() -> None:
    # First op composes (15-year -> 17-year); the second strikes a phrase the running
    # text no longer carries (15-year is gone). That op's anchor is absent from the
    # running edition, so it is REFUSED (mirroring REPEAL) rather than breaking the
    # composition and tanking the whole section into an empty residual. The first op's
    # materialization survives: the section composes to "17-year". Because the oracle
    # after-text is "19-year", the surviving composition still disagrees — but it is a
    # genuine text-mismatch residual carrying the real materialized text, NOT a
    # corruption-induced empty residual, and the absent-anchor op is a visible refusal.
    pl3 = _plaw_bytes_strike_insert(
        congress=99, number=3, title=99, section="10", struck="15-year", inserted="17-year"
    )
    pl4 = _plaw_bytes_strike_insert(
        congress=99, number=4, title=99, section="10", struck="15-year", inserted="99-year"
    )
    report = _build({"PL 99-3": pl3, "PL 99-4": pl4})
    rows = {row.section_key: row for row in report.rows}
    row = rows["99:10"]
    # The surviving first-op materialization is published (not blanked out).
    assert row.row_status == "residual"
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert row.disposition == DISPOSITION_LAWVM_WRONG
    assert "17-year" in row.materialized_text
    assert row.materialized_text != ""
    # The absent-anchor op is a visible typed refusal, never silently dropped.
    refusal_rules = {r.rule_id for r in report.refusals}
    assert US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID in refusal_rules


def test_absent_anchor_from_before_with_sibling_mismatch_is_a_source_gap() -> None:
    # A source operation names an anchor that is absent from the initial before
    # edition, while a sibling operation still lands on the same section.  The
    # refusal is a lowering/source-footing witness, not a reason to charge the
    # surviving composition as a replay bug.  The nearby test above proves the
    # distinction: an anchor consumed by an earlier sibling was present in the
    # before edition and remains a lawvm_wrong order/resolution residual.
    pl3 = _plaw_bytes_strike_insert(
        congress=99, number=3, title=99, section="10", struck="15-year", inserted="17-year"
    )
    absent = _plaw_bytes_strike_insert(
        congress=99,
        number=4,
        title=99,
        section="10",
        struck="anchor absent from before",
        inserted="99-year",
    )
    report = _build({"PL 99-3": pl3, "PL 99-4": absent})
    row = {item.section_key: item for item in report.rows}["99:10"]
    assert row.row_status is USDryRunRowStatus.RESIDUAL
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_TARGET_NODE_ABSENT_RULE_ID
    assert row.disposition == DISPOSITION_MISSING_SOURCE
    assert row.materialized_text != ""
    assert "17-year" in row.materialized_text
    assert any(
        item.rule_id == US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID
        and "anchor absent from before" in item.message
        for item in report.refusals
    )


# ---------------------------------------------------------------------------
# Sub-section structural REPLACE/INSERT is refused (not wrong-materialized)
# ---------------------------------------------------------------------------


def _synthetic_subsection_section_htm() -> bytes:
    # A tiny USC title htm with one section (§77) whose body has subsection (a),
    # subsection (b) with paragraphs (1)/(2). Exercises the sub-section split the
    # sub-section-scoped materialization lever depends on.
    return (
        '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        "<title>T11</title><!-- AUTHORITIES-USC-TITLE-ENUM:11 --></head><body><div>"
        "<!-- expcite:TITLE 11!@!CHAPTER 1!@!Sec. 77 -->"
        '<!-- field-start:head --><h3 class="section-head">&sect;77. Subsection demo</h3>'
        "<!-- field-end:head --><!-- field-start:statute -->"
        '<p class="statutory-body">(a) The first subsection mentions a 15-year window.</p>'
        '<p class="statutory-body">(b) The second subsection has paragraphs—</p>'
        '<p class="statutory-body-1em">(1) the first paragraph mentions a 15-year window;</p>'
        '<p class="statutory-body-1em">(2) the second paragraph stands alone.</p>'
        "<!-- field-end:statute --></div></body></html>"
    ).encode()


def _section77_before() -> UscSection:
    doc = parse_usc_title_document(_synthetic_subsection_section_htm(), title=11, year="2018")
    section = doc.section_by_number("77")
    assert section is not None
    return section


def test_subsection_text_replace_is_scoped_to_the_target_node() -> None:
    # A TEXT_REPLACE targeting subsection (b) paragraph (1) must edit ONLY that
    # node's "15-year" — not the identical phrase in subsection (a). A whole-section
    # string replace would hit subsection (a)'s occurrence first (the wrong place).
    section = _section77_before()
    before_text = section.statutory_text
    op = LegalOperation(
        op_id="synthetic-subsection-text-replace",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("title", "11"), ("section", "77"), ("subsection", "b"), ("paragraph", "1"))
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="15-year", occurrence=0),
            replacement="17-year",
        ),
    )
    outcome = _materialize_one(op, before_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    # Subsection (a)'s "15-year" is untouched; paragraph (b)(1)'s is now "17-year".
    assert "first subsection mentions a 15-year" in materialized
    assert "the first paragraph mentions a 17-year window" in materialized
    assert materialized.count("15-year") == 1


def test_subsection_text_patch_preserves_typed_children_through_cross_references() -> None:
    """A parent phrase patch must not reparse prose ``(b)(2)`` as a child.

    The Title 38 §320 source shape has a subsection chapeau that cites other
    provisions before its own typed paragraph children.  Re-indexing that
    flattened chapeau after a normal phrase patch used to overwrite the live
    paragraph-(2) override with the cross-reference span and manufacture a
    paragraph-(6) sibling.  The next typed paragraph patch then refused its
    real target.  This drives the production ``_materialize_one`` composition
    path and asserts the source-owned child index remains intact.
    """
    before_htm = (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b"<title>T38</title><!-- AUTHORITIES-USC-TITLE-ENUM:38 --></head><body><div>"
        b"<!-- expcite:TITLE 38!@!CHAPTER 1-PROVISIONS!@!Sec. 320 -->"
        b'<!-- field-start:head --><h3 class="section-head">&sect;320</h3>'
        b"<!-- field-end:head --><!-- field-start:statute -->"
        b'<p class="statutory-body">(e) A service under subsection (b)(2) and '
        b'subsection (d)(6) shall.</p>'
        b'<p class="statutory-body-1em">(1) first activity;</p>'
        b'<p class="statutory-body-1em">(2) identify job training and placement.</p>'
        b"<!-- field-end:statute --></div></body></html>"
    )
    section = parse_usc_title_document(before_htm, title=38, year="2022").sections[0]
    nodes, _findings = split_statutory_subsections(section)
    node_overrides = {_subsection_segments(node.address): node.text for node in nodes}
    parent_target = LegalAddress(
        path=(("title", "38"), ("section", "320"), ("subsection", "e"))
    )
    child_target = LegalAddress(
        path=(
            ("title", "38"),
            ("section", "320"),
            ("subsection", "e"),
            ("paragraph", "2"),
        )
    )
    parent_patch = LegalOperation(
        op_id="synthetic-38-320-parent-patch",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=parent_target,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="shall"),
            replacement="shall, in addition to subsection (d)(6)",
        ),
    )
    child_patch = LegalOperation(
        op_id="synthetic-38-320-child-patch",
        sequence=2,
        action=StructuralAction.TEXT_PATCH,
        target=child_target,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="job training"),
            replacement="civilian transition training",
        ),
    )

    first = _materialize_one(
        parent_patch,
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert not isinstance(first, USDryRunRefusal), first
    running, rule_id, disposition = first
    assert rule_id == ""
    assert disposition == ""
    child_key = (("subsection", "e"), ("paragraph", "2"))
    assert node_overrides[child_key].startswith("(2) identify job training")
    assert (("subsection", "e"), ("paragraph", "6")) not in node_overrides

    second = _materialize_one(
        child_patch,
        running,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert not isinstance(second, USDryRunRefusal), second
    materialized, rule_id, disposition = second
    assert rule_id == ""
    assert disposition == ""
    assert "(2) identify civilian transition training and placement." in materialized
    assert "(2) identify job training and placement." not in materialized


def test_sentence_parent_anchor_tracks_original_occurrence_after_sibling_patch() -> None:
    """A typed sentence-parent patch follows its before-edition anchor."""
    before_htm = (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b"<title>T10</title><!-- AUTHORITIES-USC-TITLE-ENUM:10 --></head><body><div>"
        b"<!-- expcite:TITLE 10!@!CHAPTER 1!@!Sec. 14502 -->"
        b'<!-- field-start:head --><h3 class="section-head">&sect;14502. Board review</h3>'
        b"<!-- field-end:head --><!-- field-start:statute -->"
        b'<p class="statutory-body">(b) Board review.</p>'
        b'<p class="statutory-body-1em">(3) Such board shall review the record '
        b"of the officer, the complete administrative file, and every statement "
        b"submitted during the proceeding, together with any supplemental material "
        b"identified by the Secretary before the selection board that considered "
        b"the officer.</p>"
        b"<!-- field-end:statute --></div></body></html>"
    )
    section = parse_usc_title_document(before_htm, title=10, year="2014").sections[0]
    target = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "14502"),
            ("subsection", "b"),
            ("paragraph", "3"),
        )
    )
    nodes, _findings = split_statutory_subsections(section)
    node_overrides = {_subsection_segments(node.address): node.text for node in nodes}

    def patch(op_id: str, match_text: str, replacement: str, sequence: int) -> LegalOperation:
        return LegalOperation(
            op_id=op_id,
            sequence=sequence,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text=match_text),
                replacement=replacement,
            ),
            provenance_tags=(RULE_SENTENCE_PARENT_SCOPE,),
        )

    first = _materialize_one(
        patch(
            "synthetic-sentence-parent-A",
            "Such board",
            "The special selection board",
            1,
        ),
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert not isinstance(first, USDryRunRefusal), first
    running, rule_id, disposition = first
    assert rule_id == ""
    assert disposition == ""

    recoveries: list[USDryRunTextAnchorRecovery] = []
    second = _materialize_one(
        patch(
            "synthetic-sentence-parent-B",
            "selection board",
            "mandatory promotion board",
            2,
        ),
        running,
        before_section=section,
        node_overrides=node_overrides,
        text_anchor_recoveries=recoveries,
    )
    assert not isinstance(second, USDryRunRefusal), second
    materialized, rule_id, disposition = second
    assert rule_id == ""
    assert disposition == ""
    assert "The special selection board" in materialized
    assert "mandatory promotion board that considered" in materialized
    assert len(recoveries) == 1
    assert recoveries[0].op_id == "synthetic-sentence-parent-B"
    assert recoveries[0].reason_code == "sentence_parent_original_occurrence"
    assert recoveries[0].rule_id == RULE_SENTENCE_PARENT_SCOPE


def test_sentence_parent_anchor_refuses_unmappable_duplicate() -> None:
    """An unmappable duplicate stays a typed refusal, never first-occurrence fallback."""
    before_htm = (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b"<title>T10</title><!-- AUTHORITIES-USC-TITLE-ENUM:10 --></head><body><div>"
        b"<!-- expcite:TITLE 10!@!CHAPTER 1!@!Sec. 14502 -->"
        b'<!-- field-start:head --><h3 class="section-head">&sect;14502. Board review</h3>'
        b"<!-- field-end:head --><!-- field-start:statute -->"
        b'<p class="statutory-body">(b) Board review.</p>'
        b'<p class="statutory-body-1em">(3) Such board selection board.</p>'
        b"<!-- field-end:statute --></div></body></html>"
    )
    section = parse_usc_title_document(before_htm, title=10, year="2014").sections[0]
    target = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "14502"),
            ("subsection", "b"),
            ("paragraph", "3"),
        )
    )
    nodes, _findings = split_statutory_subsections(section)
    node_overrides = {_subsection_segments(node.address): node.text for node in nodes}

    first = LegalOperation(
        op_id="synthetic-sentence-parent-ambiguous-A",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=target,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Such board"),
            replacement="The special selection board",
        ),
        provenance_tags=(RULE_SENTENCE_PARENT_SCOPE,),
    )
    first_outcome = _materialize_one(
        first,
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert not isinstance(first_outcome, USDryRunRefusal), first_outcome
    running, _rule_id, _disposition = first_outcome

    second = replace(
        first,
        op_id="synthetic-sentence-parent-ambiguous-B",
        sequence=2,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="selection board"),
            replacement="mandatory promotion board",
        ),
    )
    outcome = _materialize_one(
        second,
        running,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert isinstance(outcome, USDryRunRefusal)
    assert outcome.rule_id == US_DRY_RUN_REFUSED_SENTENCE_PARENT_ANCHOR_AMBIGUOUS_RULE_ID


def test_add_at_end_stays_before_sibling_inserted_after_same_subsection() -> None:
    """A retained insert-after composition span must not hijack add-at-end.

    PL 118-21 §2(a)(2)/(b)(4) first inserts a new subsection after ``(a)`` and
    then adds paragraph ``(3)`` at the end of ``(a)``.  The anchor's combined
    span is useful for a later second insert-after, but the add-at-end target
    owns only the ``(a)`` subtree.  Typed structural boundaries must therefore
    place ``(3)`` before the inserted ``(b)`` sibling.
    """
    before_htm = (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b"<title>T38</title><!-- AUTHORITIES-USC-TITLE-ENUM:38 --></head><body><div>"
        b"<!-- expcite:TITLE 38!@!CHAPTER 1-PROVISIONS!@!Sec. 5702 -->"
        b'<!-- field-start:head --><h3 class="section-head">&sect;5702</h3>'
        b"<!-- field-end:head --><!-- field-start:statute -->"
        b'<p class="statutory-body">(a) Parent body.</p>'
        b'<p class="statutory-body-1em">(1) First paragraph;</p>'
        b'<p class="statutory-body-1em">(2) Second paragraph.</p>'
        b'<p class="statutory-body">(b) Native sibling.</p>'
        b"<!-- field-end:statute --></div></body></html>"
    )
    section = parse_usc_title_document(before_htm, title=38, year="2022").sections[0]
    nodes, _findings = split_statutory_subsections(section)
    overrides = {_subsection_segments(node.address): node.text for node in nodes}
    base = (("title", "38"), ("section", "5702"))

    def address(*parts: tuple[str, str]) -> LegalAddress:
        return LegalAddress(path=base + parts)

    renumber = LegalOperation(
        op_id="synthetic-5702-renumber-b-c",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=address(("subsection", "b")),
        destination=address(("subsection", "c")),
    )
    insert_after = LegalOperation(
        op_id="synthetic-5702-insert-b-after-a",
        sequence=2,
        action=StructuralAction.INSERT,
        target=address(("subsection", "b")),
        anchor=address(("subsection", "a")),
        payload=IRNode(kind=IRNodeKind.CONTENT, text="(b)(1) New sibling."),
        witness_rule_id=RULE_INSERT_NODE_AFTER,
    )
    add_at_end = LegalOperation(
        op_id="synthetic-5702-add-paragraph-three",
        sequence=3,
        action=StructuralAction.INSERT,
        target=address(("subsection", "a")),
        payload=IRNode(kind=IRNodeKind.CONTENT, text="(3) New paragraph."),
        witness_rule_id=RULE_ADD_AT_END,
    )

    running = section.statutory_text
    for index, operation in enumerate((renumber, insert_after, add_at_end)):
        outcome = _materialize_one(
            operation,
            running,
            before_section=section,
            node_overrides=overrides,
            rekey_destination=index == 0,
        )
        assert not isinstance(outcome, USDryRunRefusal), outcome
        running, rule_id, disposition = outcome
        assert rule_id == ""
        assert disposition == ""

    assert running.index("(3) New paragraph.") < running.index("(b)(1) New sibling.")
    assert running.index("(b)(1) New sibling.") < running.index("(c) Native sibling.")


def test_subsection_replace_op_materializes_at_the_target_node() -> None:
    # A whole-node REPLACE (amend-to-read) targeting subsection (b) paragraph (2)
    # substitutes the payload for THAT node only — no longer a blanket refusal.
    section = _section77_before()
    before_text = section.statutory_text
    op = LegalOperation(
        op_id="synthetic-subsection-replace",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("title", "11"), ("section", "77"), ("subsection", "b"), ("paragraph", "2"))
        ),
        payload=IRNode(
            kind=IRNodeKind.PARAGRAPH, label="2", text="(2) the second paragraph was rewritten."
        ),
    )
    outcome = _materialize_one(op, before_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    assert "the second paragraph was rewritten." in materialized
    assert "the second paragraph stands alone." not in materialized
    # The other nodes are preserved verbatim.
    assert "first subsection mentions a 15-year" in materialized


def test_subsection_replace_preserves_run_in_parent_marker_projection() -> None:
    # Annual-edition run-in text can expose paragraph (1) as ``(b)(1)`` on the
    # same source span. A child payload repeats ``(1)`` but must not erase the
    # source-owned subsection marker when projected back to section text.
    section = synthetic_usc_section(
        title=11,
        section="78",
        text="(a) first. (b)(1) old paragraph. (2) other.",
    )
    op = LegalOperation(
        op_id="synthetic-run-in-parent-marker",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("title", "11"),
                ("section", "78"),
                ("subsection", "b"),
                ("paragraph", "1"),
            )
        ),
        payload=IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="1",
            text="(1)(A) rewritten paragraph.",
        ),
    )
    projections = []
    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
        structural_projections=projections,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert "(b)(1)(A) rewritten paragraph." in materialized
    assert "(b)(1) old paragraph." not in materialized
    assert len(projections) == 1
    assert projections[0].rule_id == US_DRY_RUN_PRESERVED_RUN_IN_PARENT_MARKER_RULE_ID
    assert projections[0].preserved_prefix == "(b)"
    assert projections[0].payload_marker == "(1)"


def test_structural_subsection_replace_consumes_target_descendant_subtree() -> None:
    # A whole-unit amend-to-read owns the named subsection and every descendant.
    # Leaving the old paragraph children behind would create a hybrid that no
    # source instruction authorized (the PL 117-176 §2 / 18:2255 witness is the
    # real version of this shape: subsection (b) is replaced, including its old
    # limitation paragraphs).
    section = _section77_before()
    nodes, _ = split_statutory_subsections(section)
    node_overrides = {_subsection_segments(n.address): n.text for n in nodes}
    op = LegalOperation(
        op_id="synthetic-subsection-replace-whole-subtree",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("title", "11"), ("section", "77"), ("subsection", "b"))
        ),
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="b",
            text="(b) The second subsection was rewritten without nested paragraphs.",
        ),
    )

    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
    )

    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert "(a) The first subsection mentions a 15-year window." in materialized
    assert "The second subsection was rewritten without nested paragraphs." in materialized
    assert "the first paragraph mentions a 15-year window" not in materialized
    assert "the second paragraph stands alone" not in materialized
    # The replacement re-indexes the live target and does not retain stale child
    # overrides from the before edition.
    assert (("subsection", "b"), ("paragraph", "1")) not in node_overrides
    assert (("subsection", "b"), ("paragraph", "2")) not in node_overrides


def test_renumbered_child_is_consumed_by_later_ancestor_replace() -> None:
    """A parent replacement must own a child renamed earlier in the same wave."""
    section = synthetic_usc_section(
        title=11,
        section="79",
        text="(a) Existing heading. (7) Existing paragraph. (8) Legacy tail. (b) Untouched.",
    )
    operations = (
        LegalOperation(
            op_id="synthetic-renumber-child",
            sequence=1,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(
                path=(
                    ("title", "11"),
                    ("section", "79"),
                    ("subsection", "a"),
                    ("paragraph", "8"),
                )
            ),
            destination=LegalAddress(
                path=(
                    ("title", "11"),
                    ("section", "79"),
                    ("subsection", "a"),
                    ("paragraph", "10"),
                )
            ),
        ),
        LegalOperation(
            op_id="synthetic-replace-parent-after-renumber",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(("title", "11"), ("section", "79"), ("subsection", "a"))
            ),
            payload=IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="a",
                text="(a) Rewritten parent.",
            ),
        ),
    )
    node_overrides = {
        _subsection_segments(node.address): node.text
        for node in split_statutory_subsections(section)[0]
    }
    running = section.statutory_text
    pending_rekeys = []
    observations = []
    for index, operation in enumerate(operations):
        outcome = _materialize_one(
            operation,
            running,
            before_section=section,
            node_overrides=node_overrides,
            pending_rekeys=pending_rekeys,
            migration_observations=observations,
            rekey_destination=_renumber_destination_used_later(
                operation,
                operations[index + 1 :],
                section,
                operations[:index],
            ),
        )
        assert not isinstance(outcome, USDryRunRefusal), outcome
        materialized, signal_rule_id, disposition = outcome
        assert signal_rule_id == ""
        assert disposition == ""
        running = materialized

    assert running == "(a) Rewritten parent. (b) Untouched."
    assert "Legacy tail" not in running


def test_ancestor_each_place_patch_consumes_renumbered_descendants() -> None:
    """A parent each-place patch retains children moved by a prior redesignation.

    The source-owned RENUMBER chain (4)->(5), (5)->(6), (6)->(7) is followed by
    an insertion at (4) and a subsection-scoped ``both places`` patch.  The
    patch must see the three moved descendants through their typed destination
    paths; dropping those rekeys would turn the valid patch into a false absent-
    anchor refusal.
    """
    section = synthetic_usc_section(
        title=10,
        section="2194-synthetic-each-place",
        text=(
            "(b) Duties. (1) first. (2) second. (3) third. "
            "(4) fourth research projects. (5) fifth research projects. "
            "(6) sixth research projects. (c) Untouched."
        ),
    )
    section_path = section.address.path

    def address(*segments: tuple[str, str]) -> LegalAddress:
        return LegalAddress(path=section_path + segments)

    renumberings = tuple(
        LegalOperation(
            op_id=f"renumber-{source}-to-{destination}",
            sequence=1,
            action=StructuralAction.RENUMBER,
            target=address(("subsection", "b"), ("paragraph", source)),
            destination=address(("subsection", "b"), ("paragraph", destination)),
        )
        for source, destination in (("4", "5"), ("5", "6"), ("6", "7"))
    )
    insert = LegalOperation(
        op_id="insert-paragraph-4",
        sequence=2,
        action=StructuralAction.INSERT,
        target=address(("subsection", "b"), ("paragraph", "4")),
        anchor=address(("subsection", "b"), ("paragraph", "3")),
        payload=IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="4",
            text="(4) inserted paragraph.",
        ),
        witness_rule_id=RULE_INSERT_NODE_AFTER,
    )
    each_place = LegalOperation(
        op_id="patch-subsection-b-each-place",
        sequence=3,
        action=StructuralAction.TEXT_PATCH,
        target=address(("subsection", "b")),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="research projects", occurrence=-1),
            replacement="projects, including technology projects",
        ),
    )
    operations = (*renumberings, insert, each_place)
    node_overrides = {
        _subsection_segments(node.address): node.text
        for node in split_statutory_subsections(section)[0]
    }
    running = section.statutory_text
    pending_rekeys = []
    observations = []
    for index, operation in enumerate(operations):
        outcome = _materialize_one(
            operation,
            running,
            before_section=section,
            node_overrides=node_overrides,
            pending_rekeys=pending_rekeys,
            migration_observations=observations,
            rekey_destination=_renumber_destination_used_later(
                operation,
                operations[index + 1 :],
                section,
                operations[:index],
            ),
        )
        assert not isinstance(outcome, USDryRunRefusal), outcome
        running, signal_rule_id, disposition = outcome
        assert signal_rule_id == ""
        assert disposition == ""

    assert running.count("projects, including technology projects") == 3
    assert "research projects" not in running
    assert "(4) inserted paragraph." in running
    assert all(
        (("subsection", "b"), ("paragraph", label)) in node_overrides
        for label in ("4", "5", "6", "7")
    )
    assert observations


def test_ancestor_terminal_last_patch_does_not_force_subtree_rekey() -> None:
    """The terminal-punctuation ``Last`` family remains node-local."""
    section = synthetic_usc_section(
        title=10,
        section="2194-synthetic-last",
        text="(b) Duties. (4) fourth. (5) fifth.",
    )
    path = section.address.path
    renumber = LegalOperation(
        op_id="renumber-4-to-5",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=path + (("subsection", "b"), ("paragraph", "4"))),
        destination=LegalAddress(path=path + (("subsection", "b"), ("paragraph", "6"))),
    )
    terminal_last = LegalOperation(
        op_id="terminal-last-patch",
        sequence=2,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=path + (("subsection", "b"),)),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(
                match_text=".",
                occurrence=-1,
                occurrence_mode="Last",
            ),
            replacement=";",
        ),
    )
    assert not _renumber_destination_used_later(
        renumber,
        (terminal_last,),
        section,
    )


def test_subsection_replace_indexes_typed_payload_children_not_prose_markers() -> None:
    # The replacement payload carries real paragraph children.  Paragraph (2)'s
    # prose cites paragraph (1); a flattened marker scan would overwrite the
    # paragraph-(1) index with that cross-reference.  The typed payload tree must
    # leave both child spans addressable for a follow-on patch.
    section = _section77_before()
    node_overrides = {
        _subsection_segments(node.address): node.text
        for node in split_statutory_subsections(section)[0]
    }
    target = LegalAddress(
        path=(("title", "11"), ("section", "77"), ("subsection", "b"))
    )
    payload = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="b",
        text=(
            "(b) rewritten—(1) first child remains; (2) second child references "
            "paragraph (1)."
        ),
        children=(
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label="1",
                text="(1) first child remains;",
            ),
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label="2",
                text="(2) second child references paragraph (1).",
            ),
        ),
    )
    replace = LegalOperation(
        op_id="typed-payload-subsection-replace",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        payload=payload,
    )
    first = _materialize_one(
        replace,
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert not isinstance(first, USDryRunRefusal), first
    running, signal_rule_id, disposition = first
    assert signal_rule_id == ""
    assert disposition == ""
    assert node_overrides[("subsection", "b"), ("paragraph", "1")] == "(1) first child remains;"
    assert node_overrides[("subsection", "b"), ("paragraph", "2")].startswith(
        "(2) second child references"
    )

    patch = LegalOperation(
        op_id="typed-payload-paragraph-patch",
        sequence=2,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("title", "11"),
                ("section", "77"),
                ("subsection", "b"),
                ("paragraph", "1"),
            )
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="first child remains;"),
            replacement="first child changed;",
        ),
    )
    second = _materialize_one(
        patch,
        running,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert not isinstance(second, USDryRunRefusal), second
    patched, patch_rule_id, patch_disposition = second
    assert patch_rule_id == ""
    assert patch_disposition == ""
    assert "(1) first child changed;" in patched
    assert "(2) second child references paragraph (1)." in patched


def test_subsection_op_without_locatable_node_is_typed_residual_not_wrong_materialization() -> None:
    # When the targeted sub-section node cannot be located (no before_section, or an
    # earlier op moved it), we surface a typed residual — never a whole-section
    # string replace that would edit the wrong place, and never a wrong payload
    # substitution.
    op = LegalOperation(
        op_id="synthetic-subsection-replace",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("title", "11"), ("section", "101"), ("paragraph", "10A"))
        ),
        payload=IRNode(
            kind=IRNodeKind.PARAGRAPH, label="10A", text="(B)(i) includes any amount"
        ),
    )
    outcome = _materialize_one(op, "the whole section 101 before text")
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, disposition = outcome
    assert materialized == ""
    assert signal_rule_id == US_DRY_RUN_RESIDUAL_SUBSECTION_NODE_NOT_LOCATED_RULE_ID
    assert disposition == DISPOSITION_LAWVM_WRONG


def _section78_repeated_anchor_htm() -> bytes:
    # §78: BOTH subsection (a) and paragraph (b)(1) carry the anchor phrase
    # "the number". A node-scoped single-occurrence patch on (b)(1) must edit only
    # inside that node's span and leave (a) untouched — exactly the §526 ('20')
    # pathology where a short anchor could otherwise strike the wrong sub-section.
    return (
        '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        "<title>T11</title><!-- AUTHORITIES-USC-TITLE-ENUM:11 --></head><body><div>"
        "<!-- expcite:TITLE 11!@!CHAPTER 1!@!Sec. 78 -->"
        '<!-- field-start:head --><h3 class="section-head">&sect;78. Repeated anchor demo</h3>'
        "<!-- field-end:head --><!-- field-start:statute -->"
        '<p class="statutory-body">(a) The number of seats is fixed.</p>'
        '<p class="statutory-body">(b) The board provides—</p>'
        '<p class="statutory-body-1em">(1) the number of members shall not exceed the number set by rule;</p>'
        "<!-- field-end:statute --></div></body></html>"
    ).encode()


def test_node_scoped_single_occurrence_patch_edits_only_inside_the_target_node() -> None:
    # A single-occurrence TEXT_REPLACE targeting (b)(1) confines the edit to that
    # node: the FIRST "the number" inside (b)(1) is replaced (faithful amendatory
    # first-occurrence semantics), while subsection (a)'s identical "The number of
    # seats" — in a DIFFERENT node — is never touched (the §526 wrong-occurrence
    # guard). A whole-section string replace would have hit (a)'s occurrence first.
    doc = parse_usc_title_document(_section78_repeated_anchor_htm(), title=11, year="2018")
    section = doc.section_by_number("78")
    assert section is not None
    op = LegalOperation(
        op_id="repeated-anchor-replace",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("title", "11"), ("section", "78"), ("subsection", "b"), ("paragraph", "1"))
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="the number", occurrence=0),
            replacement="the count",
        ),
    )
    outcome = _materialize_one(op, section.statutory_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    # Subsection (a) is in a different node: its "The number of seats" is untouched.
    assert "(a) The number of seats is fixed." in materialized
    # Inside (b)(1) the first occurrence is replaced; the second stays (a multi-
    # occurrence edit would be lowered as a separate op per occurrence).
    assert "(1) the count of members shall not exceed the number set by rule;" in materialized


def test_heading_body_duplicate_anchor_patch_edits_body_occurrence_only() -> None:
    before = (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b"<title>T23</title><!-- AUTHORITIES-USC-TITLE-ENUM:23 --></head><body><div>"
        b"<!-- expcite:TITLE 23!@!CHAPTER 1!@!Sec. 109 -->"
        b'<!-- field-start:head --><h3 class="section-head">&sect;109. Standards</h3>'
        b"<!-- field-end:head --><!-- field-start:statute -->"
        b'<p class="statutory-body">(o) Compliance With State Laws for Non-NHS '
        b"Projects.&mdash;Projects shall be designed under State standards.</p>"
        b"<!-- field-end:statute --></div></body></html>"
    )
    doc = parse_usc_title_document(before, title=23, year="2020")
    section = doc.section_by_number("109")
    assert section is not None
    op = LegalOperation(
        op_id="heading-body-duplicate-anchor",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "23"), ("section", "109"), ("subsection", "o"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Projects", occurrence=1),
            replacement="(A) In general.—Projects",
        ),
        provenance_tags=(HEADING_BODY_DUPLICATE_ANCHOR_OCCURRENCE_PROVENANCE,),
    )

    outcome = _materialize_one(op, section.statutory_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    assert "Non-NHS Projects.—(A) In general.—Projects shall be designed" in materialized
    assert "Non-NHS (A) In general" not in materialized


def test_definition_body_anchor_lowering_selects_body_occurrence_with_source_witness() -> None:
    """A typed Definitions parent keeps a repeated short term's label intact."""
    def _plaw(heading: str) -> bytes:
        return (
            '<lawDoc xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
            '<congress>99</congress><docNumber>901</docNumber>'
            '<approvedDate>2024-01-01</approvedDate></meta><main>'
            '<section identifier="/us/pl/99/901/s1"><num>(1)</num>'
            '<paragraph identifier="/us/pl/99/901/s1/1" role="instruction">'
            '<num>(1)</num>'
            f'<heading>{heading}</heading>'
            '<chapeau><ref href="/us/usc/t99/s7/3">Section 7(3) of title 99, '
            'United States Code</ref>, <amendingAction type="amend">is amended—'
            '</amendingAction></chapeau>'
            '<subparagraph identifier="/us/pl/99/901/s1/1/A">'
            '<num>(A)</num><content>by '
            '<amendingAction type="delete">striking</amendingAction> '
            '“<quotedText>regional center</quotedText>” and '
            '<amendingAction type="insert">inserting</amendingAction> '
            '“<quotedText>manufacturing extension center</quotedText>”.'
            '</content></subparagraph></paragraph></section></main></lawDoc>'
        ).encode()

    lowered = lower_plaw_amendatory(
        _plaw("Definitions.—"),
        statute_id="PL 99-901",
        enacted="2024-01-01",
        proof_title="99",
    )
    instruction = lowered.instructions[0]
    assert instruction.operation is not None
    patch = instruction.operation.text_patch
    assert patch is not None
    assert patch.selector.occurrence == 1
    assert RULE_DEFINITION_BODY_ANCHOR_OCCURRENCE in instruction.operation.provenance_tags
    assert instruction.finding is not None
    assert instruction.finding.rule_id == RULE_DEFINITION_BODY_ANCHOR_OCCURRENCE

    paragraph_texts = (
        ("1", "(1) Introductory text."),
        (
            "3",
            '(3) The term "regional center for transfer" means a regional center '
            "for transfer technology.",
        ),
    )
    paragraphs = tuple(
        UscStatutoryParagraph(
            indent_depth=0,
            css_class="",
            text=text,
            source_parent_path=(("paragraph", label),),
        )
        for label, text in paragraph_texts
    )
    section = UscSection(
        title=99,
        section="7",
        heading="",
        address=LegalAddress(path=(("title", "99"), ("section", "7"))),
        statutory_text=" ".join(text for _label, text in paragraph_texts),
        source_credit_raw="",
        repealed=False,
        paragraphs=paragraphs,
    )
    outcome = _materialize_one(
        instruction.operation,
        section.statutory_text,
        before_section=section,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert '"regional center for transfer"' in materialized
    assert "means a manufacturing extension center for transfer technology" in materialized

    # Nearby non-definition heading: the same repeated anchor keeps the ordinary
    # first-occurrence selector because the typed source witness is absent.
    negative = lower_plaw_amendatory(
        _plaw("Terms.—"),
        statute_id="PL 99-901",
        enacted="2024-01-01",
        proof_title="99",
    ).instructions[0]
    assert negative.operation is not None
    negative_patch = negative.operation.text_patch
    assert negative_patch is not None
    assert negative_patch.selector.occurrence == 0
    assert RULE_DEFINITION_BODY_ANCHOR_OCCURRENCE not in negative.operation.provenance_tags


def test_article_variant_text_anchor_recovery_edits_unique_located_node_anchor() -> None:
    before = (
        '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        "<title>T23</title><!-- AUTHORITIES-USC-TITLE-ENUM:23 --></head><body><div>"
        "<!-- expcite:TITLE 23!@!CHAPTER 1!@!Sec. 126 -->"
        '<!-- field-start:head --><h3 class="section-head">&sect;126. Transferability</h3>'
        "<!-- field-end:head --><!-- field-start:statute -->"
        '<p class="statutory-body">(b) Application to Certain Set-asides.—</p>'
        '<p class="statutory-body-1em">(2) Funds transferred by States.—Funds '
        "transferred by a State under this section of the funding reserved for "
        "the State under section 133(h) for a fiscal year may only come from "
        "eligible funds.</p>"
        "<!-- field-end:statute --></div></body></html>"
    ).encode()
    doc = parse_usc_title_document(before, title=23, year="2020")
    section = doc.section_by_number("126")
    assert section is not None
    op = LegalOperation(
        op_id="article-variant-anchor",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("title", "23"),
                ("section", "126"),
                ("subsection", "b"),
                ("paragraph", "2"),
            )
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(
                match_text="reserved for a State under section 133(h) for a fiscal year may"
            ),
            replacement="set aside for a State under section 133(h) for a fiscal year—(A) may",
        ),
    )
    recoveries: list[USDryRunTextAnchorRecovery] = []

    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
        text_anchor_recoveries=recoveries,
    )

    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    assert (
        "funding set aside for a State under section 133(h) for a fiscal year—(A) may"
        in materialized
    )
    assert "reserved for the State" not in materialized
    assert len(recoveries) == 1
    recovery = recoveries[0]
    assert recovery.op_id == "article-variant-anchor"
    assert recovery.original_match_text == (
        "reserved for a State under section 133(h) for a fiscal year may"
    )
    assert recovery.recovered_match_text == (
        "reserved for the State under section 133(h) for a fiscal year may"
    )
    assert recovery.to_jsonable()["rule_id"] == (
        US_DRY_RUN_RECOVERED_TEXT_ANCHOR_ARTICLE_VARIANT_RULE_ID
    )


def test_article_variant_text_anchor_recovery_refuses_ambiguous_variant() -> None:
    before = (
        '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        "<title>T23</title><!-- AUTHORITIES-USC-TITLE-ENUM:23 --></head><body><div>"
        "<!-- expcite:TITLE 23!@!CHAPTER 1!@!Sec. 126 -->"
        '<!-- field-start:head --><h3 class="section-head">&sect;126. Transferability</h3>'
        "<!-- field-end:head --><!-- field-start:statute -->"
        '<p class="statutory-body">(b) Application.—</p>'
        '<p class="statutory-body-1em">(2) first reserved for the State under '
        "section 133(h) for a fiscal year may apply; second reserved for the "
        "State under section 133(h) for a fiscal year may apply.</p>"
        "<!-- field-end:statute --></div></body></html>"
    ).encode()
    doc = parse_usc_title_document(before, title=23, year="2020")
    section = doc.section_by_number("126")
    assert section is not None
    op = LegalOperation(
        op_id="article-variant-ambiguous",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("title", "23"),
                ("section", "126"),
                ("subsection", "b"),
                ("paragraph", "2"),
            )
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(
                match_text="reserved for a State under section 133(h) for a fiscal year may"
            ),
            replacement="set aside for a State under section 133(h) for a fiscal year—(A) may",
        ),
    )
    recoveries: list[USDryRunTextAnchorRecovery] = []

    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
        text_anchor_recoveries=recoveries,
    )

    assert isinstance(outcome, USDryRunRefusal)
    assert outcome.rule_id == US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID
    assert recoveries == []


def test_apostrophe_variant_text_anchor_recovery_edits_unique_target_node() -> None:
    # Real USLM/USC witness shape: the Public Law operand uses a curly
    # apostrophe (``officer’s``), while the annual USC source node uses ASCII
    # ``officer's``.  Only the already-resolved subsection is eligible for this
    # representation recovery, and the observation remains typed.
    before = (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b"<title>T10</title><!-- AUTHORITIES-USC-TITLE-ENUM:10 --></head><body><div>"
        b"<!-- expcite:TITLE 10!@!CHAPTER 1!@!Sec. 7448 -->"
        b'<!-- field-start:head --><h3 class="section-head">&sect;7448. Academy</h3>'
        b"<!-- field-end:head --><!-- field-start:statute -->"
        b'<p class="statutory-body">(b) In this section, the officer\'s term is fixed.</p>'
        b'<p class="statutory-body-1em">(1) The term applies to the Academy.</p>'
        b"<!-- field-end:statute --></div></body></html>"
    )
    doc = parse_usc_title_document(before, title=10, year="2020")
    section = doc.section_by_number("7448")
    assert section is not None
    op = LegalOperation(
        op_id="apostrophe-variant-anchor",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("title", "10"), ("section", "7448"), ("subsection", "b"))
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="officer’s"),
            replacement="cadet’s",
        ),
    )
    recoveries: list[USDryRunTextAnchorRecovery] = []
    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
        text_anchor_recoveries=recoveries,
    )
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    assert "the cadet’s term" in materialized
    assert len(recoveries) == 1
    recovery = recoveries[0]
    assert recovery.recovered_match_text == "officer's"
    assert recovery.reason_code == "apostrophe_variant_unique"
    assert recovery.to_jsonable()["rule_id"] == (
        US_DRY_RUN_RECOVERED_TEXT_ANCHOR_APOSTROPHE_VARIANT_RULE_ID
    )


def test_apostrophe_variant_text_anchor_recovery_refuses_ambiguous_variant() -> None:
    before = (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b"<title>T10</title><!-- AUTHORITIES-USC-TITLE-ENUM:10 --></head><body><div>"
        b"<!-- expcite:TITLE 10!@!CHAPTER 1!@!Sec. 7448 -->"
        b'<!-- field-start:head --><h3 class="section-head">&sect;7448. Academy</h3>'
        b"<!-- field-end:head --><!-- field-start:statute -->"
        b'<p class="statutory-body">(b) The officer\'s term and officer\'s rank are fixed.</p>'
        b'<p class="statutory-body-1em">(1) The term applies to the Academy.</p>'
        b"<!-- field-end:statute --></div></body></html>"
    )
    doc = parse_usc_title_document(before, title=10, year="2020")
    section = doc.section_by_number("7448")
    assert section is not None
    op = LegalOperation(
        op_id="apostrophe-variant-ambiguous",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("title", "10"), ("section", "7448"), ("subsection", "b"))
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="officer’s"),
            replacement="cadet’s",
        ),
    )
    recoveries: list[USDryRunTextAnchorRecovery] = []
    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
        text_anchor_recoveries=recoveries,
    )
    assert isinstance(outcome, USDryRunRefusal)
    assert outcome.rule_id == US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID
    assert recoveries == []


def test_node_scoped_each_place_patch_with_repeated_anchor_replaces_every_node_occurrence() -> None:
    # An each-place patch (occurrence == -1) is unambiguous by construction: it
    # replaces EVERY occurrence of the anchor inside the located node, and only that
    # node (subsection (a)'s "the number" is untouched).
    doc = parse_usc_title_document(_section78_repeated_anchor_htm(), title=11, year="2018")
    section = doc.section_by_number("78")
    assert section is not None
    op = LegalOperation(
        op_id="repeated-anchor-each-place",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("title", "11"), ("section", "78"), ("subsection", "b"), ("paragraph", "1"))
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="the number", occurrence=-1),
            replacement="the count",
        ),
    )
    outcome = _materialize_one(op, section.statutory_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    # (a)'s "The number of seats" is untouched; (b)(1)'s two anchors both relabelled.
    assert "The number of seats is fixed." in materialized
    assert "the count of members shall not exceed the count set by rule;" in materialized


def test_subsection_each_place_patch_reaches_parent_and_child_nodes() -> None:
    """An each-place amendment owns the complete named subsection subtree."""
    section = synthetic_usc_section(
        title=10,
        section="1044e",
        text=(
            "(a) An outside token remains. "
            "(b) The parent token appears once. "
            "(1) The child token appears twice: token."
        ),
    )
    nodes, _findings = split_statutory_subsections(section)
    node_overrides = {_subsection_segments(node.address): node.text for node in nodes}
    op = LegalOperation(
        op_id="subsection-each-place-parent-and-child",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("title", "10"),
                ("section", "1044e"),
                ("subsection", "b"),
            )
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="token", occurrence=-1),
            replacement="term",
        ),
    )
    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert "(a) An outside token remains." in materialized
    assert "(b) The parent term appears once." in materialized
    assert "(1) The child term appears twice: term." in materialized


def test_unlocated_subsection_last_occurrence_patch_does_not_fallback_to_section_final_period() -> None:
    # F3 §3505 shape: a terminal-punctuation edit targeting a subparagraph whose
    # node cannot be located must not rewrite the whole section's rightmost period.
    # ``occurrence=-1`` + ``occurrence_mode="Last"`` means the target node's terminal
    # punctuation, not true each-place over the section.
    op = LegalOperation(
        op_id="subparagraph-e-last-period",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("title", "50"),
                ("section", "3505"),
                ("subsection", "a"),
                ("paragraph", "1"),
                ("subparagraph", "E"),
            )
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(
                match_text=".",
                occurrence=-1,
                occurrence_mode="Last",
            ),
            replacement="; and",
        ),
    )
    before = (
        "(E) coordinate with applicable law. "
        "(F) submit a plan that shall take effect."
    )

    outcome = _materialize_one(op, before)

    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, disposition = outcome
    assert materialized == ""
    assert signal_rule_id == US_DRY_RUN_RESIDUAL_SUBSECTION_NODE_NOT_LOCATED_RULE_ID
    assert disposition == DISPOSITION_LAWVM_WRONG


def test_subtree_last_occurrence_patch_edits_rightmost_descendant_once() -> None:
    # If the target subtree is proven, ``Last`` can still be honored inside that
    # subtree. It edits the rightmost descendant occurrence once, not every period
    # under the paragraph and not the section-final period outside the paragraph.
    section = synthetic_usc_section(
        title=50,
        section="3505",
        text=(
            "(1) The plan shall include— "
            "(A) coordination with agencies. "
            "(B) consultation with partners. "
            "(2) The plan shall take effect."
        ),
    )
    nodes, _ = split_statutory_subsections(section)
    node_overrides: dict[tuple[tuple[str, str], ...], str] = {
        _subsection_segments(n.address): n.text for n in nodes
    }
    op = LegalOperation(
        op_id="paragraph-1-last-period",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("title", "50"), ("section", "3505"), ("paragraph", "1"))
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(
                match_text=".",
                occurrence=-1,
                occurrence_mode="Last",
            ),
            replacement="; and",
        ),
    )

    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
    )

    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert "(A) coordination with agencies." in materialized
    assert "(B) consultation with partners; and" in materialized
    assert "(2) The plan shall take effect." in materialized


def test_through_tail_patch_can_span_target_heading_into_descendant() -> None:
    # PL 116-75 §2(2)(B) / 40:6121 witness: the left anchor lives in subsection
    # (b)'s heading, while the right anchor "Duties under" lives in paragraph
    # (1). The bounded through-tail op is target-subtree scoped, not just the
    # immediate node's own text and not the whole section.
    section = synthetic_usc_section(
        title=40,
        section="6121",
        text=(
            "(a) Authority.—The Marshal may act. "
            "(b) Additional Requirements.— "
            "(1) Authorization to carry firearms.—Duties under subsection "
            "shall be authorized in writing. "
            "(2) Written notice shall be retained."
        ),
    )
    nodes, _ = split_statutory_subsections(section)
    node_overrides: dict[tuple[tuple[str, str], ...], str] = {
        _subsection_segments(n.address): n.text for n in nodes
    }
    op = LegalOperation(
        op_id="through-subtree",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("title", "40"), ("section", "6121"), ("subsection", "b"))
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(
                match_text="Additional Requirements",
                end_match_text="Duties under",
            ),
            replacement="Authorization To Carry Firearms—Duties under",
        ),
        provenance_tags=("us_amendatory", RULE_STRIKE_INSERT_THROUGH_TAIL),
    )

    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
    )

    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert "Additional Requirements Related to Subsection" not in materialized
    assert "(1) Authorization to carry firearms.—" not in materialized
    assert (
        "(b) Authorization To Carry Firearms—Duties under subsection "
        "shall be authorized in writing."
    ) in materialized
    assert "(2) Written notice shall be retained." in materialized


def test_open_tail_patch_removes_typed_descendants_but_preserves_next_sibling() -> None:
    """An open-ended tail owns the target subtree, not the enclosing section.

    This is the synthetic witness for the PL 118-31 §1411(e)(2)(B)(ii) shape:
    paragraph (2)'s child list is part of ``all that follows``, while paragraph
    (3) is a later sibling and must survive.
    """
    section = synthetic_usc_section(
        title=50,
        section="98g",
        text=(
            "(a) Materials.— (1) Keep this paragraph. "
            "(2) Replace from here— (A) old branch. (B) old branch. "
            "(3) Later paragraph survives."
        ),
    )
    nodes, findings = split_statutory_subsections(section)
    assert findings == []
    node_overrides = {_subsection_segments(n.address): n.text for n in nodes}
    op = LegalOperation(
        op_id="open-tail-subtree",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("title", "50"),
                ("section", "98g"),
                ("subsection", "a"),
                ("paragraph", "2"),
            )
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Replace from here—"),
            replacement="New paragraph body.",
        ),
        provenance_tags=("us_amendatory", RULE_STRIKE_INSERT_TAIL),
    )

    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
    )

    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert "New paragraph body." in materialized
    assert "old branch" not in materialized
    assert "(3) Later paragraph survives." in materialized


def test_insert_after_subsection_splices_after_unlabeled_tail_descendant() -> None:
    # PL 117-58 §11513 / 23:313 witness: subsection (f)'s final legal text is an
    # unlabeled tail paragraph after paragraphs (1) and (2). "Inserting after
    # subsection (f)" must splice after that tail, not between paragraph (2) and
    # the tail.
    section = synthetic_usc_section(
        title=23,
        section="313",
        text=(
            "(f) Limitation.—If the Secretary determines that— "
            "(1) a country is a party to an agreement, and "
            "(2) the country has violated the agreement, "
            "the waiver provisions shall not apply to products "
            "produced in that foreign country. "
            "(g) Application.—The requirements apply."
        ),
    )
    nodes, _ = split_statutory_subsections(section)
    node_overrides: dict[tuple[tuple[str, str], ...], str] = {
        _subsection_segments(n.address): n.text for n in nodes
    }
    op = LegalOperation(
        op_id="insert-after-f",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("title", "23"), ("section", "313"))),
        anchor=LegalAddress(
            path=(("title", "23"), ("section", "313"), ("subsection", "f"))
        ),
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="g",
            text="(g) Waivers.—Not less than 15 days before issuing a waiver.",
        ),
    )

    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
    )

    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert (
        "the waiver provisions shall not apply to products produced "
        "in that foreign country. (g) Waivers.—"
    ) in materialized


def test_lowered_insert_after_paragraph_splices_before_unlabeled_tail() -> None:
    # A source ``statutory-body-block`` flush node is a typed continuation after
    # paragraph (2), not part of paragraph (2)'s structural span.  The lowerer's
    # explicit INSERT_NODE_AFTER witness therefore places a new paragraph (3)
    # before that tail.  Direct callers without the witness keep the historical
    # full-subtree behavior pinned by the neighboring regression.
    paragraphs = (
        UscStatutoryParagraph(0, "statutory-body", "(b) Defined—"),
        UscStatutoryParagraph(1, "statutory-body-1em", "(1) First item;"),
        UscStatutoryParagraph(1, "statutory-body-1em", "(2) Second item—"),
        UscStatutoryParagraph(2, "statutory-body-2em", "(A) First branch;"),
        UscStatutoryParagraph(2, "statutory-body-2em", "(B) Second branch;"),
        UscStatutoryParagraph(1, "statutory-body-block", "or attempts to do so."),
        UscStatutoryParagraph(0, "statutory-body", "(c) Next."),
    )
    section = UscSection(
        title=18,
        section="2242-synthetic-tail",
        heading="",
        address=LegalAddress(
            path=(("title", "18"), ("section", "2242-synthetic-tail"))
        ),
        statutory_text=" ".join(p.text for p in paragraphs),
        source_credit_raw="",
        repealed=False,
        paragraphs=paragraphs,
    )
    anchor = LegalAddress(
        path=(
            ("title", "18"),
            ("section", "2242-synthetic-tail"),
            ("subsection", "b"),
            ("paragraph", "2"),
        )
    )
    operation = LegalOperation(
        op_id="insert-before-flush-tail",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(
                ("title", "18"),
                ("section", "2242-synthetic-tail"),
                ("paragraph", "3"),
            )
        ),
        anchor=anchor,
        payload=IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="3",
            text="(3) Inserted item;",
        ),
        witness_rule_id=RULE_INSERT_NODE_AFTER,
    )
    node_overrides = {
        _subsection_segments(node.address): node.text
        for node in split_statutory_subsections(section)[0]
    }
    observations: list[USDryRunInsertAfterUnlabeledTailObservation] = []
    outcome = _materialize_one(
        operation,
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
        insert_after_tail_observations=observations,
    )

    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert (
        "(2) Second item— (A) First branch; (B) Second branch; "
        "(3) Inserted item; or attempts to do so."
        in materialized
    )
    assert (
        "(2) Second item— (A) First branch; (B) Second branch; "
        "or attempts to do so. (3) Inserted item;"
        not in materialized
    )
    assert len(observations) == 1
    observation = observations[0]
    assert (
        observation.rule_id
        == US_DRY_RUN_INSERT_AFTER_NODE_BEFORE_UNLABELED_TAIL_RULE_ID
    )
    assert observation.preserved_tail == "or attempts to do so."


def test_build_reports_insert_after_tail_observation_on_synthetic_window() -> None:
    # Full Acquire→Parse→Lower→Replay→Compare witness for the same source shape.
    # The synthetic Public Law supplies the typed INSERT_NODE_AFTER operation; the
    # annual-edition HTML supplies a real ``statutory-body-block`` flush node.
    def _htm(*, include_insert: bool) -> bytes:
        inserted = (
            '<p class="statutory-body-1em">(3) Inserted item.</p>'
            if include_insert
            else ""
        )
        return (
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Title 18 '
            'tail witness</title><!-- AUTHORITIES-USC-TITLE-ENUM:18 --></head><body><div>'
            '<!-- expcite:TITLE 18!@!CHAPTER 1!@!Sec. 2242 -->'
            '<h3 class="section-head">&sect;2242. Tail witness</h3>'
            '<!-- field-start:statute -->'
            '<p class="statutory-body-1em">(1) First item.</p>'
            '<p class="statutory-body-1em">(2) Second item—</p>'
            '<p class="statutory-body-2em">(A) First branch;</p>'
            '<p class="statutory-body-2em">(B) Second branch;</p>'
            + inserted
            + '<p class="statutory-body-block">or attempts to do so.</p>'
            '<!-- field-end:statute -->'
            '<!-- field-start:sourcecredit --><p class="source-credit">'
            '(Synthetic source.)</p><!-- field-end:sourcecredit -->'
            '</div></body></html>'
        ).encode("utf-8")

    plaw = (
        '<lawDoc xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        '<congress>117</congress><docNumber>900</docNumber>'
        '<approvedDate>2021-01-01</approvedDate></meta><main>'
        '<section identifier="/us/pl/117/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t18/s2242">Section 2242 of title 18, United '
        'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        'by <amendingAction type="insert">inserting</amendingAction> after paragraph '
        '(2) the following new paragraph:<quotedContent><paragraph><num value="3">'
        '“(3) </num><content>Inserted item.</content></paragraph></quotedContent>.'
        '</content></section></main></lawDoc>'
    ).encode()
    before = _htm(include_insert=False)
    after = _htm(include_insert=True)
    report = build_us_dry_run(
        before_htm=before,
        after_htm=after,
        plaw_blobs={"PL 117-900": plaw},
        title=18,
        before_year="2020",
        after_year="2021",
    )
    row = {item.section_key: item for item in report.rows}["18:2242"]
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    branch_end = row.materialized_text.index("(B) Second branch;")
    inserted_at = row.materialized_text.index("(3) Inserted item.")
    tail_at = row.materialized_text.index("or attempts to do so.")
    assert branch_end < inserted_at < tail_at
    assert "(B) Second branch; or attempts" not in row.materialized_text
    assert len(report.insert_after_tail_observations) == 1
    assert (
        report.insert_after_tail_observations[0].rule_id
        == US_DRY_RUN_INSERT_AFTER_NODE_BEFORE_UNLABELED_TAIL_RULE_ID
    )
    assert report.summary()["insert_after_tail_observation_count"] == 1
    assert len(report.to_jsonable()["insert_after_tail_observations"]) == 1


def test_build_lowers_adding_after_subsection_as_source_ordered_insert() -> None:
    # Full synthetic Acquire→Parse→Lower→Replay→Compare witness for the USLM
    # ``adding after subsection`` spelling.  The after edition places the typed
    # payload between the cited predecessor and its next sibling; a generic
    # add-at-end lowering would leave it after that sibling.
    def _htm(*, include_insert: bool) -> bytes:
        inserted = (
            '<p class="statutory-body-1em">(c) Added subsection.</p>'
            if include_insert
            else ""
        )
        return (
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Title 18 '
            'subsection placement witness</title><!-- AUTHORITIES-USC-TITLE-ENUM:18 -->'
            '</head><body><div>'
            '<!-- expcite:TITLE 18!@!CHAPTER 113!@!Sec. 2243 -->'
            '<h3 class="section-head">&sect;2243. Placement witness</h3>'
            '<!-- field-start:statute -->'
            '<p class="statutory-body-1em">(a) Existing first subsection.</p>'
            '<p class="statutory-body-1em">(b) Existing predecessor.</p>'
            + inserted
            + '<p class="statutory-body-1em">(d) Existing next sibling.</p>'
            '<!-- field-end:statute -->'
            '<!-- field-start:sourcecredit --><p class="source-credit">'
            '(Synthetic source.)</p><!-- field-end:sourcecredit -->'
            '</div></body></html>'
        ).encode("utf-8")

    plaw = (
        b'<lawDoc xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        b'<congress>117</congress><docNumber>901</docNumber>'
        b'<approvedDate>2021-01-01</approvedDate></meta><main>'
        b'<section identifier="/us/pl/117/901/s1"><num value="1">SEC. 1. </num>'
        b'<content><ref href="/us/usc/t18/s2243">Section 2243 of title 18, United '
        b'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        b'by <amendingAction type="add">adding</amendingAction> after subsection (b) '
        b'the following new subsection:<quotedContent><subsection><num value="c">'
        b'(c) </num><content>Added subsection.</content></subsection>'
        b'</quotedContent>.</content>'
        b'</section></main></lawDoc>'
    )
    report = build_us_dry_run(
        before_htm=_htm(include_insert=False),
        after_htm=_htm(include_insert=True),
        plaw_blobs={"PL 117-901": plaw},
        title=18,
        before_year="2020",
        after_year="2021",
    )
    row = {item.section_key: item for item in report.rows}["18:2243"]
    assert row.row_status is USDryRunRowStatus.AGREE
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert row.disposition == ""
    assert row.materialized_text.index("(b) Existing predecessor.") < row.materialized_text.index(
        "(c) Added subsection."
    ) < row.materialized_text.index("(d) Existing next sibling.")


def test_section_level_insert_with_plain_text_payload_still_materializes() -> None:
    # An INSERT whose target IS the section (add-at-end of the section body) remains
    # representable: the payload is appended. Only sub-section targets are refused.
    op = LegalOperation(
        op_id="synthetic-section-insert",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("title", "99"), ("section", "10"))),
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="b", text="(b) Added subsection."),
    )
    outcome = _materialize_one(op, "Section 10 body.")
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    assert materialized == "Section 10 body. (b) Added subsection."


# ---------------------------------------------------------------------------
# Structural materialization at sub-section granularity (strike / insert / renumber)
# ---------------------------------------------------------------------------


def test_strike_subsection_repeal_removes_the_node_and_recomposes() -> None:
    # "by striking subsection (b)" -> remove subsection (b) (and its paragraphs)
    # from the section text; subsection (a) survives verbatim.
    section = _section77_before()
    op = LegalOperation(
        op_id="strike-subsection-b",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("title", "11"), ("section", "77"), ("subsection", "b"))),
    )
    outcome = _materialize_one(op, section.statutory_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    assert "first subsection mentions a 15-year" in materialized
    assert "second subsection has paragraphs" not in materialized
    assert "the first paragraph mentions a 15-year" not in materialized
    assert "the second paragraph stands alone" not in materialized


def test_strike_subsection_of_an_absent_node_is_refused_not_a_wrong_deletion() -> None:
    # A strike of a sub-section node NOT present in the before edition (introduced
    # by an un-lowered sibling op, or a conditional/sunset strike) is a no-op
    # against the before text — a typed refusal, never a wrong (over-broad) deletion
    # that would tank the section's other ops.
    section = _section77_before()
    op = LegalOperation(
        op_id="strike-absent-subsection-z",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("title", "11"), ("section", "77"), ("subsection", "z"))),
    )
    outcome = _materialize_one(op, section.statutory_text, before_section=section)
    assert isinstance(outcome, USDryRunRefusal)
    assert outcome.rule_id == US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID


def test_redesignate_of_an_absent_from_node_is_refused_not_a_section_tanking_residual() -> None:
    # "redesignating paragraph (z) as (y)" where (z) is NOT present in the before
    # edition (introduced by an un-lowered sibling op, or already moved). Relabelling
    # an absent node is a no-op against the before text: a typed REFUSAL (mirroring
    # the REPEAL absent-node refusal), never a lawvm_wrong residual that would tank a
    # sibling op's correct materialization of the same section.
    section = _section77_before()
    op = LegalOperation(
        op_id="redesignate-absent-paragraph-z",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(
            path=(("title", "11"), ("section", "77"), ("subsection", "b"), ("paragraph", "z"))
        ),
        destination=LegalAddress(
            path=(("title", "11"), ("section", "77"), ("subsection", "b"), ("paragraph", "y"))
        ),
    )
    outcome = _materialize_one(op, section.statutory_text, before_section=section)
    assert isinstance(outcome, USDryRunRefusal)
    assert outcome.rule_id == US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID
    # The refusal embeds the offending absent enumerator (self-evidencing).
    assert "(z)" in outcome.message


def test_text_replace_against_an_absent_anchor_is_refused_not_a_section_tanking_residual() -> None:
    # A whole-section TEXT_REPLACE whose match anchor is absent from the section's
    # before edition is refused (mirroring REPEAL), not emitted as a section-tanking
    # lawvm_wrong residual. The target node the op edits is simply not present here.
    op = LegalOperation(
        op_id="text-replace-absent-anchor",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "10"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="anchor-not-in-this-section", occurrence=0),
            replacement="whatever",
        ),
    )
    outcome = _materialize_one(op, "Section 10 body with a 15-year period.")
    assert isinstance(outcome, USDryRunRefusal)
    assert outcome.rule_id == US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID
    assert "anchor-not-in-this-section" in outcome.message


def test_present_node_text_replace_still_materializes_normally() -> None:
    # Guard: the absent-target refusal must NOT swallow a PRESENT-anchor edit. A
    # TEXT_REPLACE whose anchor IS in the section still materializes (no refusal).
    op = LegalOperation(
        op_id="text-replace-present-anchor",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "10"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="15-year", occurrence=0),
            replacement="19-year",
        ),
    )
    outcome = _materialize_one(op, "Section 10 body with a 15-year period.")
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    assert materialized == "Section 10 body with a 19-year period."


def test_absent_anchor_op_refusal_does_not_corrupt_a_sibling_ops_correct_materialization() -> None:
    # End-to-end de-corruption proof. Two window laws touch section 10:
    #   PL 99-5 strikes "15-year" -> "19-year"      (reaches the oracle's after text)
    #   PL 99-6 strikes "97-year" -> "98-year"      (anchor ABSENT in this window)
    # Composed in source order, PL 99-6's absent-anchor op is REFUSED (not composed),
    # so PL 99-5's correct materialization survives and the section AGREES. Before
    # this fix PL 99-6 emitted a match-text-not-found residual that broke the loop and
    # tanked the whole section into an empty lawvm_wrong residual (the corruption).
    pl5 = _plaw_bytes_strike_insert(
        congress=99, number=5, title=99, section="10", struck="15-year", inserted="19-year"
    )
    pl6 = _plaw_bytes_strike_insert(
        congress=99, number=6, title=99, section="10", struck="97-year", inserted="98-year"
    )
    report = _build({"PL 99-5": pl5, "PL 99-6": pl6})
    rows = {row.section_key: row for row in report.rows}
    assert "99:10" in rows
    row = rows["99:10"]
    # The section materializes correctly and AGREES with the oracle (de-corrupted).
    assert row.row_status == "agree", f"expected agree, got {row.row_status}/{row.rule_id}"
    assert row.rule_id == US_DRY_RUN_SECTION_AGREES_RULE_ID
    assert "19-year" in row.materialized_text
    assert "15-year" not in row.materialized_text
    # The absent-anchor op surfaces as a visible typed refusal (refuse, not repair).
    refusal_rules = {r.rule_id for r in report.refusals}
    assert US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID in refusal_rules


def test_insert_node_after_a_paragraph_splices_payload_after_the_anchor_node() -> None:
    # An INSERT anchored at subsection (b) paragraph (1) splices the payload
    # immediately AFTER that node's span (not at the section end).
    section = _section77_before()
    op = LegalOperation(
        op_id="insert-node-after-b1",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("title", "11"), ("section", "77"))),
        anchor=LegalAddress(
            path=(("title", "11"), ("section", "77"), ("subsection", "b"), ("paragraph", "1"))
        ),
        payload=IRNode(kind=IRNodeKind.PARAGRAPH, label="1A", text="(1A) a spliced paragraph;"),
    )
    outcome = _materialize_one(op, section.statutory_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    # The spliced node sits between paragraph (1) and paragraph (2).
    one = materialized.index("first paragraph mentions a 15-year window;")
    spliced = materialized.index("(1A) a spliced paragraph;")
    two = materialized.index("second paragraph stands alone.")
    assert one < spliced < two


def test_insert_node_after_subsection_binds_repeated_flush_tail_to_anchor() -> None:
    # Two sibling subsections carry the same unlabeled ``or attempts`` flush
    # continuation.  The anchor's typed source path must select the occurrence
    # after subsection (b), not the first equal string in subsection (a).
    paragraphs = (
        UscStatutoryParagraph(0, "statutory-body", "(a) First subsection—"),
        UscStatutoryParagraph(1, "statutory-body-1em", "(1) First item;"),
        UscStatutoryParagraph(1, "statutory-body-block", "or attempts to do so."),
        UscStatutoryParagraph(0, "statutory-body", "(b) Second subsection—"),
        UscStatutoryParagraph(1, "statutory-body-1em", "(1) Second item;"),
        UscStatutoryParagraph(1, "statutory-body-block", "or attempts to do so."),
        UscStatutoryParagraph(0, "statutory-body", "(d) Following subsection."),
    )
    section = UscSection(
        title=18,
        section="2243-repeated-tail",
        heading="",
        address=LegalAddress(
            path=(
                ("title", "18"),
                ("section", "2243-repeated-tail"),
            )
        ),
        statutory_text=" ".join(p.text for p in paragraphs),
        source_credit_raw="",
        repealed=False,
        paragraphs=paragraphs,
    )
    operation = LegalOperation(
        op_id="insert-after-subsection-b-repeated-tail",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(
                ("title", "18"),
                ("section", "2243-repeated-tail"),
                ("subsection", "c"),
            )
        ),
        anchor=LegalAddress(
            path=(
                ("title", "18"),
                ("section", "2243-repeated-tail"),
                ("subsection", "b"),
            )
        ),
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="c",
            text="(c) Inserted subsection.",
        ),
        witness_rule_id=RULE_INSERT_NODE_AFTER,
    )
    node_overrides = {
        _subsection_segments(node.address): node.text
        for node in split_statutory_subsections(section)[0]
    }
    outcome = _materialize_one(
        operation,
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    first_tail_at = materialized.index("or attempts to do so.")
    inserted_at = materialized.index("(c) Inserted subsection.")
    second_tail_at = materialized.index("or attempts to do so.", first_tail_at + 1)
    following_at = materialized.index("(d) Following subsection.")
    assert first_tail_at < second_tail_at < inserted_at < following_at


def test_same_wave_paragraph_renumber_insert_replace_preserves_section_siblings() -> None:
    # Synthetic replay witness for PL 117-58 §12001(i)(1): paragraphs (4)/(5)
    # move to (5)/(6), a new (4) is inserted, and the now-(6) paragraph is
    # replaced.  The qualifier-aware lowerer must keep all three operations on
    # their child nodes, never replace subsection (a) with the final payload.
    paragraphs = (
        UscStatutoryParagraph(0, "statutory-body", "(a) Funding.—"),
        UscStatutoryParagraph(1, "statutory-body-1em", "(1) First."),
        UscStatutoryParagraph(1, "statutory-body-1em", "(2) Second."),
        UscStatutoryParagraph(1, "statutory-body-1em", "(3) Third."),
        UscStatutoryParagraph(1, "statutory-body-1em", "(4) Availability."),
        UscStatutoryParagraph(1, "statutory-body-1em", "(5) Old administrative costs."),
        UscStatutoryParagraph(0, "statutory-body", "(b) Contract Authority.—"),
    )
    section = UscSection(
        title=23,
        section="608-synthetic-chain",
        heading="",
        address=LegalAddress(
            path=(("title", "23"), ("section", "608-synthetic-chain"))
        ),
        statutory_text=" ".join(p.text for p in paragraphs),
        source_credit_raw="",
        repealed=False,
        paragraphs=paragraphs,
    )
    plaw = (
        b'<lawDoc xmlns="http://schemas.gpo.gov/xml/uslm"><meta><congress>117</congress>'
        b'<docNumber>902</docNumber><approvedDate>2021-11-15</approvedDate></meta><main>'
        b'<section identifier="/us/pl/117/902/s1"><num value="1">SEC. 1. </num>'
        b'<content><ref href="/us/usc/t23/s608/a">Section 608(a) of title 23, United '
        b'States Code</ref>, <amendingAction type="redesignate">redesignating</amendingAction> '
        b'paragraphs (4) and (5) as paragraphs (5) and (6), respectively;</content></section>'
        b'<section identifier="/us/pl/117/902/s2"><num value="2">SEC. 2. </num>'
        b'<content><ref href="/us/usc/t23/s608/a">Section 608(a) of title 23, United '
        b'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        b'by <amendingAction type="insert">inserting</amendingAction> after paragraph (3) '
        b'the following:<quotedContent><paragraph><num value="4">(4) </num>'
        b'<content>Limitation for certain projects.</content></paragraph></quotedContent>;</content>'
        b'</section>'
        b'<section identifier="/us/pl/117/902/s3"><num value="3">SEC. 3. </num>'
        b'<content><ref href="/us/usc/t23/s608/a">Section 608(a) of title 23, United '
        b'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        b'by <amendingAction type="delete">striking</amendingAction> paragraph (6) '
        b'(as so redesignated) and <amendingAction type="insert">inserting</amendingAction> '
        b'the following:<quotedContent><paragraph><num value="6">(6) </num>'
        b'<content>New administrative costs.</content></paragraph></quotedContent>.</content>'
        b'</section></main></lawDoc>'
    )
    lowered = lower_plaw_amendatory(plaw, statute_id="PL 117-902", proof_title="23")
    operations = lowered.operations()
    assert [operation.action for operation in operations] == [
        StructuralAction.RENUMBER,
        StructuralAction.RENUMBER,
        StructuralAction.INSERT,
        StructuralAction.REPLACE,
    ]
    assert str(operations[-1].target) == (
        "title:23/section:608/subsection:a/paragraph:6"
    )
    node_overrides = {
        _subsection_segments(node.address): node.text
        for node in split_statutory_subsections(section)[0]
    }
    running = section.statutory_text
    for operation in operations:
        outcome = _materialize_one(
            operation,
            running,
            before_section=section,
            node_overrides=node_overrides,
        )
        assert not isinstance(outcome, USDryRunRefusal), outcome
        running, signal_rule_id, disposition = outcome
        assert signal_rule_id == ""
        assert disposition == ""
    assert "(1) First." in running
    assert "(3) Third." in running
    assert "(4) Limitation for certain projects." in running
    assert "(6) New administrative costs." in running
    assert "(5) Old administrative costs." not in running
    assert "(b) Contract Authority.—" in running
    assert running.index("(3) Third.") < running.index(
        "(4) Limitation for certain projects."
    ) < running.index("(5) Availability.")


def test_insert_node_before_a_paragraph_prepends_payload_and_preserves_anchor_state() -> None:
    # BEFORE is a sibling splice, not an append to the anchor node. The inserted
    # payload must land ahead of paragraph (2), and a subsequent patch targeting
    # paragraph (2) must still see only that node's original span.
    section = _section77_before()
    anchor = LegalAddress(
        path=(
            ("title", "11"),
            ("section", "77"),
            ("subsection", "b"),
            ("paragraph", "2"),
        )
    )
    insert_op = LegalOperation(
        op_id="insert-before-b2",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("title", "11"), ("section", "77"), ("subsection", "b"))),
        anchor=anchor,
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text="(1A) inserted before the second paragraph.",
        ),
        witness_rule_id="us_amend_insert_node_before_unit",
    )
    node_overrides: dict[tuple[tuple[str, str], ...], str] = {}
    first = _materialize_one(
        insert_op,
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert not isinstance(first, USDryRunRefusal), first
    running, signal_rule_id, disposition = first
    assert signal_rule_id == ""
    assert disposition == ""
    inserted = running.index("(1A) inserted before the second paragraph.")
    anchor_pos = running.index("(2) the second paragraph stands alone.")
    assert inserted < anchor_pos

    patch_op = LegalOperation(
        op_id="patch-b2-after-before-insert",
        sequence=2,
        action=StructuralAction.TEXT_PATCH,
        target=anchor,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="the second paragraph stands alone."),
            replacement="the second paragraph was patched.",
        ),
    )
    second = _materialize_one(
        patch_op,
        running,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert not isinstance(second, USDryRunRefusal), second
    patched, signal_rule_id, disposition = second
    assert signal_rule_id == ""
    assert disposition == ""
    assert "(1A) inserted before the second paragraph." in patched
    assert "(2) the second paragraph was patched." in patched


def test_insert_node_before_refuses_an_occupied_payload_label() -> None:
    # An INSERT must not overwrite an existing sibling merely because the payload
    # reuses its label. This is a visible typed refusal, not a replacement.
    section = _section77_before()
    op = LegalOperation(
        op_id="insert-before-occupied-b1",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("title", "11"), ("section", "77"), ("subsection", "b"))),
        anchor=LegalAddress(
            path=(
                ("title", "11"),
                ("section", "77"),
                ("subsection", "b"),
                ("paragraph", "2"),
            )
        ),
        payload=IRNode(kind=IRNodeKind.CONTENT, text="(1) replacement-looking payload."),
        witness_rule_id="us_amend_insert_node_before_unit",
    )
    outcome = _materialize_one(
        op,
        section.statutory_text,
        before_section=section,
        node_overrides={},
    )
    assert isinstance(outcome, USDryRunRefusal)
    assert outcome.rule_id == US_DRY_RUN_REFUSED_INSERT_DESTINATION_OCCUPIED_RULE_ID
    assert "paragraph', '1'" in outcome.message


def test_index_node_text_ignores_cross_reference_markers_and_indexes_true_children() -> None:
    # A replaced paragraph may cite other paragraphs with ``(1)``, ``(2)``, ``(3)``
    # markers.  Those are cross-references, not structural children.  The indexer must
    # still discover the real subparagraph children ``(A)`` and ``(B)`` that follow.
    overrides: dict[tuple[tuple[str, str], ...], str] = {}
    payload = (
        '(9) proof of claim under paragraph (1), (2), or (3) is barred, except that—'
        '“ (A) first exception; and “ (B) second exception.”'
    )
    root = _index_node_text(
        payload,
        (("subsection", "b"), ("paragraph", "9")),
        overrides,
        as_root=True,
    )
    assert root == (("subsection", "b"), ("paragraph", "9"))
    # The root keeps the FULL node text, not the truncated text before the cross-refs.
    assert overrides[root].startswith('(9) proof of claim under paragraph (1), (2), or (3)')
    assert overrides[root].endswith('second exception.”')
    # The true children are addressable for follow-on ops.
    assert overrides[
        (("subsection", "b"), ("paragraph", "9"), ("subparagraph", "A"))
    ].startswith('(A) first exception')
    assert overrides[
        (("subsection", "b"), ("paragraph", "9"), ("subparagraph", "B"))
    ].startswith('(B) second exception')


def test_repeal_of_a_node_introduced_by_an_earlier_op_is_composed() -> None:
    # A conforming strike may target a node inserted by a sibling op earlier in the
    # same section's composition (e.g. paragraph (1A) inserted and then later
    # repealed).  The REPEAL must consult the RUNNING node state, not the pristine
    # before edition, and must remove the inserted node cleanly.
    section = _section77_before()
    node_overrides: dict[tuple[tuple[str, str], ...], str] = {}
    insert_op = LegalOperation(
        op_id="insert-1A",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("title", "11"), ("section", "77"))),
        anchor=LegalAddress(
            path=(("title", "11"), ("section", "77"), ("subsection", "b"), ("paragraph", "1"))
        ),
        payload=IRNode(kind=IRNodeKind.PARAGRAPH, label="1A", text="(1A) a spliced paragraph;"),
    )
    outcome = _materialize_one(
        insert_op, section.statutory_text, before_section=section, node_overrides=node_overrides
    )
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    assert "(1A) a spliced paragraph" in materialized

    repeal_op = LegalOperation(
        op_id="repeal-1A",
        sequence=2,
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            path=(("title", "11"), ("section", "77"), ("subsection", "b"), ("paragraph", "1A"))
        ),
    )
    outcome2 = _materialize_one(
        repeal_op,
        materialized,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert not isinstance(outcome2, USDryRunRefusal)
    materialized2, signal_rule_id2, _disp2 = outcome2
    assert signal_rule_id2 == ""
    assert "(1A) a spliced paragraph" not in materialized2
    # The originally indexed paragraph (1A) is removed from live state.
    assert (("subsection", "b"), ("paragraph", "1A")) not in node_overrides


def test_insert_after_paragraph_appends_after_full_subtree() -> None:
    # A paragraph split into a parent intro plus ``(A)/(B)`` children must receive
    # an ``insert after paragraph (1)`` splice *after* child (B), not after the
    # parent intro.  This is the §541(b)(10) shape in miniature.
    section = synthetic_usc_section(
        title=11,
        section="9999",
        text=(
            "(a) intro. "
            "(b) property does not include— "
            "(1) first item but— "
            "(A) sub item alpha; and "
            "(B) sub item beta. "
            "(2) second item."
        ),
    )
    before_text = section.statutory_text
    insert_op = LegalOperation(
        op_id="insert-after-1",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("title", "11"), ("section", "9999"), ("subsection", "b"))),
        anchor=LegalAddress(
            path=(("title", "11"), ("section", "9999"), ("subsection", "b"), ("paragraph", "1"))
        ),
        payload=IRNode(kind=IRNodeKind.PARAGRAPH, label="1C", text="(1C) inserted."),
        witness_rule_id=RULE_INSERT_NODE_AFTER,
    )
    outcome = _materialize_one(
        insert_op, before_text, before_section=section, node_overrides={}
    )
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    assert "sub item beta. (1C) inserted." in materialized
    assert "(2) second item." in materialized
    # The wrong placement would splice between the parent intro and subparagraph (A).
    assert "but— (1C) inserted." not in materialized


def test_insert_after_patched_subtree_does_not_reuse_duplicate_stale_siblings() -> None:
    """A live child patch must outrank an identical stale source span.

    The source tree deliberately repeats ``(B)``/``(C)`` under a later
    subsection.  After changing those children under ``(e)(1)``, an append to
    that paragraph must use the live typed child overrides; falling back to the
    pristine duplicate text would widen the anchor into the later subsection.
    """
    section = synthetic_usc_section(
        title=18,
        section="3014",
        text=(
            "(e) Use. (1) In general— (A) alpha; (B) beta; and (C) gamma. "
            "(2) Limitation. (h) Health. (1) Other— (A) alpha; "
            "(B) beta; and (C) gamma."
        ),
    )
    nodes, _findings = split_statutory_subsections(section)
    node_overrides = {
        _subsection_segments(node.address): node.text for node in nodes
    }
    subsection_e = ("title", "18"), ("section", "3014"), ("subsection", "e")
    paragraph_e1 = (*subsection_e, ("paragraph", "1"))
    def child_address(label: str) -> LegalAddress:
        return LegalAddress(path=(*paragraph_e1, ("subparagraph", label)))

    running = section.statutory_text
    for op in (
        LegalOperation(
            op_id="patch-e1-b",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=child_address("B"),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="beta; and", occurrence=-1),
                replacement="beta;",
            ),
        ),
        LegalOperation(
            op_id="patch-e1-c",
            sequence=2,
            action=StructuralAction.TEXT_PATCH,
            target=child_address("C"),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="gamma.", occurrence=-1),
                replacement="gamma; and",
            ),
        ),
        LegalOperation(
            op_id="append-e1-d",
            sequence=3,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=paragraph_e1),
            anchor=LegalAddress(path=paragraph_e1),
            payload=IRNode(
                kind=IRNodeKind.SUBPARAGRAPH,
                label="D",
                text="(D) delta.",
            ),
            witness_rule_id=RULE_ADD_AT_END,
        ),
    ):
        outcome = _materialize_one(
            op,
            running,
            before_section=section,
            node_overrides=node_overrides,
        )
        assert not isinstance(outcome, USDryRunRefusal), outcome
        running, rule_id, _disposition = outcome
        assert rule_id == ""

    assert re.search(
        r"\(A\) alpha; \(B\) beta;\s+\(C\) gamma; and \(D\) delta\.",
        running,
    )
    assert "(2) Limitation." in running
    assert running.index("(D) delta.") < running.index("(2) Limitation.")
    # The later duplicate list remains untouched; stale source fallback must
    # never make the first paragraph's append land there.
    assert running.count("(D) delta.") == 1
    assert "(h) Health. (1) Other— (A) alpha; (B) beta; and (C) gamma." in running


def test_typed_section_insert_composes_same_wave_child_patches_before_duplicate_sibling() -> None:
    """A rich section INSERT owns descendants for later same-wave edits.

    The source-shaped payload mirrors PL 114-22 §101(a)/§905: ``(e)(1)`` and
    ``(h)(2)`` both carry ``(B)/(C)`` lists, while the later ``(D)`` append is
    scoped to ``(e)(1)``.  The materializer must use the typed section child
    rather than flat-marker reparsing or a stale duplicate span.
    """

    def node(
        kind: IRNodeKind,
        label: str,
        text: str,
        children: tuple[IRNode, ...] = (),
    ) -> IRNode:
        return IRNode(kind=kind, label=label, text=text, children=children)

    body = (
        "(e) Use. (1) In general— (A) alpha; (B) beta; and (C) gamma. "
        "(2) Limitation. (h) Health. (2) Use of funds— (A) alpha; "
        "(B) beta; and (C) gamma."
    )
    section = node(
        IRNodeKind.SECTION,
        "3014",
        body,
        (
            node(
                IRNodeKind.SUBSECTION,
                "e",
                "(e) Use. (1) In general— (A) alpha; (B) beta; and (C) gamma. "
                "(2) Limitation.",
                (
                    node(
                        IRNodeKind.PARAGRAPH,
                        "1",
                        "(1) In general— (A) alpha; (B) beta; and (C) gamma.",
                        (
                            node(IRNodeKind.SUBPARAGRAPH, "A", "(A) alpha;"),
                            node(IRNodeKind.SUBPARAGRAPH, "B", "(B) beta; and"),
                            node(IRNodeKind.SUBPARAGRAPH, "C", "(C) gamma."),
                        ),
                    ),
                    node(IRNodeKind.PARAGRAPH, "2", "(2) Limitation."),
                ),
            ),
            node(
                IRNodeKind.SUBSECTION,
                "h",
                "(h) Health. (2) Use of funds— (A) alpha; (B) beta; and (C) gamma.",
                (
                    node(
                        IRNodeKind.PARAGRAPH,
                        "2",
                        "(2) Use of funds— (A) alpha; (B) beta; and (C) gamma.",
                        (
                            node(IRNodeKind.SUBPARAGRAPH, "A", "(A) alpha;"),
                            node(IRNodeKind.SUBPARAGRAPH, "B", "(B) beta; and"),
                            node(IRNodeKind.SUBPARAGRAPH, "C", "(C) gamma."),
                        ),
                    ),
                ),
            ),
        ),
    )
    payload = node(
        IRNodeKind.CONTENT,
        "",
        "§ 3014. Additional special assessment. " + body,
        (section,),
    )
    before_section = synthetic_usc_section(title=18, section="3014", text=body)
    section_address = LegalAddress(path=(("title", "18"), ("section", "3014")))
    e1_address = LegalAddress(
        path=(
            ("title", "18"),
            ("section", "3014"),
            ("subsection", "e"),
            ("paragraph", "1"),
        )
    )

    operations = (
        LegalOperation(
            op_id="typed-section-insert",
            sequence=1,
            action=StructuralAction.INSERT,
            target=section_address,
            payload=payload,
            witness_rule_id=RULE_ADD_AT_END,
        ),
        LegalOperation(
            op_id="typed-section-patch-b",
            sequence=2,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(*e1_address.path, ("subparagraph", "B"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="and", occurrence=-1, occurrence_mode="Last"),
                replacement="",
            ),
        ),
        LegalOperation(
            op_id="typed-section-patch-c",
            sequence=3,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(*e1_address.path, ("subparagraph", "C"))),
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text=".", occurrence=-1, occurrence_mode="Last"),
                replacement="; and",
            ),
        ),
        LegalOperation(
            op_id="typed-section-insert-d",
            sequence=4,
            action=StructuralAction.INSERT,
            target=e1_address,
            anchor=e1_address,
            payload=IRNode(
                kind=IRNodeKind.SUBPARAGRAPH,
                label="D",
                text="(D) delta.",
            ),
            witness_rule_id=RULE_ADD_AT_END,
        ),
    )

    running = ""
    node_overrides: dict[tuple[tuple[str, str], ...], str] = {}
    for operation in operations:
        outcome = _materialize_one(
            operation,
            running,
            before_section=before_section,
            node_overrides=node_overrides,
        )
        assert not isinstance(outcome, USDryRunRefusal), outcome
        running, signal_rule_id, disposition = outcome
        assert signal_rule_id == ""
        assert disposition == ""

    assert re.search(
        r"\(A\) alpha; \(B\) beta;\s+\(C\) gamma; and \(D\) delta\.",
        running,
    )
    assert running.count("(D) delta.") == 1
    assert running.index("(D) delta.") < running.index("(2) Limitation.")
    assert running.index("(D) delta.") < running.index("(h) Health.")
    assert "(h) Health. (2) Use of funds— (A) alpha; (B) beta; and (C) gamma." in running


def test_renumber_subsection_relabels_only_the_leading_enumerator() -> None:
    # "redesignating paragraph (1) as paragraph (1A)" relabels ONLY the node's
    # leading "(1)" enumerator inside its located span, never a cross-reference.
    section = _section77_before()
    op = LegalOperation(
        op_id="renumber-b1-to-b1A",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(
            path=(("title", "11"), ("section", "77"), ("subsection", "b"), ("paragraph", "1"))
        ),
        destination=LegalAddress(
            path=(("title", "11"), ("section", "77"), ("subsection", "b"), ("paragraph", "1A"))
        ),
    )
    outcome = _materialize_one(op, section.statutory_text, before_section=section)
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    assert "(1A) the first paragraph mentions a 15-year window;" in materialized
    # Subsection (a)'s leading "(a)" and paragraph (2) are untouched.
    assert "(2) the second paragraph stands alone." in materialized


def test_sequential_renumberings_compose_on_the_running_node_index() -> None:
    # A later redesignation may name the destination created by an earlier one.
    # The live index must follow 10 -> 11 -> 12, including descendants, rather
    # than resolving both operations against the pristine before edition.
    section = synthetic_usc_section(
        title=11,
        section="9999",
        text="(b) Duties. (10) original paragraph— (A) child text.",
    )
    node_overrides = {
        _subsection_segments(node.address): node.text
        for node in split_statutory_subsections(section)[0]
    }
    def paragraph_address(label: str) -> LegalAddress:
        return LegalAddress(
            path=(
                ("title", "11"),
                ("section", "9999"),
                ("subsection", "b"),
                ("paragraph", label),
            )
        )
    first = LegalOperation(
        op_id="renumber-10-to-11",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=paragraph_address("10"),
        destination=paragraph_address("11"),
    )
    outcome = _materialize_one(
        first,
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    running, signal, disposition = outcome
    assert signal == ""
    assert disposition == ""
    assert "(11) original paragraph" in running

    second = LegalOperation(
        op_id="renumber-11-to-12",
        sequence=2,
        action=StructuralAction.RENUMBER,
        target=paragraph_address("11"),
        destination=paragraph_address("12"),
    )
    outcome = _materialize_one(
        second,
        running,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    running, signal, disposition = outcome
    assert signal == ""
    assert disposition == ""
    assert "(12) original paragraph" in running
    assert "(11) original paragraph" not in running

    # The child follows the rekeyed destination, proving that the source-tree
    # index did not regress to the old paragraph path after the second rename.
    child_patch = LegalOperation(
        op_id="patch-renumbered-child",
        sequence=3,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("title", "11"),
                ("section", "9999"),
                ("subsection", "b"),
                ("paragraph", "12"),
                ("subparagraph", "A"),
            )
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="child text."),
            replacement="patched child text.",
        ),
    )
    outcome = _materialize_one(
        child_patch,
        running,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    running, signal, disposition = outcome
    assert signal == ""
    assert disposition == ""
    assert "(12) original paragraph— (A) patched child text." in running


def test_renumber_chain_preserves_an_occupied_source_destination() -> None:
    # A redesignation span can map existing source siblings simultaneously:
    # (4)->(5), then (5)->(6). The first destination is occupied in the before
    # tree, so the second operation must act on the original paragraph (5), not
    # the paragraph just relabelled from (4).
    section = synthetic_usc_section(
        title=11,
        section="9998",
        text="(a) Duties. (4) original four. (5) original five.",
    )
    node_overrides = {
        _subsection_segments(node.address): node.text
        for node in split_statutory_subsections(section)[0]
    }
    pending_rekeys = []
    migration_observations = []

    def paragraph_address(label: str) -> LegalAddress:
        return LegalAddress(
            path=(
                ("title", "11"),
                ("section", "9998"),
                ("subsection", "a"),
                ("paragraph", label),
            )
        )

    first = LegalOperation(
        op_id="renumber-4-to-5",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=paragraph_address("4"),
        destination=paragraph_address("5"),
    )
    outcome = _materialize_one(
        first,
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
        pending_rekeys=pending_rekeys,
        migration_observations=migration_observations,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    running, signal, disposition = outcome
    assert signal == ""
    assert disposition == ""

    second = LegalOperation(
        op_id="renumber-5-to-6",
        sequence=2,
        action=StructuralAction.RENUMBER,
        target=paragraph_address("5"),
        destination=paragraph_address("6"),
    )
    outcome = _materialize_one(
        second,
        running,
        before_section=section,
        node_overrides=node_overrides,
        pending_rekeys=pending_rekeys,
        migration_observations=migration_observations,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    running, signal, disposition = outcome
    assert signal == ""
    assert disposition == ""
    assert "(5) original four." in running
    assert "(6) original five." in running
    assert not pending_rekeys
    assert [observation.state for observation in migration_observations] == [
        "pending",
        "activated",
    ]


def test_run_in_renumber_stays_pending_when_destination_is_occupied() -> None:
    # A flattened annual-edition span can expose the parent marker and child
    # marker together (``(a)(4)``).  Relabelling that full run into an occupied
    # destination changes the rendered surface but cannot complete the address
    # migration until the incumbent moves; the production lane must therefore
    # emit only ``pending`` (not a misleading ``materialized`` state as well).
    section = synthetic_usc_section(
        title=11,
        section="9997",
        text="(a)(4) source four. (a)(5) incumbent five.",
    )
    nodes, findings = split_statutory_subsections(section)
    assert not findings
    node_overrides = {
        _subsection_segments(node.address): node.text for node in nodes
    }
    pending_rekeys = []
    migration_observations = []
    operation = LegalOperation(
        op_id="run-in-4-to-5",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(
            path=(
                ("title", "11"),
                ("section", "9997"),
                ("subsection", "a"),
                ("paragraph", "4"),
            )
        ),
        destination=LegalAddress(
            path=(
                ("title", "11"),
                ("section", "9997"),
                ("subsection", "a"),
                ("paragraph", "5"),
            )
        ),
    )
    outcome = _materialize_one(
        operation,
        section.statutory_text,
        before_section=section,
        node_overrides=node_overrides,
        pending_rekeys=pending_rekeys,
        migration_observations=migration_observations,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    running, signal, disposition = outcome
    assert signal == ""
    assert disposition == ""
    assert "(a)(5) source four." in running
    assert "(a)(5) incumbent five." in running
    assert len(pending_rekeys) == 1
    assert [observation.state for observation in migration_observations] == [
        "pending"
    ]


def test_index_node_text_indexes_run_in_heads() -> None:
    # A synthetic payload can carry a run-in head like ``(B)(i) ...; and (ii)(I)``,
    # where the child marker follows the parent's closing parenthesis with no space.
    # The indexer must still place ``(i)`` and ``(I)`` as descendants so later ops
    # can target them.  This is the §101(10A)(B) CARES-act shape in miniature.
    overrides: dict[tuple[tuple[str, str], ...], str] = {}
    payload = (
        '(B)(i) first-included item; and '
        '"(ii) excluded items—" '
        '"(I) first exclusion; and "(II) second exclusion."'
    )
    root = _index_node_text(
        payload,
        (("paragraph", "10A"), ("subparagraph", "B")),
        overrides,
        as_root=True,
    )
    assert root == (("paragraph", "10A"), ("subparagraph", "B"))
    assert overrides[root].startswith("(B)(i) first-included item")
    assert overrides[
        (("paragraph", "10A"), ("subparagraph", "B"), ("clause", "i"))
    ].startswith("(i) first-included item")
    assert overrides[
        (("paragraph", "10A"), ("subparagraph", "B"), ("clause", "ii"))
    ].startswith("(ii) excluded items")
    assert overrides[
        (
            ("paragraph", "10A"),
            ("subparagraph", "B"),
            ("clause", "ii"),
            ("subclause", "I"),
        )
    ].startswith("(I) first exclusion")
    assert overrides[
        (
            ("paragraph", "10A"),
            ("subparagraph", "B"),
            ("clause", "ii"),
            ("subclause", "II"),
        )
    ].startswith("(II) second exclusion")


# ---------------------------------------------------------------------------
# Editorial quote/spacing classification (generalized F1 -> oracle_suspect)
# ---------------------------------------------------------------------------


def test_norm_editorial_undoes_comma_anchor_courtesy_space() -> None:
    # The comma-anchor generalization of F1: the enacted insert-after places matter
    # directly after a comma anchor (no space; the quotedText carries no leading
    # space); the published Code adds a courtesy space.
    from lawvm.core.comparison_normalization import normalize_inline_comparison_text

    faithful = "the positions of physician,optometrist, dentist"
    published = "the positions of physician, optometrist, dentist"
    assert normalize_inline_comparison_text(faithful) != normalize_inline_comparison_text(
        published
    )
    assert _norm_editorial(faithful) == _norm_editorial(published)
    # It does NOT mask a real content divergence into a false agreement.
    other = "the positions of physician, dentist"
    assert _norm_editorial(faithful) != _norm_editorial(other)


def test_norm_editorial_undoes_olrc_quote_and_dash_paren_spacing() -> None:
    # The enacted amendment wraps the inserted block in quotes and the published
    # Code drops them and inserts a courtesy space after the introductory dash.
    enacted = 'if—“(1) the debtor; “(2) the creditor.'
    published = "if— (1) the debtor; (2) the creditor."
    # Plain inline normalization keeps them apart; the editorial projection unifies.
    from lawvm.core.comparison_normalization import normalize_inline_comparison_text

    assert normalize_inline_comparison_text(enacted) != normalize_inline_comparison_text(
        published
    )
    assert _norm_editorial(enacted) == _norm_editorial(published)


def test_norm_editorial_undoes_olrc_dash_word_courtesy_space() -> None:
    # 40:6121 witness: source-faithful through-tail materialization has
    # ``Firearms—Duties``; OLRC inserts a courtesy space after the em dash.
    faithful = "Authorization To Carry Firearms—Duties under subsection"
    published = "Authorization To Carry Firearms— Duties under subsection"
    other = "Authorization To Carry Firearms—Other duties under subsection"

    assert _norm_editorial(faithful) == _norm_editorial(published)
    assert _norm_editorial(faithful) != _norm_editorial(other)


def test_norm_editorial_undoes_quoted_block_marker_spacing() -> None:
    # AIA chapter 32: USLM quotedContent wraps inserted subsection/list markers.
    # After quote stripping, faithful materialization has punctuation immediately
    # followed by the marker; OLRC inserts courtesy spaces on the Code surface.
    from lawvm.core.comparison_normalization import normalize_inline_comparison_text

    enacted = "review.“(b) Scope.—Fees;“(2) parties in interest."
    published = "review. (b) Scope.—Fees; (2) parties in interest."
    assert normalize_inline_comparison_text(enacted) != normalize_inline_comparison_text(
        published
    )
    assert _norm_editorial(enacted) == _norm_editorial(published)
    # The projection only erases punctuation-to-marker spacing, not content.
    other = "review. (c) Scope.—Fees; (2) parties in interest."
    assert _norm_editorial(enacted) != _norm_editorial(other)


def test_norm_editorial_undoes_semicolon_and_courtesy_space() -> None:
    # AIA §25: inserting quotedText "and" after a semicolon faithfully produces
    # ``;and``; OLRC prints the conjunction with courtesy spacing.
    from lawvm.core.comparison_normalization import normalize_inline_comparison_text

    enacted = "consistent with impartiality;and (G) may prioritize applications"
    published = "consistent with impartiality; and (G) may prioritize applications"
    assert normalize_inline_comparison_text(enacted) != normalize_inline_comparison_text(
        published
    )
    assert _norm_editorial(enacted) == _norm_editorial(published)
    # It is not a blanket semicolon-space eraser.
    other = "consistent with impartiality; or (G) may prioritize applications"
    assert _norm_editorial(enacted) != _norm_editorial(other)


def test_norm_editorial_undoes_conjunction_marker_courtesy_space() -> None:
    # AIA chapter 32 also carries quoted list continuations where OLRC spaces the
    # marker after the conjunction: ``;and(B)`` vs ``; and (B)``.
    from lawvm.core.comparison_normalization import normalize_inline_comparison_text

    enacted = "the petition;and“(B) affidavits; or“(2) no response is filed"
    published = "the petition; and (B) affidavits; or (2) no response is filed"
    assert normalize_inline_comparison_text(enacted) != normalize_inline_comparison_text(
        published
    )
    assert _norm_editorial(enacted) == _norm_editorial(published)
    other = "the petition; and (C) affidavits; or (2) no response is filed"
    assert _norm_editorial(enacted) != _norm_editorial(other)


def test_norm_editorial_undoes_attested_undersection_flattening() -> None:
    # PL 114-22 §101(a) is a source-backed USLM inline-boundary witness: the
    # enacted carrier contains ``undersection 3013`` while OLRC publishes
    # ``under section 3013``.  The projection is intentionally narrow and does
    # not turn unrelated compounds into whitespace-equivalent text.
    faithful = "the assessment imposed undersection 3013"
    published = "the assessment imposed under section 3013"
    assert _norm_editorial(faithful) == _norm_editorial(published)
    assert _norm_editorial(faithful) != _norm_editorial(
        "the assessment imposed under section 3014"
    )


def test_norm_editorial_undoes_insert_after_anchor_courtesy_space() -> None:
    # F1 case ii: the enacted insert-after places matter directly after a
    # parenthesized anchor (no space); the published Code adds a courtesy space.
    from lawvm.core.comparison_normalization import normalize_inline_comparison_text

    faithful = "claims under (a)(8)excluding subparagraph (F), or (a)(9) of"
    published = "claims under (a)(8) excluding subparagraph (F), or (a)(9) of"
    # Plain normalization keeps them apart; the editorial projection unifies.
    assert normalize_inline_comparison_text(faithful) != normalize_inline_comparison_text(
        published
    )
    assert _norm_editorial(faithful) == _norm_editorial(published)
    # The projection only erases a ")"-adjacent space: a real content divergence
    # (here an extra "(j)") is NOT masked into a false agreement.
    other = "subsections (c), (i), and (j) of this section"
    assert _norm_editorial(faithful) != _norm_editorial(other)


def test_norm_editorial_undoes_adjacent_structural_marker_space() -> None:
    # PL 113-291 §507 inserts the ``(1)`` marker after an existing ``(a)``
    # marker.  The enacted surface keeps the anchor-adjacent space while the
    # consolidated Code joins the nested markers; this is the same narrow
    # insert-after courtesy family as word/comma anchors.
    from lawvm.core.comparison_normalization import normalize_inline_comparison_text

    faithful = "(a) (1) To be eligible to command an aircraft carrier."
    published = "(a)(1) To be eligible to command an aircraft carrier."
    assert normalize_inline_comparison_text(faithful) != normalize_inline_comparison_text(
        published
    )
    assert _norm_editorial(faithful) == _norm_editorial(published)
    other = "(a) (2) To be eligible to command an aircraft carrier."
    assert _norm_editorial(faithful) != _norm_editorial(other)


def test_norm_editorial_undoes_hyphenated_compound_line_wrap_space() -> None:
    # F1 case: the enacted USLM quotedText payload preserved a line-wrap space after
    # an intra-word hyphen (``the non- Federal cost share`` — the PL broke
    # ``non-Federal`` across a line); the OLRC consolidated Code re-joins the
    # hyphenated compound (``non-Federal``). Real conviction: title23:2020->2022 §176.
    from lawvm.core.comparison_normalization import normalize_inline_comparison_text

    faithful = "to meet the non- Federal cost share requirement for a project"
    published = "to meet the non-Federal cost share requirement for a project"
    # Plain inline normalization keeps them apart; the editorial projection unifies.
    assert normalize_inline_comparison_text(faithful) != normalize_inline_comparison_text(
        published
    )
    assert _norm_editorial(faithful) == _norm_editorial(published)
    # The fold requires a hyphen with a word char on BOTH sides (``\w-\s+\w``). A
    # space after a standalone dash (no leading word char) is NOT the hyphen-wrap
    # pattern, so a genuine ``word - word`` spaced dash survives distinct from a
    # concatenated ``word-word`` compound (the fold never masks that difference).
    spaced_dash = "the cost - share requirement"
    joined = "the cost-share requirement"
    assert _norm_editorial(spaced_dash) != _norm_editorial(joined)
    # And it never masks a genuine content divergence.
    other = "to meet the non- State cost share requirement for a project"
    assert _norm_editorial(faithful) != _norm_editorial(other)


def test_created_section_dash_projection_is_typed_and_bounded() -> None:
    source = OperationSource(
        statute_id="PL 114-92",
        enacted="2015-11-25",
        raw_text="inserting the following new section: propellant– actuated devices",
    )
    operation = LegalOperation(
        op_id="created-section-dash",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("title", "10"), ("section", "383"))),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="383",
            text="§ 383. Heading“propellant– actuated devices.",
        ),
        source=source,
    )
    faithful = "propellant– actuated devices."
    published = "propellant-actuated devices."
    assert _has_oracle_created_section_dash_projection(
        insert_operation=operation,
        materialized=faithful,
        oracle=published,
    )
    # A numeric range is not this intra-word compound family; a dash glyph alone
    # must not acquire a blanket comparison fold.
    assert operation.payload is not None
    range_operation = replace(
        operation,
        payload=replace(operation.payload, text="§ 383. Heading“2014– 2016."),
    )
    assert not _has_oracle_created_section_dash_projection(
        insert_operation=range_operation,
        materialized="2014– 2016.",
        oracle="2014-2016.",
    )


def test_norm_editorial_folds_straight_and_curly_quote_shapes() -> None:
    # The enacted USLM amendment wraps a defined term in curly quotes; the OLRC
    # consolidated Code re-renders it with straight quotes. Folding quote SHAPE
    # unifies them (the generalized F1 oracle_suspect class).
    from lawvm.core.comparison_normalization import normalize_inline_comparison_text

    enacted = "the term ‘CARES forbearance claim’ means a supplemental claim"
    published = 'the term "CARES forbearance claim" means a supplemental claim'
    assert normalize_inline_comparison_text(enacted) != normalize_inline_comparison_text(
        published
    )
    assert _norm_editorial(enacted) == _norm_editorial(published)
    # Folding quote shape can NEVER manufacture agreement between texts that differ
    # in any non-quote character.
    other = 'the term "CARES forbearance claim" means a SUPPLEMENTARY claim'
    assert _norm_editorial(enacted) != _norm_editorial(other)


def test_typed_fresh_section_insert_quote_wrapper_projection_is_bounded() -> None:
    """Only a typed fresh-section quote-only delta is an oracle projection."""
    body = "(a) Any debtor’s claim is treated as unsecured."
    operation = LegalOperation(
        op_id="synthetic-quote-wrapper-insert",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("title", "11"), ("section", "1232"))),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="1232",
            text=body,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1232", text=body),),
        ),
        source=OperationSource(
            statute_id="PL 99-123",
            enacted="2024-01-01",
            raw_text=(
                '(a) by adding at the end the following:“§ 1232. '
                'Claim by a governmental unit“(a) Any debtor’s claim.”'
            ),
        ),
        witness_rule_id="synthetic_add_at_end_new_section",
    )
    oracle = '(a) Any debtor\'s claim is treated as unsecured."'
    assert _has_oracle_typed_insert_quote_wrapper_projection(
        before_text="",
        materialized=body,
        oracle=oracle,
        operations=(operation,),
    ) is True

    # A changed word is a replay residual, even though the same source wrapper
    # and quote glyphs are present.
    assert _has_oracle_typed_insert_quote_wrapper_projection(
        before_text="",
        materialized=body,
        oracle='(a) Any debtor\'s claim is treated as secured.',
        operations=(operation,),
    ) is False
    # An existing section is not a fresh-section transport projection.
    assert _has_oracle_typed_insert_quote_wrapper_projection(
        before_text="(a) Previous.",
        materialized=body,
        oracle=oracle,
        operations=(operation,),
    ) is False


def test_source_truncated_clause_payload_is_detected() -> None:
    # Mirrors PL 116-54 /s4/a/1/B/ii/II: the USLM quotedContent introduces clause (i)
    # with a bare noun phrase, while the oracle shows the completed body.
    materialized = (
        "(51D) The term small business debtor—"
        "(A) means a person; and"
        "(B) does not include—(i) any member (ii) any debtor that is a corporation."
    )
    oracle = (
        "(51D) The term small business debtor—"
        "(A) means a person; and"
        "(B) does not include—"
        "(i) any member of a group of affiliated debtors that has aggregate debts; "
        "(ii) any debtor that is a corporation."
    )
    assert _has_source_truncated_clause_payload(materialized, oracle) is True
    # A clause whose materialized body already ends with a terminal marker is not
    # treated as truncated: the source considered it complete.
    complete = (
        "(B) does not include—(i) any member; (ii) any debtor that is a corporation."
    )
    assert _has_source_truncated_clause_payload(complete, oracle) is False
    # Requiring the oracle body to continue substantially rules out false positives
    # where only punctuation differs.
    short_oracle = (
        "(B) does not include—(i) any member (ii) any debtor."
    )
    assert _has_source_truncated_clause_payload(complete, short_oracle) is False


def test_source_truncated_section_insert_requires_typed_catchline_witness() -> None:
    operation = LegalOperation(
        op_id="synthetic-section-insert",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("title", "99"), ("section", "40"))),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="40",
            text="§ 40. Catchline-only source section",
        ),
        source=OperationSource(
            statute_id="PL 99-1",
            enacted="2024-01-01",
            raw_text=(
                '(A) by adding at the end the following new section:“§ 40. '
                'Catchline-only source section” ;'
            ),
        ),
    )
    oracle = "(a) Full statutory body. " + ("The omitted source body continues. " * 8)
    payload = operation.payload
    source = operation.source
    assert payload is not None
    assert source is not None
    assert _has_source_truncated_section_insert_payload(
        before_text="",
        materialized=payload.text,
        oracle=oracle,
        operations=(operation,),
    )

    # The production lowerer may retain the catchline as one typed SECTION
    # child.  That child is still catchline-only when it carries no descendants,
    # so the same source-truncation finding must survive the typed carrier.
    typed_catchline = "§ 40. Catchline-only source section"
    typed_operation = replace(
        operation,
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="40",
            text=typed_catchline,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="40",
                    text=typed_catchline,
                ),
            ),
        ),
        source=replace(
            source,
            raw_text=f'(A) by adding at the end the following new section:“{typed_catchline}” ;',
        ),
    )
    typed_payload = typed_operation.payload
    typed_source = typed_operation.source
    assert typed_payload is not None
    assert typed_source is not None
    assert _has_source_truncated_section_insert_payload(
        before_text="",
        materialized=typed_payload.text,
        oracle=oracle,
        operations=(typed_operation,),
    )

    # A typed child with a real descendant is not catchline-only.  Keep this
    # negative witness so a rich source tree cannot be reclassified as an
    # oracle/editorial residual merely because its materialized text is short.
    rich_operation = replace(
        typed_operation,
        payload=replace(
            typed_payload,
            children=(
                replace(
                    typed_payload.children[0],
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="a",
                            text="(a) Complete body.",
                        ),
                    ),
                ),
            ),
        ),
    )
    rich_payload = rich_operation.payload
    assert rich_payload is not None
    assert not _has_source_truncated_section_insert_payload(
        before_text="",
        materialized=rich_payload.text,
        oracle=oracle,
        operations=(rich_operation,),
    )

    # A source witness that actually carries a nested statutory unit is not
    # catchline-only, even if the materializer is currently shorter than the
    # after-edition oracle.
    body_operation = replace(
        operation,
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="40",
            text="§ 40. Catchline-only source section“(a) Complete body.",
        ),
        source=replace(
            source,
            raw_text=(
                '(A) by adding at the end the following new section:“§ 40. '
                'Catchline-only source section“(a) Complete body.” ;'
            ),
        ),
    )
    body_payload = body_operation.payload
    assert body_payload is not None
    assert not _has_source_truncated_section_insert_payload(
        before_text="",
        materialized=body_payload.text,
        oracle=oracle,
        operations=(body_operation,),
    )


def test_source_truncated_headingless_subsection_payload_requires_body_witness() -> None:
    body = "The Assistant Secretary shall maintain the strategy and submit a report."
    operation = LegalOperation(
        op_id="synthetic-headingless-subsection",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("title", "99"),
                ("section", "40"),
                ("subsection", "e"),
            )
        ),
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="e",
            text=f"(e) (1) {body}",
        ),
        source=OperationSource(
            statute_id="PL 99-2",
            enacted="2024-01-01",
            raw_text=f'(c) subsection (e) is amended to read as follows:“(1) {body}” ;',
        ),
    )
    materialized = f"(e) (1) {body}"
    oracle = f"(e) Operational Energy Strategy.—(1) {body}"
    assert _has_source_truncated_headingless_subsection_payload(
        materialized=materialized,
        oracle=oracle,
        operations=(operation,),
    )
    # A heading-bearing payload is not source-truncated, even against the same
    # oracle body; the typed source carrier already owns that heading.
    heading_operation = replace(
        operation,
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="e",
            text=f"(e) Existing Heading.—(1) {body}",
        ),
    )
    assert not _has_source_truncated_headingless_subsection_payload(
        materialized=materialized,
        oracle=oracle,
        operations=(heading_operation,),
    )


def test_typed_heading_projection_is_exact_and_not_a_generic_text_fallback() -> None:
    projection = USDryRunHeadingProjection(
        section_key="99:40",
        source_instruction_id="synthetic-heading",
        source_rule_id=HEADING_REPLACE_FINDING_RULE_ID,
        old_text="Old Heading",
        new_text="New Heading",
        raw_text='replace “Old Heading” with “New Heading”',
    )
    materialized = "(a) Old Heading.—The body remains source-faithful."
    oracle = "(a) New Heading.—The body remains source-faithful."

    # The typed substitution proves the held-out capability gap exactly.
    assert _heading_projection_matches(materialized, oracle, (projection,))
    # A nearby body change is not explained by the heading witness; generic
    # editorial normalization must not turn it into a heading residual.
    assert not _heading_projection_matches(
        materialized,
        "(a) New Heading.—A different body.",
        (projection,),
    )


def test_redesignated_subsection_catchline_projection_requires_typed_chain() -> None:
    before_text = "(a) Procedures for Medical and Administrative Exemptions.—(1) Existing body."
    materialized = "(b) Procedures for Medical and Administrative Exemptions.—(1) Existing body."
    oracle = (
        "(b) Procedures for Medical and Administrative Exemptions From "
        "Anthrax Vaccine Immunization Program.—(1) Existing body."
    )
    before_section = synthetic_usc_section(
        title=10,
        section="1110",
        heading="Old heading",
        text=before_text,
    )
    after_section = synthetic_usc_section(
        title=10,
        section="1110",
        heading="New heading; anthrax vaccine immunization program",
        text=oracle,
    )
    target = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "1110"),
            ("subsection", "a"),
        )
    )
    destination = LegalAddress(
        path=(
            ("title", "10"),
            ("section", "1110"),
            ("subsection", "b"),
        )
    )
    operation = LegalOperation(
        op_id="synthetic-renumber-a-b",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=target,
        destination=destination,
        source=OperationSource(
            statute_id="PL 117-81",
            enacted="2021-12-27",
            raw_text="by redesignating subsection (a) as subsection (b)",
        ),
    )
    assert _has_oracle_redesignated_subsection_catchline_projection(
        before_text=before_text,
        materialized=materialized,
        oracle_text=oracle,
        before_section=before_section,
        after_section=after_section,
        operations=(operation,),
    )
    # A changed body is not an oracle-only catchline projection.
    assert not _has_oracle_redesignated_subsection_catchline_projection(
        before_text=before_text,
        materialized=materialized,
        oracle_text=oracle.replace("Existing body", "Different body"),
        before_section=before_section,
        after_section=after_section,
        operations=(operation,),
    )
    # A surface-identical phrase without a typed RENUMBER chain cannot acquire
    # comparison authority from the heading text alone.
    assert not _has_oracle_redesignated_subsection_catchline_projection(
        before_text=before_text,
        materialized=materialized,
        oracle_text=oracle,
        before_section=before_section,
        after_section=after_section,
        operations=(
            replace(
                operation,
                action=StructuralAction.TEXT_PATCH,
                destination=None,
            ),
        ),
    )
    assert "From Anthrax Vaccine Immunization Program" not in materialized


def test_quoted_block_insert_residual_is_typed_oracle_suspect_not_lawvm_wrong(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A section-level INSERT whose only divergence from the oracle is the OLRC's
    # quote-stripping and dash-paren courtesy space is editorial on the oracle side:
    # disposition oracle_suspect (generalized F1), never repaired to the oracle.
    before = (
        '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>"
        "<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 40 -->"
        "<!-- field-start:head --><h3 class=\"section-head\">&sect;40. Insert section</h3>"
        "<!-- field-end:head --><!-- field-start:statute -->"
        '<p class="statutory-body">Base body of section 40 follows—</p>'
        "<!-- field-end:statute --></div></body></html>"
    ).encode()
    after = (
        '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>"
        "<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 40 -->"
        "<!-- field-start:head --><h3 class=\"section-head\">&sect;40. Insert section</h3>"
        "<!-- field-end:head --><!-- field-start:statute -->"
        '<p class="statutory-body">Base body of section 40 follows— (1) first; (2) second</p>'
        "<!-- field-end:statute --></div></body></html>"
    ).encode()
    op = LegalOperation(
        op_id="/us/pl/99/9/s1",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("title", "99"), ("section", "40"))),
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="",
            # The enacted insert wraps each item in quotes (USLM convention).
            text="“(1) first; “(2) second",
        ),
    )

    class _OneOpReport:
        enacted = ""

        def operations(self) -> list[LegalOperation]:
            return [op]

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _OneOpReport(),
    )
    report = build_us_dry_run(
        before_htm=before,
        after_htm=after,
        plaw_blobs={"PL 99-9": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )

    rows = {row.section_key: row for row in report.rows}
    row = rows["99:40"]
    assert row.row_status == "residual"
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    # The leading USLM wrapper quote is stripped (serialization artifact, not
    # enacted statutory text); the internal paragraph-delimiter quote remains,
    # so the residual is still editorial (F1), not repaired to the oracle.
    assert "“(2) second" in row.materialized_text
    assert "“(1)" not in row.materialized_text


def test_olrc_grammar_cleanup_after_clause_deletion_is_oracle_suspect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AIA §256 family: source-faithful deletion can leave stale grammar.

    The enacted op deletes an intervening clause and leaves the retained before
    text's "issued a certificate" untouched. The OLRC consolidation renders
    "issue a certificate". Dry-run must keep the source-faithful materialization
    and type the difference as oracle/editorial, not mutate the retained verb.
    """

    before_text = (
        "Whenever through error an inventor is not named in an issued patent "
        "and such error arose without any deceptive intention on his part, "
        "the Director may, on application, issued a certificate correcting such error."
    )
    oracle_text = (
        "Whenever through error an inventor is not named in an issued patent, "
        "the Director may, on application, issue a certificate correcting such error."
    )
    wrong_oracle_text = oracle_text.replace("application", "verified application")

    def _htm(text: str) -> bytes:
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>"
            "<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 256 -->"
            '<!-- field-start:head --><h3 class="section-head">&sect;256. Correction</h3>'
            "<!-- field-end:head --><!-- field-start:statute -->"
            f'<p class="statutory-body">{text}</p>'
            "<!-- field-end:statute --></div></body></html>"
        ).encode()

    op = LegalOperation(
        op_id="PL 99-256#delete-clause",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "256"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.DELETE,
            selector=TextSelector(
                match_text="and such error arose without any deceptive intention on his part",
                occurrence=1,
            ),
            replacement=None,
        ),
        source=OperationSource(statute_id="PL 99-256", enacted="2024-01-01"),
    )

    class _Report:
        enacted = "2024-01-01"
        instructions = ()

        def operations(self) -> tuple[LegalOperation, ...]:
            return (op,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )

    report = build_us_dry_run(
        before_htm=_htm(before_text),
        after_htm=_htm(oracle_text),
        plaw_blobs={"PL 99-256": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    row = report.rows[0]
    assert row.section_key == "99:256"
    assert row.rule_id == US_DRY_RUN_RESIDUAL_OLRC_GRAMMAR_CLEANUP_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "issued a certificate correcting such error" in row.materialized_text
    assert "issue a certificate correcting such error" in row.oracle_text

    negative = build_us_dry_run(
        before_htm=_htm(before_text),
        after_htm=_htm(wrong_oracle_text),
        plaw_blobs={"PL 99-256": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    negative_row = negative.rows[0]
    assert negative_row.rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert negative_row.disposition == DISPOSITION_LAWVM_WRONG


def test_source_witnessed_prose_usc_citation_suffix_is_oracle_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A typed source replacement introduces a complete prose-form citation.  The
    # OLRC surface drops only the courtesy ``, United States Code`` suffix; the
    # materialized source text remains unchanged and the comparison row carries
    # the projection finding.
    def _htm(body: str) -> bytes:
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>"
            "<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 40 -->"
            '<!-- field-start:head --><h3 class="section-head">&sect;40. Test</h3>'
            "<!-- field-end:head --><!-- field-start:statute -->"
            f'<p class="statutory-body">{body}</p>'
            "<!-- field-end:statute --></div></body></html>"
        ).encode()

    operation = LegalOperation(
        op_id="PL 99-403#citation",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "40"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="old citation", occurrence=1),
            replacement="section 4801 of title 10, United States Code",
        ),
        source=OperationSource(statute_id="PL 99-403", enacted="2024-01-01"),
    )

    class _Report:
        enacted = "2024-01-01"
        instructions = ()

        def operations(self) -> tuple[LegalOperation, ...]:
            return (operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )

    report = build_us_dry_run(
        before_htm=_htm("The source carries old citation."),
        after_htm=_htm("The source carries section 4801 of title 10."),
        plaw_blobs={"PL 99-403": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    row = report.rows[0]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_CITATION_SUFFIX_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "United States Code" in row.materialized_text
    assert "United States Code" not in row.oracle_text

    # A second, unrelated oracle change is not laundered through the suffix
    # projection; the full-text proof fails and the row remains billable.
    negative = build_us_dry_run(
        before_htm=_htm("The source carries old citation."),
        after_htm=_htm(
            "The source carries section 4801 of title 10, United States Code "
            "with a changed ending."
        ),
        plaw_blobs={"PL 99-403": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert negative.rows[0].rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert negative.rows[0].disposition == DISPOSITION_LAWVM_WRONG


def test_source_witnessed_subsection_heading_is_oracle_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The typed subsection payload owns its enacted catchline, while the
    # section-text oracle starts at the first typed paragraph body.
    body_text = "(1) The first paragraph carries the enacted replacement body."
    subsection_text = "(a) Notification.—" + body_text
    subsection = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="a",
        text=subsection_text,
        children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text=body_text),),
    )
    operation = LegalOperation(
        op_id="PL 99-404#subsection",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("title", "99"), ("section", "40"), ("subsection", "a"))
        ),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text=subsection_text,
            children=(subsection,),
        ),
        source=OperationSource(statute_id="PL 99-404", enacted="2024-01-01"),
    )

    def _htm(body: str) -> bytes:
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>"
            "<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 40 -->"
            '<!-- field-start:head --><h3 class="section-head">&sect;40. Test</h3>'
            "<!-- field-end:head --><!-- field-start:statute -->"
            f'<p class="statutory-body">{body}</p>'
            "<!-- field-end:statute --></div></body></html>"
        ).encode()

    class _Report:
        enacted = "2024-01-01"
        instructions = ()

        def __init__(self, reported_operation: LegalOperation) -> None:
            self._reported_operation = reported_operation

        def operations(self) -> tuple[LegalOperation, ...]:
            return (self._reported_operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(operation),
    )
    report = build_us_dry_run(
        before_htm=_htm("(a) Old subsection body."),
        after_htm=_htm(body_text),
        plaw_blobs={"PL 99-404": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    row = report.rows[0]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_SUBSECTION_HEADING_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "(a) Notification.—" in row.materialized_text
    assert "(a) Notification.—" not in row.oracle_text

    negative = build_us_dry_run(
        before_htm=_htm("(a) Old subsection body."),
        after_htm=_htm(body_text + " Extra oracle text."),
        plaw_blobs={"PL 99-404": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert negative.rows[0].rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert negative.rows[0].disposition == DISPOSITION_LAWVM_WRONG

    # A whole-subsection source payload may own only typed subsection text,
    # without paragraph children.  The same catchline projection remains
    # admissible when the target subsection is a sibling after earlier body
    # text, but the operation still retains the enacted catchline in replay.
    subsection_without_paragraphs = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="a",
        text=subsection_text,
        children=(),
    )
    operation_without_paragraphs = LegalOperation(
        op_id="PL 99-405#subsection",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("title", "99"),
                ("section", "40"),
                ("subsection", "a"),
            )
        ),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text=subsection_text,
            children=(subsection_without_paragraphs,),
        ),
        source=OperationSource(statute_id="PL 99-405", enacted="2024-01-01"),
    )
    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(operation_without_paragraphs),
    )
    no_paragraph_report = build_us_dry_run(
        before_htm=_htm("(a) Old subsection body."),
        after_htm=_htm(body_text),
        plaw_blobs={"PL 99-405": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    no_paragraph_row = no_paragraph_report.rows[0]
    assert no_paragraph_row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_SUBSECTION_HEADING_RULE_ID
    assert no_paragraph_row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "(a) Notification.—" in no_paragraph_row.materialized_text
    assert "(a) Notification.—" not in no_paragraph_row.oracle_text

    no_paragraph_negative = build_us_dry_run(
        before_htm=_htm("(a) Old subsection body."),
        after_htm=_htm(body_text + " Extra oracle text."),
        plaw_blobs={"PL 99-405": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert no_paragraph_negative.rows[0].rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert no_paragraph_negative.rows[0].disposition == DISPOSITION_LAWVM_WRONG


def test_source_witnessed_compound_subsection_catchlines_are_oracle_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Typed nested catchlines may be omitted by a section-body oracle."""
    paragraph_one = "(1) In general.—The first grant body is source-owned."
    paragraph_two = "(2) Report.—The second report body is source-owned."
    subsection_text = "(a) Grants.—" + paragraph_one + paragraph_two
    subsection = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="a",
        text=subsection_text,
        children=(
            IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text=paragraph_one),
            IRNode(kind=IRNodeKind.PARAGRAPH, label="2", text=paragraph_two),
        ),
    )
    operation = LegalOperation(
        op_id="PL 99-409#compound-subsection",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("title", "99"), ("section", "40"), ("subsection", "a"))
        ),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text=subsection_text,
            children=(subsection,),
        ),
        source=OperationSource(statute_id="PL 99-409", enacted="2024-01-01"),
    )

    def _htm(body: str) -> bytes:
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>"
            "<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 40 -->"
            '<!-- field-start:head --><h3 class="section-head">&sect;40. Test</h3>'
            "<!-- field-end:head --><!-- field-start:statute -->"
            f'<p class="statutory-body">{body}</p>'
            "<!-- field-end:statute --></div></body></html>"
        ).encode()

    class _Report:
        enacted = "2024-01-01"
        instructions = ()

        def operations(self) -> tuple[LegalOperation, ...]:
            return (operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )
    oracle_body = "The first grant body is source-owned.The second report body is source-owned."
    report = build_us_dry_run(
        before_htm=_htm("(a) Old subsection body."),
        after_htm=_htm(oracle_body),
        plaw_blobs={"PL 99-409": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    row = report.rows[0]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_TYPED_SUBSECTION_CATCHLINE_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "(a) Grants.—" in row.materialized_text
    assert "(1) In general.—" in row.materialized_text
    assert "(2) Report.—" in row.materialized_text
    assert "(a) Grants.—" not in row.oracle_text
    assert report.effect_execution_authorization is False
    assert report.summary()["replay_claims"] is False

    negative = build_us_dry_run(
        before_htm=_htm("(a) Old subsection body."),
        after_htm=_htm(oracle_body + " Extra oracle text."),
        plaw_blobs={"PL 99-409": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert negative.rows[0].rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert negative.rows[0].disposition == DISPOSITION_LAWVM_WRONG


def test_source_witnessed_act_section_reference_rekey_is_oracle_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The parent chapeau proves Act section 6 -> 99 U.S.C. section 98e, while a
    # typed inserted/replacement payload carries the Act-relative reference in a
    # sibling section.  Dry-run may classify the OLRC rekey only after the typed
    # mapping, payload witness, and complete comparison agree.
    def _htm(body: str) -> bytes:
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>"
            "<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 40 -->"
            '<!-- field-start:head --><h3 class="section-head">&sect;40. Test</h3>'
            "<!-- field-end:head --><!-- field-start:statute -->"
            f'<p class="statutory-body">{body}</p>'
            "<!-- field-end:statute --></div></body></html>"
        ).encode()

    operation = LegalOperation(
        op_id="PL 99-405#act-reference",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "40"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="old", occurrence=1),
            replacement="section 6(a)(5)",
        ),
        source=OperationSource(statute_id="PL 99-405", enacted="2024-01-01"),
    )
    mapping = USActSectionReferenceMapping(
        source_statute_id="PL 99-405",
        source_instruction_id="PL 99-405#parent-chapeau",
        source_text="Section 6 of such Act (99 U.S.C. 98e) is amended—",
        act_section="6",
        target=LegalAddress(path=(("title", "99"), ("section", "98e"))),
    )

    class _Report:
        enacted = "2024-01-01"
        instructions = ()
        reference_mappings = (mapping,)

        def operations(self) -> tuple[LegalOperation, ...]:
            return (operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )
    report = build_us_dry_run(
        before_htm=_htm("The source carries old."),
        after_htm=_htm("The source carries section 98e(a)(5) of this title."),
        plaw_blobs={"PL 99-405": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    row = report.rows[0]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_ACT_SECTION_REFERENCE_REKEY_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "section 6(a)(5)" in row.materialized_text
    assert "section 98e(a)(5) of this title" in row.oracle_text
    assert report.act_section_reference_mappings == (mapping,)
    assert report.summary()["act_section_reference_mapping_count"] == 1
    assert report.to_jsonable()["act_section_reference_mappings"] == [
        mapping.to_jsonable()
    ]

    negative = build_us_dry_run(
        before_htm=_htm("The source carries old."),
        after_htm=_htm("The source carries section 99e(a)(5) of this title."),
        plaw_blobs={"PL 99-405": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert negative.rows[0].rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert negative.rows[0].disposition == DISPOSITION_LAWVM_WRONG


def test_source_witnessed_act_section_reference_typo_is_oracle_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A one-character OLRC label defect stays comparison-only and typed."""

    def _htm(body: str) -> bytes:
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>"
            "<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 40 -->"
            '<!-- field-start:head --><h3 class="section-head">&sect;40. Test</h3>'
            "<!-- field-end:head --><!-- field-start:statute -->"
            f'<p class="statutory-body">{body}</p>'
            "<!-- field-end:statute --></div></body></html>"
        ).encode()

    operation = LegalOperation(
        op_id="PL 99-407#act-reference-typo",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "40"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="old", occurrence=1),
            replacement="section 6(a)(5) of this Act",
        ),
        source=OperationSource(statute_id="PL 99-407", enacted="2024-01-01"),
    )
    mapping = USActSectionReferenceMapping(
        source_statute_id="PL 99-407",
        source_instruction_id="PL 99-407#parent-chapeau",
        source_text="Section 6 of such Act (99 U.S.C. 98e) is amended—",
        act_section="6",
        target=LegalAddress(path=(("title", "99"), ("section", "98e"))),
    )

    class _Report:
        enacted = "2024-01-01"
        instructions = ()
        reference_mappings = (mapping,)

        def operations(self) -> tuple[LegalOperation, ...]:
            return (operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )
    report = build_us_dry_run(
        before_htm=_htm("The source carries old."),
        after_htm=_htm("The source carries section 88e(a)(5) of this title."),
        plaw_blobs={"PL 99-407": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    row = report.rows[0]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_ACT_SECTION_REFERENCE_TYPO_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "section 6(a)(5) of this Act" in row.materialized_text
    assert "section 88e(a)(5) of this title" in row.oracle_text
    assert report.effect_execution_authorization is False
    assert report.summary()["replay_claims"] is False

    negative = build_us_dry_run(
        before_htm=_htm("The source carries old."),
        after_htm=_htm("The source carries section 77e(a)(5) of this title."),
        plaw_blobs={"PL 99-407": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert negative.rows[0].rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert negative.rows[0].disposition == DISPOSITION_LAWVM_WRONG


def test_source_witnessed_typed_insert_usc_reference_is_oracle_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A typed inserted paragraph keeps its enacted named-Act citation."""

    def _htm(body: str) -> bytes:
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>"
            "<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 40 -->"
            '<!-- field-start:head --><h3 class="section-head">&sect;40. Test</h3>'
            "<!-- field-end:head --><!-- field-start:statute -->"
            f'<p class="statutory-body">{body}</p>'
            "<!-- field-end:statute --></div></body></html>"
        ).encode()

    paragraph = (
        "(4) to preserve samples from critical minerals (as defined in section "
        "7002(a) of the Energy Act of 2020 (30 U.S.C. 1606(a))) for provenance."
    )
    operation = LegalOperation(
        op_id="PL 99-408#typed-insert-reference",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(("title", "99"), ("section", "40"), ("subsection", "b"))
        ),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text=paragraph,
            children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="4", text=paragraph),),
        ),
        source=OperationSource(statute_id="PL 99-408", enacted="2024-01-01"),
    )

    class _Report:
        enacted = "2024-01-01"

        def operations(self) -> tuple[LegalOperation, ...]:
            return (operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )
    report = build_us_dry_run(
        before_htm=_htm("(b) Existing body."),
        after_htm=_htm(
            "(b) Existing body. (4) to preserve samples from critical minerals "
            "(as defined in section 1606(a) of title 30) for provenance."
        ),
        plaw_blobs={"PL 99-408": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    row = report.rows[0]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_TYPED_INSERT_USC_REFERENCE_PROJECTION_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "section 7002(a) of the Energy Act of 2020" in row.materialized_text
    assert "section 1606(a) of title 30" in row.oracle_text
    assert report.effect_execution_authorization is False
    assert report.summary()["replay_claims"] is False

    negative = build_us_dry_run(
        before_htm=_htm("(b) Existing body."),
        after_htm=_htm(
            "(b) Existing body. (4) to preserve samples from critical minerals "
            "(as defined in section 1607(a) of title 30) for provenance."
        ),
        plaw_blobs={"PL 99-408": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert negative.rows[0].rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert negative.rows[0].disposition == DISPOSITION_LAWVM_WRONG


def test_explicit_act_mapping_enters_codification_account_without_replay_authority(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only a source-owned operation association may enter Stage 8 accounting."""

    def _htm(body: str) -> bytes:
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>"
            "<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 40 -->"
            '<!-- field-start:head --><h3 class="section-head">&sect;40. Test</h3>'
            "<!-- field-end:head --><!-- field-start:statute -->"
            f'<p class="statutory-body">{body}</p>'
            "<!-- field-end:statute --></div></body></html>"
        ).encode()

    operation_id = "PL 99-406#act-reference"
    operation = LegalOperation(
        op_id=operation_id,
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "40"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="old", occurrence=1),
            replacement="section 6(a)(5)",
        ),
        source=OperationSource(statute_id="PL 99-406", enacted="2024-01-01"),
    )
    mapping = USActSectionReferenceMapping(
        source_statute_id="PL 99-406",
        source_instruction_id="PL 99-406#parent-chapeau",
        source_text="Section 6 of such Act (99 U.S.C. 98e) is amended—",
        act_section="6",
        target=LegalAddress(path=(("title", "99"), ("section", "98e"))),
        operation_ids=(operation_id,),
    )

    class _Report:
        enacted = "2024-01-01"
        instructions = ()
        reference_mappings = (mapping,)

        def operations(self) -> tuple[LegalOperation, ...]:
            return (operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )
    report = build_us_dry_run(
        before_htm=_htm("The source carries old."),
        after_htm=_htm("The source carries section 98e(a)(5) of this title."),
        plaw_blobs={"PL 99-406": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )

    join = report.codification_source_join
    assert join is not None
    assert join.underlying_replay.input_count == 1
    assert join.underlying_replay.unresolved_count == 0
    assert len(join.relation_ledger.relations) == 1
    relation = join.relation_ledger.relations[0]
    assert relation.projection_only
    assert relation.target_keys == ("title:99/section:98e",)
    assert not join.replay_authorized
    assert report.codification_unresolved_mapping_ids == ()
    assert report.summary()["codification_underlying_effect_count"] == 1
    assert report.summary()["codification_underlying_unresolved_count"] == 0
    assert report.to_jsonable()["codification_source_join"]["replay_authorized"] is False
    assert report.effect_execution_authorization is False


def test_unassociated_act_mapping_remains_projection_residual(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A mapping without an explicit operation edge never smuggles a sibling op."""

    operation = LegalOperation(
        op_id="PL 99-407#sibling",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "40"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="old", occurrence=1),
            replacement="new",
        ),
        source=OperationSource(statute_id="PL 99-407", enacted="2024-01-01"),
    )
    mapping = USActSectionReferenceMapping(
        source_statute_id="PL 99-407",
        source_instruction_id="PL 99-407#parent-chapeau",
        source_text="Section 6 of such Act (99 U.S.C. 98e) is amended—",
        act_section="6",
        target=LegalAddress(path=(("title", "99"), ("section", "98e"))),
    )

    class _Report:
        enacted = "2024-01-01"
        instructions = ()
        reference_mappings = (mapping,)

        def operations(self) -> tuple[LegalOperation, ...]:
            return (operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )
    report = build_us_dry_run(
        before_htm=b"<html/>",
        after_htm=b"<html/>",
        plaw_blobs={"PL 99-407": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert report.codification_source_join is not None
    assert report.codification_source_join.underlying_replay.input_count == 0
    assert report.codification_unresolved_mapping_ids
    assert report.codification_source_join.relation_ledger.branch_count == 1
    assert not report.codification_source_join.replay_authorized


def test_source_witnessed_act_reference_rekey_with_inserted_catchline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A typed inserted subsection owns its enacted catchline and Act-relative
    # reference.  The comparison projection may remove/rekey both only when the
    # complete oracle text proves that exact composed shape.
    def _htm(body: str) -> bytes:
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>"
            "<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 40 -->"
            '<!-- field-start:head --><h3 class="section-head">&sect;40. Test</h3>'
            "<!-- field-end:head --><!-- field-start:statute -->"
            f'<p class="statutory-body">{body}</p>'
            "<!-- field-end:statute --></div></body></html>"
        ).encode()

    child_text = (
        "“(d) Prohibition on Simultaneous Service.—An individual serving under "
        "section 103K and as another officer.”"
    )
    operation = LegalOperation(
        op_id="PL 99-405#insert-catchline",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("title", "99"), ("section", "40"))),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text=child_text,
            children=(
                IRNode(
                    kind=IRNodeKind.SUBSECTION,
                    label="d",
                    text=child_text,
                ),
            ),
        ),
        source=OperationSource(statute_id="PL 99-405", enacted="2024-01-01"),
    )
    mapping = USActSectionReferenceMapping(
        source_statute_id="PL 99-405",
        source_instruction_id="PL 99-405#parent-chapeau",
        source_text=(
            "Section 103G of the National Security Act of 1947 "
            "(99 U.S.C. 40) is amended—"
        ),
        act_section="103K",
        target=LegalAddress(path=(("title", "99"), ("section", "98e"))),
    )

    class _Report:
        enacted = "2024-01-01"
        instructions = ()
        reference_mappings = (mapping,)

        def operations(self) -> tuple[LegalOperation, ...]:
            return (operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )
    report = build_us_dry_run(
        before_htm=_htm("Existing."),
        after_htm=_htm(
            "Existing. An individual serving under section 98e of this title "
            "and as another officer."
        ),
        plaw_blobs={"PL 99-405": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    row = report.rows[0]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_ACT_SECTION_INSERT_CATCHLINE_REKEY_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "(d) Prohibition on Simultaneous Service" in row.materialized_text
    assert "section 103K" in row.materialized_text
    assert "(d) Prohibition on Simultaneous Service" not in row.oracle_text
    assert "section 98e of this title" in row.oracle_text

    negative = build_us_dry_run(
        before_htm=_htm("Existing."),
        after_htm=_htm(
            "Existing. (d) Prohibition on Simultaneous Service.—An individual "
            "serving under section 98e of this title and as another officer."
        ),
        plaw_blobs={"PL 99-405": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert negative.rows[0].rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert negative.rows[0].disposition == DISPOSITION_LAWVM_WRONG


def test_source_witnessed_cross_reference_rekey_is_oracle_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The source mapping operation is a typed witness, not a comparison guess.
    # It targets Title 50 while the scored corpus is Title 99: codification
    # rekeys may be declared in one title and projected into another title's
    # references by OLRC.  A separate section 40 retains the old reference in
    # its enacted text while the oracle carries the mapped reference.
    def _htm(section40: str, section41: str) -> bytes:
        bodies = []
        for number, body in (("40", section40), ("41", section41)):
            bodies.append(
                f"<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. {number} -->"
                f'<!-- field-start:head --><h3 class="section-head">&sect;{number}. Test</h3>'
                "<!-- field-end:head --><!-- field-start:statute -->"
                f'<p class="statutory-body">{body}</p>'
                "<!-- field-end:statute -->"
            )
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body>"
            + "<div>"
            + "".join(bodies)
            + "</div>"
            + "</body></html>"
        ).encode("utf-8")

    source = OperationSource(statute_id="PL 99-400", enacted="2023-01-01")
    state_op = LegalOperation(
        op_id="PL 99-400#state",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "40"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="state", occurrence=1),
            replacement="State",
        ),
        source=source,
    )
    mapping_op = LegalOperation(
        op_id="PL 99-400#section-rekey",
        sequence=2,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "50"), ("section", "41"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="section 2432", occurrence=1),
            replacement="section 4351",
        ),
        source=source,
    )

    class _Report:
        enacted = "2023-01-01"
        instructions = ()

        def operations(self) -> tuple[LegalOperation, ...]:
            return (state_op, mapping_op)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )
    before = _htm(
        "The agency uses section 2432 of this title in its existing state.",
        "The agency uses section 2432 of this title.",
    )
    after = _htm(
        "The agency uses section 4351 of this title in its existing State.",
        "The agency uses section 2432 of this title.",
    )
    report = build_us_dry_run(
        before_htm=before,
        after_htm=after,
        plaw_blobs={"PL 99-400": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    rows = {row.section_key: row for row in report.rows}
    assert rows["99:40"].disposition == DISPOSITION_ORACLE_SUSPECT
    assert rows["99:40"].rule_id == US_DRY_RUN_RESIDUAL_ORACLE_CROSS_REFERENCE_REKEY_RULE_ID
    assert "section 2432" in rows["99:40"].materialized_text
    assert any(
        refusal.op_id == "PL 99-400#section-rekey"
        and refusal.rule_id == US_DRY_RUN_REFUSED_TARGET_NOT_TITLE_RULE_ID
        for refusal in report.refusals
    )

    # A different oracle reference is not explained by the witnessed mapping and
    # remains billable as a normal materialization mismatch.
    bad_after = _htm(
        "The agency uses section 9999 of this title in its existing State.",
        "The agency uses section 4351 of this title.",
    )
    negative = build_us_dry_run(
        before_htm=before,
        after_htm=bad_after,
        plaw_blobs={"PL 99-400": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert negative.rows[0].rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert negative.rows[0].disposition == DISPOSITION_LAWVM_WRONG

    # A section-label prefix is not the witnessed reference: ``section 2432a``
    # must not be rewritten or laundered through the rekey classifier.
    suffix_negative = build_us_dry_run(
        before_htm=before,
        after_htm=_htm(
            "The agency uses section 2432a of this title in its existing State.",
            "The agency uses section 4351 of this title.",
        ),
        plaw_blobs={"PL 99-400": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert suffix_negative.rows[0].rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert suffix_negative.rows[0].disposition == DISPOSITION_LAWVM_WRONG


def test_source_witnessed_usc_reference_rekey_is_oracle_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A complete U.S.C. citation is the source witness.  The mapping section is
    # amended from the old citation to the new one, while a sibling section
    # retains the old citation in its enacted text and the oracle applies the
    # same codification rekey editorially.
    def _htm(section40: str, section41: str) -> bytes:
        bodies = []
        for number, body in (("40", section40), ("41", section41)):
            bodies.append(
                f"<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. {number} -->"
                f'<!-- field-start:head --><h3 class="section-head">&sect;{number}. Test</h3>'
                "<!-- field-end:head --><!-- field-start:statute -->"
                f'<p class="statutory-body">{body}</p>'
                "<!-- field-end:statute -->"
            )
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body>"
            + "<div>"
            + "".join(bodies)
            + "</div>"
            + "</body></html>"
        ).encode("utf-8")

    source = OperationSource(statute_id="PL 99-401", enacted="2023-01-01")
    state_op = LegalOperation(
        op_id="PL 99-401#state",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "40"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="state", occurrence=1),
            replacement="State",
        ),
        source=source,
    )
    mapping_op = LegalOperation(
        op_id="PL 99-401#usc-rekey",
        sequence=2,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "41"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="50 U.S.C. 401a(4)", occurrence=1),
            replacement="50 U.S.C. 3003(4)",
        ),
        source=source,
    )

    class _Report:
        enacted = "2023-01-01"
        instructions = ()

        def operations(self) -> tuple[LegalOperation, ...]:
            return (state_op, mapping_op)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )
    before = _htm(
        "The agency uses (50 U.S.C. 401a(4)) in its existing state.",
        "The mapping uses (50 U.S.C. 401a(4)).",
    )
    after = _htm(
        "The agency uses (50 U.S.C. 3003(4)) in its existing State.",
        "The mapping uses (50 U.S.C. 3003(4)).",
    )
    report = build_us_dry_run(
        before_htm=before,
        after_htm=after,
        plaw_blobs={"PL 99-401": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    rows = {row.section_key: row for row in report.rows}
    assert rows["99:40"].disposition == DISPOSITION_ORACLE_SUSPECT
    assert rows["99:40"].rule_id == US_DRY_RUN_RESIDUAL_ORACLE_CROSS_REFERENCE_REKEY_RULE_ID
    assert "50 U.S.C. 401a(4)" in rows["99:40"].materialized_text
    assert "50 U.S.C. 3003(4)" in rows["99:40"].oracle_text
    assert rows["99:41"].row_status == USDryRunRowStatus.AGREE

    # A longer citation is a distinct typed reference, not a prefix match for
    # the witnessed ``401a(4)`` citation.
    negative = build_us_dry_run(
        before_htm=before,
        after_htm=_htm(
            "The agency uses (50 U.S.C. 401a(4)(A)) in its existing State.",
            "The mapping uses (50 U.S.C. 3003(4)).",
        ),
        plaw_blobs={"PL 99-401": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert negative.rows[0].rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert negative.rows[0].disposition == DISPOSITION_LAWVM_WRONG


def test_source_witnessed_retained_text_patch_is_oracle_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # An explicit source patch changes one unique phrase, but the after-edition
    # retains the exact before text.  The source patch is the authority for the
    # materialization; the oracle-retention finding is comparison-only.
    def _htm(body: str) -> bytes:
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body>"
            '<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 40 -->'
            '<!-- field-start:head --><h3 class="section-head">&sect;40. Test</h3>'
            "<!-- field-end:head --><!-- field-start:statute -->"
            f'<p class="statutory-body">{body}</p>'
            "<!-- field-end:statute --></body></html>"
        ).encode()

    source = OperationSource(statute_id="PL 99-402", enacted="2023-01-01")
    operation = LegalOperation(
        op_id="PL 99-402#retained-patch",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "40"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="paragraph (3)"),
            replacement="paragraph (3) or (4)",
        ),
        source=source,
    )
    second_operation = LegalOperation(
        op_id="PL 99-402#retained-patch-2",
        sequence=2,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "40"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="section 101"),
            replacement="section 102",
        ),
        source=source,
    )

    class _Report:
        enacted = "2023-01-01"
        instructions = ()

        def operations(self) -> tuple[LegalOperation, ...]:
            return (operation, second_operation)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )
    before = _htm("The rule refers to paragraph (3) under section 101.")
    report = build_us_dry_run(
        before_htm=before,
        after_htm=before,
        plaw_blobs={"PL 99-402": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    row = report.rows[0]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_RETAINED_SOURCE_TEXT_PATCH_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "paragraph (3) or (4)" in row.materialized_text
    assert "section 102" in row.materialized_text
    assert row.oracle_text == row.before_text

    # An ambiguous repeated anchor is not admitted by the projection; the
    # source patch remains a billable mismatch instead of being laundered as
    # oracle retention.
    ambiguous = build_us_dry_run(
        before_htm=_htm(
            "paragraph (3) appears twice: paragraph (3) under section 101."
        ),
        after_htm=_htm(
            "paragraph (3) appears twice: paragraph (3) under section 101."
        ),
        plaw_blobs={"PL 99-402": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert ambiguous.rows[0].rule_id == US_DRY_RUN_RESIDUAL_CLAIMED_BUT_ORACLE_UNCHANGED_RULE_ID
    assert ambiguous.rows[0].disposition == DISPOSITION_LAWVM_WRONG


def test_source_witnessed_boundary_comma_cleanup_is_oracle_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The source replacement ends immediately before a comma retained by the
    # enacted text; OLRC removes exactly that comma.  Only the comparison row is
    # projected—the materialized punctuation remains source-faithful.
    def _htm(body: str) -> bytes:
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body>"
            '<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 40 -->'
            '<!-- field-start:head --><h3 class="section-head">&sect;40. Test</h3>'
            "<!-- field-end:head --><!-- field-start:statute -->"
            f'<p class="statutory-body">{body}</p>'
            "<!-- field-end:statute --></body></html>"
        ).encode()

    operation = LegalOperation(
        op_id="PL 99-403#punctuation",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "40"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="old phrase"),
            replacement="new phrase",
        ),
        source=OperationSource(statute_id="PL 99-403", enacted="2023-01-01"),
    )

    class _Report:
        enacted = "2023-01-01"
        instructions = ()

        def operations(self) -> tuple[LegalOperation, ...]:
            return (operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )
    report = build_us_dry_run(
        before_htm=_htm("The old phrase, and the remaining rule."),
        after_htm=_htm("The new phrase and the remaining rule."),
        plaw_blobs={"PL 99-403": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    row = report.rows[0]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_PUNCTUATION_AFTER_SOURCE_PATCH_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "new phrase, and" in row.materialized_text

    # A comma elsewhere in the section is not adjacent to the source boundary;
    # the same operation must remain a normal mismatch.
    negative = build_us_dry_run(
        before_htm=_htm("The old phrase, and another comma, remains."),
        after_htm=_htm("The new phrase, and another comma remains."),
        plaw_blobs={"PL 99-403": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert negative.rows[0].rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert negative.rows[0].disposition == DISPOSITION_LAWVM_WRONG


def test_source_witnessed_oracle_terminal_period_is_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A source patch must not invent a terminal period the oracle adds."""
    def _htm(body: str) -> bytes:
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body>"
            '<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 40 -->'
            '<!-- field-start:head --><h3 class="section-head">&sect;40. Test</h3>'
            "<!-- field-end:head --><!-- field-start:statute -->"
            f'<p class="statutory-body">{body}</p>'
            "<!-- field-end:statute --></body></html>"
        ).encode()

    operation = LegalOperation(
        op_id="PL 99-404#punctuation",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "40"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="old phrase"),
            replacement="new phrase",
        ),
        source=OperationSource(statute_id="PL 99-404", enacted="2023-01-01"),
    )

    class _Report:
        enacted = "2023-01-01"
        instructions = ()

        def operations(self) -> tuple[LegalOperation, ...]:
            return (operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )
    report = build_us_dry_run(
        before_htm=_htm("The old phrase"),
        after_htm=_htm("The new phrase."),
        plaw_blobs={"PL 99-404": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    row = report.rows[0]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_PUNCTUATION_AFTER_SOURCE_PATCH_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.materialized_text.endswith("new phrase")
    assert row.oracle_text.endswith("new phrase.")

    # A terminal period unrelated to the replacement boundary remains a normal
    # mismatch; the classifier must not launder arbitrary punctuation changes.
    negative = build_us_dry_run(
        before_htm=_htm("The old phrase remains. Later."),
        after_htm=_htm("The new phrase remains. Later"),
        plaw_blobs={"PL 99-404": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert negative.rows[0].rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert negative.rows[0].disposition == DISPOSITION_LAWVM_WRONG


def test_source_witnessed_boundary_space_cleanup_is_oracle_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The enacted replacement drops the leading space carried by a comma-prefixed
    # match (`, old` -> `new`), so literal source-faithful composition yields
    # `titlenew`.  OLRC restores one word-boundary space; classify only that exact
    # comparison projection and never mutate the materialized text.
    def _htm(body: str) -> bytes:
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body>"
            '<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 41 -->'
            '<!-- field-start:head --><h3 class="section-head">&sect;41. Test</h3>'
            "<!-- field-end:head --><!-- field-start:statute -->"
            f'<p class="statutory-body">{body}</p>'
            "<!-- field-end:statute --></body></html>"
        ).encode()

    operation = LegalOperation(
        op_id="PL 99-405#boundary-space",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "41"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text=", old", occurrence=0),
            replacement="new",
        ),
        source=OperationSource(
            statute_id="PL 99-405",
            enacted="2023-01-01",
            raw_text='by striking ", old" and inserting "new"',
        ),
    )

    class _Report:
        enacted = "2023-01-01"
        instructions = ()

        def operations(self) -> tuple[LegalOperation, ...]:
            return (operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )
    report = build_us_dry_run(
        before_htm=_htm("The title, old phrase remains."),
        after_htm=_htm("The title new phrase remains."),
        plaw_blobs={"PL 99-405": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    row = report.rows[0]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_BOUNDARY_SPACE_AFTER_SOURCE_PATCH_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert "titlenew" in row.materialized_text
    assert "title new" in row.oracle_text

    # A missing space not witnessed at the source patch boundary must remain a
    # normal mismatch rather than being laundered into the projection family.
    negative = build_us_dry_run(
        before_htm=_htm("The title, old phrase remains."),
        after_htm=_htm("The title new phrase remains. Additional oracle text."),
        plaw_blobs={"PL 99-405": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert negative.rows[0].rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert negative.rows[0].disposition == DISPOSITION_LAWVM_WRONG


def test_source_witnessed_enacted_date_expansion_is_oracle_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The enacted source names a future enactment date; the OLRC after-edition
    # resolves that phrase to the exact date carried by OperationSource.enacted.
    # The source phrase remains the materialized witness.
    def _htm(body: str) -> bytes:
        return (
            '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            "<title>T99</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body>"
            '<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. 42 -->'
            '<!-- field-start:head --><h3 class="section-head">&sect;42. Test</h3>'
            "<!-- field-end:head --><!-- field-start:statute -->"
            f'<p class="statutory-body">{body}</p>'
            "<!-- field-end:statute --></body></html>"
        ).encode()

    replacement = (
        "until the date of the enactment of the "
        "Intelligence Authorization Act for Fiscal Year 2024"
    )
    operation = LegalOperation(
        op_id="PL 99-406#enacted-date",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("title", "99"), ("section", "42"))),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="or more frequently as needed", occurrence=0),
            replacement=replacement,
        ),
        source=OperationSource(
            statute_id="PL 99-406",
            enacted="2023-12-22",
            raw_text=(
                'by striking "or more frequently as needed" and inserting '
                f'"{replacement}"'
            ),
        ),
    )

    class _Report:
        enacted = "2023-12-22"
        instructions = ()

        def operations(self) -> tuple[LegalOperation, ...]:
            return (operation,)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )
    report = build_us_dry_run(
        before_htm=_htm("The list updates or more frequently as needed."),
        after_htm=_htm("The list updates until December 22, 2023."),
        plaw_blobs={"PL 99-406": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    row = report.rows[0]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_ENACTED_DATE_EXPANSION_AFTER_SOURCE_PATCH_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert replacement in row.materialized_text
    assert "December 22, 2023" in row.oracle_text

    # A second oracle difference keeps this source-backed date expansion in the
    # ordinary replay-bug lane rather than laundering unrelated text.
    negative = build_us_dry_run(
        before_htm=_htm("The list updates or more frequently as needed."),
        after_htm=_htm("The list updates until December 22, 2023. Extra."),
        plaw_blobs={"PL 99-406": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    assert negative.rows[0].rule_id == US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
    assert negative.rows[0].disposition == DISPOSITION_LAWVM_WRONG


@pytest.mark.skipif(
    not _usc_editions_present((2014, 2016), 23),
    reason="USC 2014/2016 Title 23 editions not present in the canonical archive",
)
def test_real_title23_607_source_patch_terminal_period_is_oracle_projection() -> None:
    # Real-corpus witness: PL 114-94 §2001(f) replaces ``this chapter`` with
    # ``the TIFIA program``.  The source-faithful before/after body omits the
    # terminal period, while the OLRC projection supplies one at the replacement
    # boundary; classify that one-character oracle surface delta only.
    from lawvm.us_federal.bench import derive_window_law_locators
    from lawvm.us_federal.dry_run import build_us_dry_run_from_archive
    from lawvm.us_federal.sources import open_us_federal_farchive

    archive = open_us_federal_farchive(readonly=True)
    try:
        locators = derive_window_law_locators(
            archive, title=23, before_year=2014, after_year=2016
        )
        assert locators is not None
        report = build_us_dry_run_from_archive(
            archive,
            title=23,
            before_year=2014,
            after_year=2016,
            plaw_locators=locators,
        )
    finally:
        archive.close()

    row = {item.section_key: item for item in report.rows}["23:607"]
    assert row.rule_id == US_DRY_RUN_RESIDUAL_ORACLE_PUNCTUATION_AFTER_SOURCE_PATCH_RULE_ID
    assert row.disposition == DISPOSITION_ORACLE_SUSPECT
    assert row.materialized_text.endswith("the TIFIA program")
    assert row.oracle_text.endswith("the TIFIA program.")


# ---------------------------------------------------------------------------
# Section-level rekey followed by reinsertion: preserve both identities
# ---------------------------------------------------------------------------


def test_section_renumber_vacated_destination_is_source_witnessed_and_scoped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A section rekey must move the old body before a new section is inserted.

    The positive case drives the production ``build_us_dry_run`` lane: the
    source RENUMBER is followed by an exact-catchline INSERT at the vacated
    label, yielding one agreeing row at each identity and one typed migration
    observation.  The negative case keeps the destination occupied; the
    migration rule must stay off and the ordinary structural refusal remains
    visible instead of overwriting that sibling.
    """

    def _htm(section_bodies: dict[str, str]) -> bytes:
        sections = []
        for number, body in section_bodies.items():
            sections.append(
                f"<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. {number} -->"
                '<!-- field-start:head --><h3 class="section-head">'
                f"&sect;{number}. Test section</h3><!-- field-end:head -->"
                '<!-- field-start:statute --><p class="statutory-body">'
                f"{body}</p><!-- field-end:statute -->"
                '<!-- field-start:sourcecredit --><p class="source-credit">'
                "(Pub. L. 99&ndash;1, Jan. 1, 2020, 100 Stat. 1.)"
                "</p><!-- field-end:sourcecredit -->"
            )
        return (
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T99 rekey'
            "</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>"
            + "".join(sections)
            + "</div></body></html>"
        ).encode("utf-8")

    source = OperationSource(statute_id="PL 99-401", enacted="2024-01-01")
    source_address = LegalAddress(
        path=(("title", "99"), ("section", "40"))
    )
    destination_address = LegalAddress(
        path=(("title", "99"), ("section", "41"))
    )
    renumber = LegalOperation(
        op_id="PL 99-401#renumber-40-to-41",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=source_address,
        destination=destination_address,
        source=source,
    )
    insert = LegalOperation(
        op_id="PL 99-401#insert-40",
        sequence=2,
        action=StructuralAction.INSERT,
        target=source_address,
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="40",
            text="§ 40. New section heading“New body.",
        ),
        source=source,
    )

    class _Report:
        enacted = "2024-01-01"
        instructions = ()

        def operations(self) -> tuple[LegalOperation, ...]:
            return (renumber, insert)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )
    positive = build_us_dry_run(
        before_htm=_htm({"40": "Old body."}),
        after_htm=_htm({"40": "New body.", "41": "Old body."}),
        plaw_blobs={"PL 99-401": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    rows = {row.section_key: row for row in positive.rows}
    assert set(rows) == {"99:40", "99:41"}
    assert rows["99:40"].row_status == USDryRunRowStatus.AGREE
    assert rows["99:40"].before_text == ""
    assert rows["99:40"].materialized_text == "New body."
    assert rows["99:41"].row_status == USDryRunRowStatus.AGREE
    assert rows["99:41"].target_address == str(destination_address)
    assert rows["99:41"].materialized_text == "Old body."
    assert not positive.refusals
    assert [observation.rule_id for observation in positive.migration_observations] == [
        US_DRY_RUN_SECTION_RENUMBER_VACATED_DESTINATION_RULE_ID
    ]
    assert positive.migration_observations[0].state == "materialized"

    # A populated destination is not a vacated-destination witness.  The
    # structural RENUMBER stays refused and the later INSERT is not allowed to
    # consume or overwrite the occupied sibling.
    negative = build_us_dry_run(
        before_htm=_htm({"40": "Old body.", "41": "Occupied body."}),
        after_htm=_htm({"40": "New body.", "41": "Occupied body."}),
        plaw_blobs={"PL 99-401": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    negative_row = {row.section_key: row for row in negative.rows}["99:40"]
    assert negative_row.disposition == DISPOSITION_LAWVM_WRONG
    assert negative_row.materialized_text.startswith("Old body.")
    assert negative.migration_observations == ()
    assert any(
        refusal.rule_id == US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID
        for refusal in negative.refusals
    )


def test_same_wave_inserted_section_follows_typed_section_renumber(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A newly inserted section can move once, only with an exact pair witness.

    This is the section-level analogue of the running-node rekey lane: the
    source section is absent from the before edition, so a generic structural
    RENUMBER must not be applied. The typed INSERT body may move only when the
    destination is vacant and no competing operation touches either identity.
    """

    def _htm(section_bodies: dict[str, str]) -> bytes:
        sections = []
        for number, body in section_bodies.items():
            sections.append(
                f"<!-- expcite:TITLE 99!@!CHAPTER 1!@!Sec. {number} -->"
                '<!-- field-start:head --><h3 class="section-head">'
                f"&sect;{number}. Test section</h3><!-- field-end:head -->"
                '<!-- field-start:statute --><p class="statutory-body">'
                f"{body}</p><!-- field-end:statute -->"
                '<!-- field-start:sourcecredit --><p class="source-credit">'
                "(Pub. L. 99&ndash;1, Jan. 1, 2020, 100 Stat. 1.)"
                "</p><!-- field-end:sourcecredit -->"
            )
        return (
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T99 created rekey'
            "</title><!-- AUTHORITIES-USC-TITLE-ENUM:99 --></head><body><div>"
            + "".join(sections)
            + "</div></body></html>"
        ).encode("utf-8")

    source = OperationSource(statute_id="PL 99-402", enacted="2024-01-01")
    source_address = LegalAddress(
        path=(("title", "99"), ("section", "40"))
    )
    destination_address = LegalAddress(
        path=(("title", "99"), ("section", "41"))
    )
    insert = LegalOperation(
        op_id="PL 99-402#insert-40",
        sequence=1,
        action=StructuralAction.INSERT,
        target=source_address,
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="40",
            text="§ 40. Created section heading“Created body.",
        ),
        source=source,
    )
    renumber = LegalOperation(
        op_id="PL 99-402#renumber-40-to-41",
        sequence=2,
        action=StructuralAction.RENUMBER,
        target=source_address,
        destination=destination_address,
        source=source,
    )

    class _Report:
        enacted = "2024-01-01"
        instructions = ()

        def operations(self) -> tuple[LegalOperation, ...]:
            return (insert, renumber)

    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _Report(),
    )
    positive = build_us_dry_run(
        before_htm=_htm({}),
        after_htm=_htm({"41": "Created body."}),
        plaw_blobs={"PL 99-402": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    rows = {row.section_key: row for row in positive.rows}
    assert set(rows) == {"99:41"}
    assert rows["99:41"].row_status is USDryRunRowStatus.AGREE
    assert rows["99:41"].target_address == str(destination_address)
    assert rows["99:41"].materialized_text == "Created body."
    assert not positive.refusals
    assert [observation.rule_id for observation in positive.migration_observations] == [
        US_DRY_RUN_SECTION_RENUMBER_CREATED_DESTINATION_RULE_ID
    ]
    assert positive.migration_observations[0].from_address == str(source_address)
    assert positive.migration_observations[0].to_address == str(destination_address)

    # A populated destination is not a created-source migration witness. The
    # INSERT may still land at its named source section, but the structural
    # RENUMBER stays visible and cannot overwrite the incumbent destination.
    negative = build_us_dry_run(
        before_htm=_htm({"41": "Occupied body."}),
        after_htm=_htm({"40": "Created body.", "41": "Occupied body."}),
        plaw_blobs={"PL 99-402": b"<uslm/>"},
        title=99,
        before_year="2023",
        after_year="2024",
    )
    negative_rows = {row.section_key: row for row in negative.rows}
    assert negative_rows["99:40"].row_status is USDryRunRowStatus.AGREE
    assert negative.migration_observations == ()
    assert any(
        refusal.rule_id == US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID
        and refusal.op_id == renumber.op_id
        for refusal in negative.refusals
    )


# ---------------------------------------------------------------------------
# Amend-to-read whole-section payload: project off the leaked catchline
# ---------------------------------------------------------------------------


def test_whole_section_replace_projects_off_its_own_catchline() -> None:
    # "Section 2196 is amended to read as follows: §2196. <heading> “(a) ..." — the
    # payload opens with the section's own catchline before the quoted body. The
    # body-only oracle surface carries the catchline in the heading, not the
    # statutory text, so the materialized body must NOT include the catchline.
    op = LegalOperation(
        op_id="amend-to-read-2196",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("title", "10"), ("section", "2196"))),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="2196",
            text=(
                "§ 2196. Manufacturing engineering education program"
                "“(a) Establishment.—(1) The Secretary shall establish a program."
            ),
        ),
    )
    outcome = _materialize_one(op, "(a) old body.")
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    # The catchline is projected off; the quoted body is retained verbatim (the
    # quotes are oracle editorial, undone only at comparison, never here).
    assert materialized.startswith("“(a) Establishment.—")
    assert "§ 2196." not in materialized
    assert "Manufacturing engineering education program" not in materialized


def test_flattened_whole_section_replace_projects_off_its_own_catchline() -> None:
    """The flat transport form is admitted only at a proven body marker."""
    op = LegalOperation(
        op_id="amend-to-read-flat-218",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("title", "23"), ("section", "218"))),
        source=OperationSource(
            statute_id="PL 117-58",
            raw_text=(
                "Section 218 is amended to read as follows:“§ 218. Alaska Highway"
                "“(a) Recognizing the benefits of the highway."
            ),
        ),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text="§ 218. Alaska Highway (a) Recognizing the benefits of the highway.",
        ),
    )
    projections = []
    outcome = _materialize_one(
        op,
        "(a) old body.",
        section_catchline_projections=projections,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    assert materialized == "(a) Recognizing the benefits of the highway."
    assert len(projections) == 1
    assert projections[0].rule_id == US_DRY_RUN_SECTION_CATCHLINE_BODY_PROJECTION_RULE_ID
    assert projections[0].body_marker == "(a)"


def test_flattened_catchline_projection_refuses_unwitnessed_parenthetical() -> None:
    """A cross-reference ``(a)`` cannot authorize a heading/body cut."""
    op = LegalOperation(
        op_id="amend-to-read-unwitnessed-parenthetical",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("title", "23"), ("section", "3084"))),
        source=OperationSource(
            statute_id="PL synthetic",
            raw_text="Section 3084 is amended; no quoted section body follows.",
        ),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text="§ 3084. Heading referring to subsection (a) for details.",
        ),
    )
    projections = []
    outcome = _materialize_one(
        op,
        "(a) old body.",
        section_catchline_projections=projections,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, _signal_rule_id, _disp = outcome
    assert materialized == "§ 3084. Heading referring to subsection (a) for details."
    assert projections == []


def test_typed_section_insert_keeps_catchline_projection_observation() -> None:
    """Typed descendants drive replay while the catchline remains accounted."""
    payload_text = "§ 257. Supplemental examinations (a) A source-owned body."
    operation = LegalOperation(
        op_id="typed-section-catchline-projection",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("title", "35"), ("section", "257"))),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text=payload_text,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="257",
                    text="(a) A source-owned body.",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="a",
                            text="(a) A source-owned body.",
                        ),
                    ),
                ),
            ),
        ),
        source=OperationSource(
            statute_id="PL synthetic",
            raw_text=(
                "by adding the following new section: "
                "§ 257. Supplemental examinations (a) A source-owned body."
            ),
        ),
    )
    projections: list[USDryRunSectionCatchlineProjection] = []
    outcome = _materialize_one(
        operation,
        "",
        section_catchline_projections=projections,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, _disposition = outcome
    assert signal_rule_id == ""
    assert materialized == "(a) A source-owned body."
    assert len(projections) == 1
    projection = projections[0]
    assert projection.mode == "typed_child"
    assert projection.section_number == "257"
    assert projection.body_marker == "(a)"


@pytest.mark.skipif(
    not _usc_editions_present((2010, 2012), 35)
    or not _usc_editions_present((2020, 2022), 23),
    reason="canonical USC Title 35/23 editions not present in the archive",
)
def test_real_whole_section_catchline_projection_closes_flat_payload_rows() -> None:
    """Real flat whole-section payloads no longer bill as replay mismatches."""
    from lawvm.us_federal.bench import DEFAULT_CORPUS_PATH, evaluate_window, load_corpus
    from lawvm.us_federal.sources import open_us_federal_farchive
    from lawvm.tools.us_anchor_manifest import _repo_root

    corpus = {
        window.key: window
        for window in load_corpus(_repo_root() / DEFAULT_CORPUS_PATH)
    }
    archive = open_us_federal_farchive(readonly=True)
    try:
        checks = {
            "title35:2010->2012": ("35:257", "35:299"),
            "title23:2020->2022": ("23:218", "23:331", "23:177", "23:178", "23:179"),
        }
        for window_key, section_keys in checks.items():
            result = evaluate_window(archive, corpus[window_key])
            assert result.report is not None
            rows = {row.section_key: row for row in result.report.rows}
            projections = {
                f"{result.report.title}:{projection.section_number}"
                for projection in result.report.section_catchline_projections
            }
            for section_key in section_keys:
                row = rows[section_key]
                assert row.disposition != DISPOSITION_LAWVM_WRONG
                assert not row.materialized_text.lstrip().startswith("§")
                # §218 carries a typed SECTION child, so its catchline/body
                # projection is owned by that child rather than the flat-marker
                # observation lane.  The other witnesses are deliberately flat.
                if section_key != "23:218":
                    assert section_key in projections
    finally:
        archive.close()


def test_whole_section_replace_keeps_payload_when_catchline_not_delimitable() -> None:
    # A renamed-heading payload with NO quoted-body marker cannot be delimited
    # safely (the heading may carry internal periods), so the payload is kept
    # verbatim — the residual stays visible, never a guessed cut.
    op = LegalOperation(
        op_id="amend-to-read-no-quote",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("title", "10"), ("section", "3084"))),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="3084",
            text="§ 3084. Chief of Veterinary Corps",
        ),
    )
    outcome = _materialize_one(op, "(a) old body.")
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    # Kept verbatim (no curly-quote body marker to delimit the catchline at).
    assert materialized == "§ 3084. Chief of Veterinary Corps"


# ---------------------------------------------------------------------------
# INSERT catchline-mismatch refusal (§1.1: no silent target hijacking)
# ---------------------------------------------------------------------------

# Real witness: PL 110-246 SEC. 416 ("ANNUAL REPORT.") creates USC 7:228d. The
# amendatory lowerer dispatched the INSERT op with the Verbatim PL section
# heading ``SEC. 416.`` as the leading catchline of the payload, but routed the
# op target onto the *existing* USC 7:228d. The pre-existing dry-run appended
# the new section's body to the existing section's body, producing a 5752-char
# materialization against a 376-char oracle — a 15.3x over-insert ``lawvm_wrong``
# row. The same audit class is present on PL 110-246 SEC. 209 -> 7:7511 (over-
# insert 10.7x). 123 such mis-routed INSERT ops were identified across the
# 14 high-activity windows in the post-classification-index bench.


def _insert_catchline_mismatch_op(
    *,
    target_section: str = "228d",
    payload_text: str = (
        "SEC. 416. ANNUAL REPORT."
        "“(a) In General.—Not later than March 1 of each year, the "
        "Secretary shall submit to Congress and make publicly available "
        "a report that—“(1) states, for the preceding year, separately for "
        "livestock and poultry and separately by enforcement area category."
    ),
) -> LegalOperation:
    return LegalOperation(
        op_id="PL 110-246#instr640",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(("title", "7"), ("section", target_section))
        ),
        payload=IRNode(
            kind=IRNodeKind.SECTION, label=target_section, text=payload_text
        ),
    )


def test_insert_with_statutes_at_large_catchline_for_a_different_section_is_refused() -> None:
    """§1.1 guard-liveness: a whole-section INSERT whose payload opens with a
    different section's catchline (here Statutes-at-Large ``SEC. 416.`` for
    an op targeting ``7:228d``) is REFUSED — never composed as a wrong
    materialization that appends another section's body to this target.

    Real witness: PL 110-246 SEC. 416 creates USC 7:228d (a NEW section); the
    amendatory lowerer mis-routed the op to the existing target ``title:7/
    section:228d``. Faithfully appending the body would produce a 15x over-
    insert over the unchanged 376-char oracle (the section is unchanged
    in the oracle: PL 110-246 SEC. 416 is a creation elsewhere).

    AGENTS.md §0/§1.1: a mis-routed op is preserved as a typed refusal, never
    silently composed. The refusal embeds the offending payload preview so
    a reviewer can triage without re-running extraction (§1.10).
    """
    from lawvm.us_federal.dry_run import (
        US_DRY_RUN_REFUSED_INSERT_CATCHLINE_MISMATCH_RULE_ID,
    )

    op = _insert_catchline_mismatch_op()
    before_text = (
        "Not later than March 1 of each year, the Secretary shall submit to "
        "Congress and make publicly available a report that— (1) assesses the "
        "general economic state of the cattle and hog industries."
    )
    outcome = _materialize_one(op, before_text)
    assert isinstance(outcome, USDryRunRefusal)
    assert outcome.rule_id == US_DRY_RUN_REFUSED_INSERT_CATCHLINE_MISMATCH_RULE_ID
    assert outcome.target_address == "title:7/section:228d"
    # The diagnostic embeds the offending payload preview (§1.10) — the
    # leading catchline_carrier must be visible without re-running extraction.
    assert "SEC. 416." in outcome.detail["payload_preview"]
    assert outcome.detail["target_section"] == "228d"
    assert outcome.detail["payload_catchline_section"] == "416"
    # The message distinguishes the catchline-section mismatch from any other
    # refusal class (no opaque "missing source" string; §1.10 says the
    # diagnostic must name the concrete fix path).
    assert "INSERT op targets section '228d'" in outcome.message
    assert "catchline for '416'" in outcome.message


def test_insert_with_uslm_catchline_for_a_different_section_is_refused() -> None:
    """Negative-side coverage for the USLM positive-law form ``§ <num>.`` of the
    same family. Real witness: PL 116-283 SEC. 1807 routed ``§ 3066.`` (USC
    5:3066) onto target ``10:2311``. Both catchline forms (USLM ``§`` and
    Statutes-at-Large ``SEC.``) route through the same detector.
    """
    from lawvm.us_federal.dry_run import (
        US_DRY_RUN_REFUSED_INSERT_CATCHLINE_MISMATCH_RULE_ID,
    )

    op = _insert_catchline_mismatch_op(
        target_section="2311",
        payload_text=(
            "§ 3066. Assignment and delegation of procurement functions and "
            "responsibilities: procurements for or with other agencies"
            "“(a) In General.—The head of an executive agency may delegate..."
        ),
    )
    outcome = _materialize_one(op, "(a) old body for section 2311.")
    assert isinstance(outcome, USDryRunRefusal)
    assert outcome.rule_id == US_DRY_RUN_REFUSED_INSERT_CATCHLINE_MISMATCH_RULE_ID
    assert outcome.detail["target_section"] == "2311"
    assert outcome.detail["payload_catchline_section"] == "3066"
    # The payload preview is the leading ~400 chars — covers the catchline and
    # part of the heading.
    assert "§ 3066." in outcome.detail["payload_preview"]


def test_insert_with_catchline_matching_target_section_is_not_refused() -> None:
    """Negative test: a legitimate whole-new-section insert whose payload
    catchline NAMES the target section is NOT refused. The op composes
    normally (catchline is projected off the body-only oracle surface).

    Guards against an over-broad refusal that would convert whole-new-section
    creation into a false-positive target-hijacking finding.
    """
    from lawvm.us_federal.dry_run import (
        US_DRY_RUN_REFUSED_INSERT_CATCHLINE_MISMATCH_RULE_ID,
    )

    op = _insert_catchline_mismatch_op(
        target_section="228d",
        payload_text=(
            "§ 228d. Annual report."
            "“(a) In General.—Not later than March 1 of each year..."
        ),
    )
    outcome = _materialize_one(op, "(a) old body.")
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    assert US_DRY_RUN_REFUSED_INSERT_CATCHLINE_MISMATCH_RULE_ID not in (
        materialized  # the rule_id cannot ride into the materialized text
    )
    # The matching catchline is projected off; the body survives under its own
    # subsection markers (per the existing strip_replacement_section_catchline
    # contract — confirmed by test_whole_section_replace_projects_off_its_own_catchline).
    assert "§ 228d." not in materialized
    assert "(a) In General." in materialized


def test_insert_body_only_payload_is_not_refused_by_catchline_check() -> None:
    """A body-only insert payload (no leading ``§`` or ``SEC.`` catchline) is
    NOT refused by the catchline-mismatch check. Body-only insert ops route
    through the pre-existing append path (the most common sub-section insert).
    """
    from lawvm.us_federal.dry_run import US_DRY_RUN_REFUSED_INSERT_CATCHLINE_MISMATCH_RULE_ID

    op = _insert_catchline_mismatch_op(
        target_section="228d",
        payload_text="“(a) A new subsection inserted at the end of section 228d.",
    )
    outcome = _materialize_one(op, "Existing body text.")
    assert not isinstance(outcome, USDryRunRefusal)
    materialized, signal_rule_id, _disp = outcome
    assert signal_rule_id == ""
    assert US_DRY_RUN_REFUSED_INSERT_CATCHLINE_MISMATCH_RULE_ID != signal_rule_id
    # Leading USLM wrapper quote is stripped (existing behavior).
    assert "Existing body text." in materialized
    assert "“" not in materialized


def _insert_catchline_mismatch_style_op_goes_through_full_dry_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Drives the refusal through the FULL composition path (guard-liveness
    per AGENTS.md §2.9): the catchline-mismatch refusal fires when the op is
    lowered by amendatory and routed through build_us_dry_run, not just when
    _materialize_one is called directly.
    """
    from lawvm.us_federal.dry_run import US_DRY_RUN_REFUSED_INSERT_CATCHLINE_MISMATCH_RULE_ID

    op = _insert_catchline_mismatch_op()
    before = (
        b'<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        b"<title>T7</title><!-- AUTHORITIES-USC-TITLE-ENUM:7 --></head><body><div>"
        b"<!-- expcite:TITLE 7!@!CHAPTER 64!@!Sec. 228d -->"
        b'<!-- field-start:head --><h3 class="section-head">&sect;228d. Existing body</h3>'
        b"<!-- field-end:head --><!-- field-start:statute -->"
        b'<p class="statutory-body">This is the existing body of section 228d.</p>'
        b"<!-- field-end:statute --></div></body></html>"
    )
    after = before  # oracle unchanged (the mis-routed insert never touched this section)

    class _OneOpReport:
        enacted = ""

        def operations(self) -> list[LegalOperation]:
            return [op]

    # Monkeypatch lower_plaw_amendatory so build_us_dry_run sees ONLY the
    # catchline-mismatch op. This drives the op through the full Phase 1 + Phase 2
    # composition path (the path real amendatory ops take), not just a unit test
    # of _materialize_one.
    monkeypatch.setattr(
        "lawvm.us_federal.dry_run.lower_plaw_amendatory",
        lambda *a, **k: _OneOpReport(),
    )
    report = build_us_dry_run(
        before_htm=before,
        after_htm=after,
        plaw_blobs={"PL 110-246": b"<uslm/>"},
        title=7,
        before_year="2006",
        after_year="2008",
    )

    # The mismatched INSERT must surface as a typed refusal, not as a row with
    # an inflated materialized_text (the §0/§1.1 contract).
    matching_refusals = [
        f for f in report.refusals
        if f.rule_id == US_DRY_RUN_REFUSED_INSERT_CATCHLINE_MISMATCH_RULE_ID
    ]
    assert matching_refusals, (
        "catchline-mismatch INSERT must surface as a typed refusal through "
        "the full build_us_dry_run path, not just _materialize_one"
    )
    assert len(matching_refusals) == 1
    refusal = matching_refusals[0]
    assert refusal.target_address == "title:7/section:228d"
    assert refusal.detail["target_section"] == "228d"
    assert refusal.detail["payload_catchline_section"] == "416"
    # No row is produced (the section's only op was refused; before-text
    # matched oracle anyway — but the row is suppressed because op_ids is
    # empty). This is the over-retention safe path: not a wrong materialization.
    rows_for_section = [
        r for r in report.rows if r.section_key == "7:228d"
    ]
    assert rows_for_section == []


def test_insert_catchline_mismatch_drives_full_dry_run_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wrapper that runs the full-path guard-liveness test as a real test
    function (so the class-style helper doesn't get collected as a test).
    """
    _insert_catchline_mismatch_style_op_goes_through_full_dry_run(monkeypatch)


# ---------------------------------------------------------------------------
# Composite ops on ONE sub-section node: running-node threading + dual-identical
# patch handling (the §130i canary). Two ops against the same node must compose on
# the running node text, and two SAME-anchor patches must each consume their own
# occurrence left-to-right — never collapse onto one occurrence.
# ---------------------------------------------------------------------------


def _section79_dual_anchor_htm() -> bytes:
    # §79: paragraph (a)(1) carries the anchor phrase "sections 4173(i)" TWICE, while
    # subsection (a)'s own line carries it ZERO times (the node scope must confine the
    # edit). Used to prove two SAME-anchor patches on one node consume their own
    # (distinct) occurrences in source order, and that a same-anchor patch with no
    # remaining occurrence is refused (the §130i single-occurrence shape).
    return (
        '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        "<title>T10</title><!-- AUTHORITIES-USC-TITLE-ENUM:10 --></head><body><div>"
        "<!-- expcite:TITLE 10!@!CHAPTER 1!@!Sec. 79 -->"
        '<!-- field-start:head --><h3 class="section-head">&sect;79. Dual anchor demo</h3>'
        "<!-- field-end:head --><!-- field-start:statute -->"
        '<p class="statutory-body">(a) The agency shall report as follows—</p>'
        '<p class="statutory-body-1em">(1) a base (as defined in sections 4173(i) of '
        "this title) and another base (as defined in sections 4173(i) of this title).</p>"
        "<!-- field-end:statute --></div></body></html>"
    ).encode()


_DUAL_ANCHOR_SEGMENTS = (("subsection", "a"), ("paragraph", "1"))


def _dual_anchor_op(op_id: str, sequence: int) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("title", "10"),
                ("section", "79"),
                ("subsection", "a"),
                ("paragraph", "1"),
            )
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="sections 4173(i)", occurrence=0),
            replacement="section 4173",
        ),
    )


def test_two_identical_patches_on_one_node_consume_distinct_occurrences_left_to_right() -> None:
    # The dual-identical-patch case: TWO ops with the SAME match_text
    # ("sections 4173(i)" -> "section 4173") target the SAME node, which carries the
    # anchor TWICE. Threaded on the running node text, patch 0 rewrites the LEFTMOST
    # occurrence and records the result; patch 1 then operates on the post-patch node
    # and rewrites the SECOND occurrence. They must NOT collapse onto one occurrence.
    doc = parse_usc_title_document(_section79_dual_anchor_htm(), title=10, year="2023")
    section = doc.section_by_number("79")
    assert section is not None
    before_text = section.statutory_text
    assert before_text.count("sections 4173(i)") == 2

    node_overrides: dict[tuple[tuple[str, str], ...], str] = {}
    running = before_text
    for op_id, seq in (("dual-0", 1), ("dual-1", 2)):
        op = _dual_anchor_op(op_id, seq)
        outcome = _materialize_one(
            op, running, before_section=section, node_overrides=node_overrides
        )
        assert not isinstance(outcome, USDryRunRefusal), outcome
        running, signal_rule_id, _disp = outcome
        assert signal_rule_id == ""

    # Both occurrences are consumed; neither survives, and no third edit happened.
    assert running.count("sections 4173(i)") == 0
    assert running.count("section 4173") == 2
    assert "(a) The agency shall report as follows" in running


def test_third_identical_patch_with_no_remaining_occurrence_is_refused_not_collapsed() -> None:
    # §130i canary shape: the node carries the anchor TWICE but THREE identical
    # same-anchor patches target it. The first two consume the two occurrences; the
    # THIRD finds no remaining anchor in the running node and is REFUSED as an absent
    # anchor — never collapsed onto a prior patch's edit, never a wrong materialization.
    doc = parse_usc_title_document(_section79_dual_anchor_htm(), title=10, year="2023")
    section = doc.section_by_number("79")
    assert section is not None
    before_text = section.statutory_text

    node_overrides: dict[tuple[tuple[str, str], ...], str] = {}
    running = before_text
    outcomes = []
    for op_id, seq in (("dual-0", 1), ("dual-1", 2), ("dual-2", 3)):
        op = _dual_anchor_op(op_id, seq)
        outcome = _materialize_one(
            op, running, before_section=section, node_overrides=node_overrides
        )
        outcomes.append(outcome)
        if isinstance(outcome, USDryRunRefusal):
            continue
        running, _rule, _disp = outcome

    # First two composed; the third is a typed absent-anchor refusal (no collapse).
    assert not isinstance(outcomes[0], USDryRunRefusal)
    assert not isinstance(outcomes[1], USDryRunRefusal)
    assert isinstance(outcomes[2], USDryRunRefusal)
    assert outcomes[2].rule_id == US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID
    # The two genuine occurrences are still both consumed; the refusal added nothing.
    assert running.count("section 4173") == 2
    assert running.count("sections 4173(i)") == 0


def test_single_occurrence_node_with_two_identical_patches_keeps_one_edit_and_refuses_the_rest() -> None:
    # The exact §130i mechanism in miniature: a prior op rewrote the node so only ONE
    # occurrence of the dual anchor exists when the identical patches run. Patch 0
    # consumes it; patch 1 (identical) finds the anchor gone in the running node and
    # is refused — NOT a lawvm_wrong residual that would tank the section. The single
    # edit survives and the section can still compose to an agreement downstream.
    doc = parse_usc_title_document(_section79_dual_anchor_htm(), title=10, year="2023")
    section = doc.section_by_number("79")
    assert section is not None
    node_overrides: dict[tuple[tuple[str, str], ...], str] = {}

    # Pre-rewrite the node so only ONE "sections 4173(i)" remains (simulating an
    # earlier sibling patch). We do this by applying a single each-place-style strike
    # of the SECOND occurrence via a direct running-text edit, then run the patches.
    running = section.statutory_text.replace("sections 4173(i)", "section 4173", 1)
    assert running.count("sections 4173(i)") == 1

    # Seed the override to the post-edit node text so the threading sees the live node.
    located = _running_node_text(
        section,
        _dual_anchor_op("seed", 0).target,
        section.statutory_text,
        None,
    )
    assert located is not None
    node_overrides[_DUAL_ANCHOR_SEGMENTS] = located.replace(
        "sections 4173(i)", "section 4173", 1
    )

    op0 = _dual_anchor_op("p0", 1)
    out0 = _materialize_one(op0, running, before_section=section, node_overrides=node_overrides)
    assert not isinstance(out0, USDryRunRefusal)
    running, rule0, _d0 = out0
    assert rule0 == ""
    assert running.count("sections 4173(i)") == 0
    assert running.count("section 4173") == 2

    op1 = _dual_anchor_op("p1", 2)
    out1 = _materialize_one(op1, running, before_section=section, node_overrides=node_overrides)
    # The identical second patch finds no anchor in the running node: refused, not a
    # section-tanking residual, not a collapse onto patch 0's edit.
    assert isinstance(out1, USDryRunRefusal)
    assert out1.rule_id == US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID


def test_basic_composite_two_ops_on_one_node_compose_on_running_node_text() -> None:
    # A plain composite case: two DIFFERENT patches on the same node. The second must
    # act on the text the first produced (running-node threading), not the pristine
    # before node. "15-year" -> "16-year" then "16-year" -> "17-year" must reach
    # "17-year"; without threading the second patch's "16-year" anchor would be absent
    # from the pristine node and the op would wrongly refuse.
    section = _section77_before()
    node_overrides: dict[tuple[tuple[str, str], ...], str] = {}
    target = LegalAddress(
        path=(("title", "11"), ("section", "77"), ("subsection", "b"), ("paragraph", "1"))
    )

    def _patch_op(op_id: str, seq: int, struck: str, inserted: str) -> LegalOperation:
        return LegalOperation(
            op_id=op_id,
            sequence=seq,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text=struck, occurrence=0),
                replacement=inserted,
            ),
        )

    running = section.statutory_text
    out0 = _materialize_one(
        _patch_op("c0", 1, "15-year", "16-year"),
        running,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert not isinstance(out0, USDryRunRefusal)
    running, _r0, _d0 = out0
    out1 = _materialize_one(
        _patch_op("c1", 2, "16-year", "17-year"),
        running,
        before_section=section,
        node_overrides=node_overrides,
    )
    assert not isinstance(out1, USDryRunRefusal), out1
    running, rule1, _d1 = out1
    assert rule1 == ""
    # The second patch composed on the running node: (b)(1) is now "17-year".
    assert "the first paragraph mentions a 17-year window" in running
    # Subsection (a)'s identical "15-year" was never in the (b)(1) node, so untouched.
    assert "first subsection mentions a 15-year" in running


def test_container_level_token_replace_applies_to_descendants_when_anchor_lives_deeper() -> None:
    # When the source amends a container ("in paragraph (1) ...") and the token to
    # replace only appears inside deeper subparagraphs/clauses, the materializer
    # must still find and replace it without mis-applying the patch to a sibling
    # container.  Paragraph (1)'s own node text ends at the colon; ``120`` lives in
    # subparagraphs (A) and (B).  Replacing ``120`` each place under paragraph (1)
    # must hit both occurrences and leave an unrelated ``120`` in paragraph (2)
    # untouched.
    section = synthetic_usc_section(
        title=11,
        section="365",
        text=(
            "(1) The period is the earlier of— "
            "(A) 120 days; or "
            "(B) 120 days after notice. "
            "(2) A separate 120-day period applies for other purposes."
        ),
    )
    nodes, _ = split_statutory_subsections(section)
    node_overrides: dict[tuple[tuple[str, str], ...], str] = {
        _subsection_segments(n.address): n.text for n in nodes
    }
    target = LegalAddress(
        path=(
            ("title", "11"),
            ("section", "365"),
            ("paragraph", "1"),
        )
    )
    op = LegalOperation(
        op_id="strike-120-each-place-in-para-1",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=target,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="120", occurrence=-1),
            replacement="210",
        ),
    )
    outcome = _materialize_one(
        op, section.statutory_text, before_section=section, node_overrides=node_overrides
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, rule, disposition = outcome
    assert rule == ""
    assert disposition == ""
    # Both ``120`` tokens under paragraph (1) became ``210``.
    para1_prefix = "(1) The period is the earlier of—"
    para1_span = materialized[materialized.find(para1_prefix) :]
    para1_part = para1_span[: para1_span.find("(2)")]
    assert para1_part.count("210") == 2
    assert para1_part.count("120") == 0
    # Paragraph (2)'s ``120-day`` token stayed untouched.
    assert "(2) A separate 120-day period applies for other purposes." in materialized
    # The override for the deeper descendants (not just the target paragraph) was
    # updated so later ops see the running state.
    assert any(
        "210" in text
        for path, text in node_overrides.items()
        if ("paragraph", "1") in path
    )


def test_tail_strike_each_place_cuts_at_the_leftmost_anchor_only() -> None:
    """A tail-to-end strike is single-cut: "each place" cannot multiply it.

    "striking 'X' and all that follows and inserting 'Y'" deletes everything from
    the anchor to the end of the node. The leftmost anchor's cut already removes
    every later anchor, so an "each place" tail strike (``count == -1``) is
    identical to a first-occurrence one (``count == 1``): both cut at the leftmost
    anchor and append the replacement exactly once. The replacement must survive
    (the old clobbering loop kept only the leftmost cut but is pinned here so it
    can never silently regress to dropping the inserted text).
    """
    text = "alpha unless X beta unless Y gamma unless Z end"
    each_place = _replace_token_tail_in_text(text, "unless", "; provided.", count=-1)
    first_only = _replace_token_tail_in_text(text, "unless", "; provided.", count=1)
    assert each_place == first_only == "alpha ; provided."
    # The inserted replacement is present exactly once, and the tail is gone.
    assert each_place.count("; provided.") == 1
    assert "beta" not in each_place and "gamma" not in each_place

    # An empty replacement is a pure tail deletion at the leftmost anchor.
    assert _replace_token_tail_in_text(text, "unless", "", count=-1) == "alpha "

    # An anchor absent from the text is a no-op (never an over-broad deletion).
    assert _replace_token_tail_in_text(text, "absent", "Y", count=-1) == text


# A section whose visible markers skip an entire level the amendment names. The
# source tree exposes only subparagraph ``(A)/(B)`` units while the amendment
# targets ``paragraph (1)``: the paragraph level is absent, so the failure is a
# source-footing gap, not a lawvm_wrong lowering bug.
_TARGET_LEVEL_ABSENT_SECTION = synthetic_usc_section(
    title=42,
    section="1395w-demo",
    text="(A) The first visible unit. (B) The second visible unit.",
)


def test_subsection_replace_when_target_level_absent_is_source_footing_gap() -> None:
    op = LegalOperation(
        op_id="replace-para-1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("title", "42"),
                ("section", "1395w-demo"),
                ("paragraph", "1"),
            )
        ),
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            text="(1) Replacement paragraph.",
        ),
    )
    outcome = _materialize_one(
        op,
        _TARGET_LEVEL_ABSENT_SECTION.statutory_text,
        before_section=_TARGET_LEVEL_ABSENT_SECTION,
    )
    assert not isinstance(outcome, USDryRunRefusal)
    _materialized, rule_id, disposition = outcome
    assert rule_id == US_DRY_RUN_RESIDUAL_TARGET_LEVEL_ABSENT_IN_SOURCE_TREE_RULE_ID
    assert disposition == DISPOSITION_MISSING_SOURCE


def test_target_level_absent_not_fired_when_level_is_present_but_label_missing() -> None:
    # Section has paragraph (1) but not paragraph (2). The level exists, so a
    # missing target label stays the generic node-not-located residual.
    section = synthetic_usc_section(
        title=11,
        section="77",
        text="(1) The first paragraph. (2) The second paragraph.",
    )
    op = LegalOperation(
        op_id="replace-para-99",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("title", "11"), ("section", "77"), ("paragraph", "99"))
        ),
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="99",
            text="(99) Replacement paragraph.",
        ),
    )
    outcome = _materialize_one(
        op, section.statutory_text, before_section=section
    )
    assert not isinstance(outcome, USDryRunRefusal)
    _materialized, rule_id, disposition = outcome
    assert rule_id == US_DRY_RUN_RESIDUAL_SUBSECTION_NODE_NOT_LOCATED_RULE_ID
    assert disposition == DISPOSITION_LAWVM_WRONG


def test_target_ancestor_absent_when_deeper_level_exists_but_parent_missing() -> None:
    """A section may expose clause-level markers but not the subsection/paragraph
    ancestors that own them. The target level (clause) exists, so the old
    `target_level_absent` rule does not fit; the new `target_ancestor_absent` rule
    owns the gap.
    """
    section = synthetic_usc_section(
        title=47,
        section="227",
        text="(A) The term. (i) first clause. (ii) second clause.",
    )
    op = LegalOperation(
        op_id="replace-clause-b-1-A-iii",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("title", "47"),
                ("section", "227"),
                ("subsection", "b"),
                ("paragraph", "1"),
                ("subparagraph", "A"),
                ("clause", "iii"),
            )
        ),
        payload=IRNode(
            kind=IRNodeKind.SUBPARAGRAPH,
            label="iii",
            text="(iii) Replacement clause.",
        ),
    )
    outcome = _materialize_one(
        op, section.statutory_text, before_section=section
    )
    assert not isinstance(outcome, USDryRunRefusal)
    _materialized, rule_id, disposition = outcome
    assert rule_id == US_DRY_RUN_RESIDUAL_TARGET_ANCESTOR_ABSENT_IN_SOURCE_TREE_RULE_ID
    assert disposition == DISPOSITION_MISSING_SOURCE


def test_source_parent_evidence_does_not_promote_markerless_ancestor_to_rendered_node() -> None:
    """A typed publisher path is evidence of an omitted parent, not that parent."""
    section = UscSection(
        title=7,
        section="3222a-demo",
        heading="",
        address=LegalAddress(
            path=(("title", "7"), ("section", "3222a-demo"))
        ),
        statutory_text="(A) First. (B) Second. (1) Other paragraph.",
        source_credit_raw="",
        repealed=False,
        paragraphs=(
            UscStatutoryParagraph(
                indent_depth=2,
                css_class="statutory-body-2em",
                text="(A) First.",
                source_parent_path=(("subsection", "a"),),
            ),
            UscStatutoryParagraph(
                indent_depth=2,
                css_class="statutory-body-2em",
                text="(B) Second.",
                source_parent_path=(("subsection", "a"),),
            ),
            UscStatutoryParagraph(
                indent_depth=1,
                css_class="statutory-body-1em",
                text="(1) Other paragraph.",
                source_parent_path=(("subsection", "c"),),
            ),
        ),
    )
    operation = LegalOperation(
        op_id="markerless-parent-paragraph-3",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("title", "7"),
                ("section", "3222a-demo"),
                ("subsection", "a"),
                ("paragraph", "3"),
            )
        ),
        payload=IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="3",
            text="(3) Replacement.",
        ),
    )
    outcome = _materialize_one(
        operation,
        section.statutory_text,
        before_section=section,
    )
    assert not isinstance(outcome, USDryRunRefusal)
    _materialized, rule_id, disposition = outcome
    assert rule_id == US_DRY_RUN_RESIDUAL_TARGET_ANCESTOR_ABSENT_IN_SOURCE_TREE_RULE_ID
    assert disposition == DISPOSITION_MISSING_SOURCE


def test_target_ancestor_absent_does_not_hide_parse_ambiguity_on_clean_tree() -> None:
    """When the ancestor exists and only the target label is missing, the section
    tree is clean and we stay with the generic node-not-located residual.
    """
    section = synthetic_usc_section(
        title=11,
        section="77",
        text="(a) First subsection. (b) Second subsection. (1) First paragraph.",
    )
    op = LegalOperation(
        op_id="replace-para-b-99",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("title", "11"),
                ("section", "77"),
                ("subsection", "b"),
                ("paragraph", "99"),
            )
        ),
        payload=IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="99",
            text="(99) Replacement paragraph.",
        ),
    )
    outcome = _materialize_one(
        op, section.statutory_text, before_section=section
    )
    assert not isinstance(outcome, USDryRunRefusal)
    _materialized, rule_id, disposition = outcome
    assert rule_id == US_DRY_RUN_RESIDUAL_SUBSECTION_NODE_NOT_LOCATED_RULE_ID
    assert disposition == DISPOSITION_LAWVM_WRONG
