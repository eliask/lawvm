"""U.S. federal section-level dry-run kernel: the P7.5 gate before any replay.

This surface proves candidate amendatory operations against the USC annual-edition
oracle BEFORE any replay claim. It is the end-to-end Title 11 proof:

    before-edition (USC year Y) -> lower the window's Public Law(s) -> materialize
    candidate AFTER section text -> compare to the after-edition oracle (USC year
    Y+1).

It is deliberately narrow and honest:

- Granularity is SECTION-LEVEL. The comparison surface is one normalized
  statutory-text string per section address (``title``->``section``), exactly the
  oracle surface :func:`lawvm.us_federal.source_tree.iter_section_oracle_rows`
  yields. Sub-section structural redesignations that the section surface cannot
  faithfully represent are emitted as typed refusals, while explicitly anchored
  sibling inserts are materialized without widening past their anchor.
- The oracle is a WITNESS, not ground truth (AGENTS.md §0/§9). When our
  materialized text disagrees with the oracle we NEVER silently repair our text to
  match it. The disagreement is carried as a typed residual with a disposition:
  ``lawvm_wrong`` (our op is wrong), ``oracle_suspect`` (the edition looks off), or
  ``missing_source`` (we failed to find/lower an amendment the oracle reflects).
- ``effect_execution_authorization`` is ``False`` always. This is the dry-run gate; replay stays
  blocked here.

Two honest proofs are produced and projected onto the shared core objects:

1. **Mutation-boundary proof** (:mod:`lawvm.core.mutation_boundary_proof`): the
   oracle's actual changed-section set vs the section set our ops claim to touch.
   Each section is one mutation-boundary tree path ``(("title","11"),
   ("section","507"))``. Oracle-changed-but-not-claimed sections are the honest
   ``missing_source`` gap (we did not lower the amendment). Claimed-but-oracle-
   unchanged sections are ``lawvm_wrong``/``oracle_suspect``.
2. **Agreement residual surface** (:mod:`lawvm.core.agreement_residual`): for each
   claimed section, our materialized text vs the oracle after text (normalized).
   Agreement -> covered; disagreement -> typed residual with disposition.

3. **Witness-anchored north-star** (mirrors NZ ``dry_run_north_star``): the
   denominator is the oracle's changed-section count for the window — a fact of the
   source that does not move as lowering improves; the numerator is the sections we
   materialized in agreement. Monotone coverage.
"""

import hashlib
import re
from collections.abc import Mapping as MappingABC
from dataclasses import dataclass, field
from dataclasses import replace as _dc_replace
from datetime import date
from functools import lru_cache
from enum import StrEnum
from typing import Any, assert_never
from collections.abc import Iterable, Mapping, Sequence

from lawvm.core.agreement_residual import (
    AgreementResidual,
    AgreementResidualFamily,
    agreement_surface_from_residuals,
)
from lawvm.core.comparison_normalization import (
    EDITORIAL_HYPHEN_WRAP_SPACE_RULE,
    normalize_comparison_text,
    normalize_inline_comparison_text,
)
from lawvm.core.branch_authority import PENDING_CONDITION_STATUS
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, TextOccurrenceSelection, TextSelector
from lawvm.core.mutation_boundary import TreePath, tree_path_from_legal_address
from lawvm.core.mutation_boundary_proof import MutationBoundaryProof
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.tree_ops import normalized_label_key as _normalized_label_key
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.us_federal.structured_state import us_occurrence_selection
from lawvm.us_federal.amendatory import (
    DEFERRED_AMEND_TO_READ_FINDING_RULE_ID,
    DEFINITION_BODY_ANCHOR_OCCURRENCE_PROVENANCE,
    EXPLICIT_TEXT_OCCURRENCE_PROVENANCE,
    HEADING_BODY_DUPLICATE_ANCHOR_OCCURRENCE_PROVENANCE,
    RULE_PARAGRAPH_BODY_ANCHOR_OCCURRENCE,
    HEADING_REPLACE_FINDING_RULE_ID,
    HEADING_STRIKE_FINDING_RULE_ID,
    RULE_INSERT_AFTER,
    RULE_INSERT_AFTER_QUOTED_CONTENT,
    RULE_INSERT_AFTER_UNQUOTED_ANCHOR,
    RULE_INSERT_BEFORE,
    RULE_INSERT_BEFORE_QUOTED_CONTENT,
    RULE_INSERT_AFTER_SECTION_HEADING,
    RULE_INSERT_NODE_BEFORE,
    RULE_INSERT_NODE_BEFORE_PREFIX,
    RULE_INSERT_NODE_AFTER,
    USCodificationBodyPayload,
    RULE_AMEND_TO_READ_TYPED_CHILD_SCOPE,
    RULE_SENTENCE_PARENT_SCOPE,
    RULE_INSERT_PUNCT_WORD_ANCHOR,
    RULE_STRIKE_INSERT_TAIL,
    RULE_STRIKE_INSERT_TAIL_PUNCT_WORD,
    RULE_STRIKE_INSERT_THROUGH_TAIL,
    RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT,
    RULE_STRIKE_INSERT_THROUGH_TAIL_PAYLOAD,
    RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END,
    RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END_MULTI_CHILD,
    SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID,
    SENTENCE_STRIKE_FINDING_RULE_ID,
    UNDESIGNATED_PARAGRAPH_OCCURRENCE_PROVENANCE,
    US_EACH_PLACE_STRIKE_EXCEPTION_DIMENSION,
    USActSectionReferenceMapping,
    USAmendatoryFinding,
    USAmendatoryReport,
    USAmendatoryTechnicalOverride,
    extract_cross_act_effective_date_references,
    extract_codification_text_references,
    build_codification_body_payload,
    extract_public_law_title_effective_date,
    lower_plaw_amendatory,
)
from lawvm.us_federal.label_algebra import US_LABEL_ALGEBRA
from lawvm.us_federal.clause_ast import (
    ClauseASTShadowCensus,
    ClauseASTShadowGate,
    ClauseASTShadowResult,
    build_clause_ast_shadow_from_report,
    evaluate_clause_ast_shadow_gate,
)
from lawvm.us_federal.us_ordering import (
    US_SAME_MOMENT_CONFLICT_KIND,
    US_SAME_MOMENT_WITHHELD_RULE_ID,
    order_us_ops,
)
from lawvm.us_federal.sources import (
    UsArchiveReader,
    extract_usc_edition_currency,
    plaw_locator,
    read_plaw_locator,
    read_usc_annual,
)
from lawvm.us_federal.source_tree import (
    UscSection,
    UscSourceDocument,
    _SUBSECTION_PARSE_AMBIGUOUS,
    _USC_LADDER,
    _marker_interpretations,
    _normalize_text,
    _resolve_marker_level,
    parse_usc_title_document,
    split_statutory_subsections,
    strip_replacement_section_catchline,
    synthetic_usc_section,
)
from lawvm.us_federal.source_account import (
    USOfficialManifestationLadder,
    USSourceAccount,
    USSourceRequest,
    USSourceRole,
    USSourceWindowStatus,
    build_source_account,
)
from lawvm.us_federal.sunset import (
    DISPOSITION_SUNSET_REVERSION,
    US_SUNSET_REVERSION_RULE_ID,
    SunsetClassification,
    SunsetFinding,
    classify_sunset_reversion,
)
from lawvm.us_federal.temporal_overlays import (
    US_TEMPORAL_OVERLAY_UNRESOLVED_RULE_ID,
    USTemporalAccount,
    USOverlayMaterialization,
    USOverlaySelection,
    build_us_sunset_overlay,
    build_us_sunset_overlay_contents,
    build_us_temporal_account,
    materialize_us_temporary_overlay,
)
from lawvm.us_federal.codification_ledger import (
    USCodificationRelation,
    USCodificationRelationLedger,
    USCodificationSourceJoin,
    USOriginatingWorkId,
    USUnderlyingActCoordinate,
    USCodificationWitnessClaim,
    build_us_codification_relation_ledger,
    build_us_underlying_act_replay,
    relation_from_nonpositive_witness,
)
from lawvm.us_federal.nonpositive import (
    NonPositiveResolveStatus,
    NonPositiveTargetWitness,
)
from lawvm.core.write_receipt import WriteReceipt
from lawvm.us_federal.us_write_receipts import emit_us_op_receipt

# Structural-marker scanner used when indexing a synthetic node payload: it finds
# markers anywhere in the text, unlike source_tree._MARKER_RE which is anchored to
# the start of a statutory paragraph.  Markers not preceded by non-whitespace are
# still boundary-safe; cross-references are filtered by level-aware parsing.
# A run-in head like ``(B)(i)`` or ``(ii)(I)`` has the child marker immediately
# follow a closing parenthesis; that parenthesis is also a valid marker boundary,
# so the scanner recognizes the nested marker without treating cross-references
# such as ``section 761(a)`` as structural children.
_BOUNDARY_MARKER_RE = compile_classifier_regex(r"(?<![^\s)])\((?P<token>[0-9A-Za-z]+)\)", classifier_id="us_federal.dry_run.module.200", enable_prefilter=True)
_HEADING_QUOTED_OPERAND_RE = compile_classifier_regex(
    r"[\"\u201c](?P<text>[^\"\u201c\u201d]{1,400})[\"\u201d]",
    classifier_id="us_federal.dry_run.module.201",
    enable_prefilter=True,
)
# OLRC codification notes sometimes state that an unqualified substitution was
# executed in multiple structural locations "to reflect the probable intent of
# Congress."  This is an oracle/editorial witness, not replay authority: the
# source operation remains source-faithful and the comparison row is classified
# on the oracle side.  The bounded window keeps the classifier hot-path safe.
_ORACLE_PROBABLE_INTENT_SUBSTITUTION_RE = compile_classifier_regex(
    r"\bwas\s+executed\s+by\s+making\s+the\s+substitution\b"
    r".{0,360}?\bto\s+reflect\s+the\s+probable\s+intent\s+of\s+Congress\b",
    flags=re.IGNORECASE,
    classifier_id="us_dry_run_oracle_probable_intent_substitution",
)
# Bounded oracle-only repealed-subunit note matcher.  The label is compared
# against the already typed REPEAL target in the helper below; the note itself
# never becomes replay authority.
_ORACLE_REPEALED_SUBUNIT_NOTE_RE = compile_classifier_regex(
    r"\[\s*\((?P<label>[A-Za-z0-9]+)\)\s+Repealed\.[^\]]{1,400}\]",
    flags=re.IGNORECASE,
    classifier_id="us_dry_run_oracle_repealed_subunit_note",
)

# --- Stable rule-id vocabulary (agreement / residual / refusal). --------------

US_DRY_RUN_NOT_EFFECT_EXECUTION_AUTHORIZATION_RULE_ID = "us_dry_run_surface_not_effect_execution_authorization"

# A requested window source (before/after edition or a PL blob) was absent from
# the archive: the window cannot be assembled, refused loudly (never partial).
US_DRY_RUN_WINDOW_SOURCE_MISSING_RULE_ID = "us_dry_run_window_source_not_in_archive"

# Section materialized-vs-oracle outcomes.
US_DRY_RUN_SECTION_AGREES_RULE_ID = "us_dry_run_section_materialized_text_matches_oracle"
# Our materialized text disagrees with the oracle after-text. Disposition decides
# whether it is our bug, an oracle pathology, or a missing lowering.
US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID = "us_dry_run_residual_materialized_text_mismatch_with_oracle"
# The annual-edition source tree may carry two distinct nodes under one section
# label (for example, Title 10 §4094 in the 2022 edition).  A plain
# ``{section: text}`` projection silently selected one by iteration order.  When
# the source-faithful materialization matches one of the explicitly retained
# candidates, preserve the ambiguity as an oracle-side residual instead of
# billing the materialization as a replay bug.
US_DRY_RUN_RESIDUAL_ORACLE_DUPLICATE_SECTION_LABEL_RULE_ID = (
    "us_dry_run_residual_oracle_duplicate_section_label"
)
# A claimed section that the oracle did not change at all (we touched a section the
# source did not). Never an agreement.
US_DRY_RUN_RESIDUAL_CLAIMED_BUT_ORACLE_UNCHANGED_RULE_ID = (
    "us_dry_run_residual_claimed_section_unchanged_in_oracle"
)
# A claimed section the oracle did NOT change, whose materialized text is grossly
# longer than the (unchanged) oracle body — the op appended a full section block
# the oracle never recorded, the signature of a MIS-ROUTE by the classification
# table (the op landed on a section the PL did not actually amend). This is a
# LawVM-side over-materialization, NOT an oracle pathology: typing it
# ``oracle_suspect`` would launder a real replay defect into a benign,
# non-billable family. It carries its own billable rule id + disposition so the
# length-ratio anomaly is surfaced and CHARGED (a ``replay_bug`` gate family),
# not absorbed. Never repaired to the oracle (§0 over-retention is the safe wrong).
US_DRY_RUN_RESIDUAL_OVER_MATERIALIZED_MIS_ROUTE_RULE_ID = (
    "us_dry_run_residual_claimed_section_over_materialized_vs_unchanged_oracle_mis_route"
)
# The oracle changed a section we never claimed: the honest lowering gap.
US_DRY_RUN_RESIDUAL_ORACLE_CHANGED_NOT_CLAIMED_RULE_ID = (
    "us_dry_run_residual_oracle_changed_section_not_claimed"
)
# The op's match_text was not found in the before section text. We refuse rather
# than fuzzy-match into a guess.
US_DRY_RUN_RESIDUAL_MATCH_TEXT_NOT_FOUND_RULE_ID = "us_dry_run_residual_match_text_not_found_in_before_section"
# A sub-section-scoped op named a node (paragraph/clause/...) the before-section
# split does not expose, or whose text is no longer locatable in the running
# composition (an earlier op mutated it). We surface this as a typed residual
# rather than fall back to an unscoped whole-section string replace.
US_DRY_RUN_RESIDUAL_SUBSECTION_NODE_NOT_LOCATED_RULE_ID = (
    "us_dry_run_residual_subsection_target_node_not_located_in_before_section"
)
# A typed heading-only source finding explains the remaining difference, but the
# section-text waist cannot safely mutate a heading without a heading-owned
# operation carrier. Preserve the body and classify the exact heading projection
# as a capability/source gap rather than billing the landed body edits as wrong.
US_DRY_RUN_RESIDUAL_HEADING_NOT_SECTION_REPRESENTABLE_RULE_ID = (
    "us_dry_run_residual_heading_not_section_representable"
)
# A compound amendment chain (insert+replace+renumber+repeal, source order) carried
# ONE mid-chain op whose sub-section target could not be located against the running
# composition — typically because an earlier RENUMBER/strike that would have
# created/relabelled that node was itself refused as absent from this window's before
# edition (an un-lowered foundation op). Historically the empty ("") return from that
# one op set ``residual_signal`` and BROKE the per-section loop, DISCARDING every
# correctly-composed sibling op and tanking the whole section to an empty materialized
# text billed ``lawvm_wrong``. The shared mid-chain resolver instead SKIPS the single
# unresolvable op (recording this partial-composition gap) and CONTINUES composing the
# remaining ops on the running text. When the surviving composition does not fully
# agree, the section is a CAPABILITY GAP (our resolver cannot place a mid-chain node
# after its foundation op was refused) — ``missing_source`` (cnf_unsupported), never a
# ``lawvm_wrong`` empty. We never repair to the oracle and never discard composed text.
US_DRY_RUN_RESIDUAL_PARTIAL_COMPOSITION_MID_CHAIN_GAP_RULE_ID = (
    "us_dry_run_residual_partial_composition_mid_chain_target_unresolved"
)
# A text-patch anchor was refused because the source names text absent from the
# before edition, while another operation still composed a changed section.  The
# refusal is already preserved as a typed receipt; when the surviving composition
# disagrees with the changed oracle, the section is a source-footing capability gap,
# not evidence that the landed sibling replay is wrong.  Keep this residual distinct
# from the per-op refusal and from the generic mid-chain gap so the comparison ledger
# can explain why the section is non-billable.  A refusal caused by an earlier sibling
# consuming an anchor that *was* present in the before edition is deliberately not in
# this family: that remains a replay/order residual.
US_DRY_RUN_RESIDUAL_TEXT_TARGET_NODE_ABSENT_RULE_ID = (
    "us_dry_run_residual_text_target_node_absent_in_before_edition"
)
# A structural-redesignation payload introduced a clause whose body is a bare
# prefix in the source XML (e.g., USLM quotedContent ended after "(i) any member"),
# while the oracle shows the full clause body.  The materialization is source-faithful;
# the gap is on the source/oracle side, so the residual is classified as oracle_suspect
# rather than lawvm_wrong.
US_DRY_RUN_RESIDUAL_SOURCE_TRUNCATED_PAYLOAD_RULE_ID = (
    "us_dry_run_residual_source_truncated_payload"
)
# The enacted source can delete an intervening clause and leave a grammatically
# stale verb in the retained before-text; OLRC may silently correct that grammar in
# the consolidated Code. Example: AIA §20(j) deletes "and such error arose..."
# from 35 U.S.C. §256, leaving source-faithful "may ... issued a certificate";
# OLRC renders "may ... issue a certificate". This is oracle editorial cleanup,
# not replay authority to mutate the retained verb.
US_DRY_RUN_RESIDUAL_OLRC_GRAMMAR_CLEANUP_RULE_ID = (
    "us_dry_run_residual_olrc_grammar_cleanup"
)
# A same-window inserted section may contain "of this title" in its enacted text,
# then a later title-wide each-place strike removes that phrase. When the official
# Code retains the phrase, LawVM's materialization is source-faithful to the applied
# operation and the residual is oracle-suspect, not a replay bug. Guarded by the
# fanned title-scope op id for this exact section.
US_DRY_RUN_RESIDUAL_ORACLE_RETAINED_TITLE_SCOPE_STRIKE_RULE_ID = (
    "us_dry_run_residual_oracle_retained_title_scope_strike"
)
# A source-owned conforming amendment explicitly rekeys a USC section reference
# (for example ``section 2432`` -> ``section 4351``).  When the same active window
# leaves that old reference in a source-faithful section while the OLRC after-edition
# carries the rekeyed reference, classify the comparison gap as an oracle editorial
# cross-reference projection.  The projection is comparison-only: it never rewrites
# materialized text or grants replay authority.
US_DRY_RUN_RESIDUAL_ORACLE_CROSS_REFERENCE_REKEY_RULE_ID = (
    "us_dry_run_residual_oracle_cross_reference_rekey"
)
# A typed amendatory chapeau may map an Act-relative reference such as
# ``section 6(a)(5)`` to a codified section such as ``section 98e(a)(5) of this
# title``.  The mapping is source evidence carried by ``USAmendatoryReport``;
# this rule classifies only a complete OLRC comparison projection.
US_DRY_RUN_RESIDUAL_ORACLE_ACT_SECTION_REFERENCE_REKEY_RULE_ID = (
    "us_dry_run_residual_oracle_act_section_reference_rekey"
)
# A typed Act-relative reference can be projected to the mapped USC section while
# the after-edition carries a one-character label defect.  This is narrower than
# the ordinary Act-reference rekey: the source mapping must prove the expected
# label, the oracle candidate must differ by exactly one normalized label
# character, and the complete comparison must close after replacing the full
# source citation (including ``of this Act``).  The projection remains
# comparison-only; replay keeps the enacted text.
US_DRY_RUN_RESIDUAL_ORACLE_ACT_SECTION_REFERENCE_TYPO_RULE_ID = (
    "us_dry_run_residual_oracle_act_section_reference_typo"
)
# An inserted typed subsection can carry both an Act-relative reference and its
# enacted catchline, while the OLRC body surface drops the catchline and rekeys
# the reference.  This rule admits only that composed comparison projection;
# replay keeps both source-faithful pieces intact.
US_DRY_RUN_RESIDUAL_ORACLE_ACT_SECTION_INSERT_CATCHLINE_REKEY_RULE_ID = (
    "us_dry_run_residual_oracle_act_section_insert_catchline_rekey"
)
# A typed paragraph replacement may carry Act-relative section references that
# the annual-edition oracle projects to their codified USC labels (and omits the
# paragraph's source catchline).  Keep the enacted payload; classify only the
# exact, source-witnessed comparison projection.
US_DRY_RUN_RESIDUAL_ORACLE_TYPED_CHILD_CODIFIED_REFERENCE_PROJECTION_RULE_ID = (
    "us_dry_run_residual_oracle_typed_child_codified_reference_projection"
)
# A typed inserted paragraph can carry a named-Act section plus its explicit
# USC citation.  The annual-edition body may project that complete citation to
# the codified ``section N of title T`` surface.  This comparison-only rule is
# separate from the amend-to-read child family because insertion ownership and
# source payload shape are different; replay retains the enacted citation.
US_DRY_RUN_RESIDUAL_ORACLE_TYPED_INSERT_USC_REFERENCE_PROJECTION_RULE_ID = (
    "us_dry_run_residual_oracle_typed_insert_usc_reference_projection"
)
# A typed inserted/replacement payload may carry the full prose citation
# ``section N of title T, United States Code`` while the OLRC surface drops the
# courtesy ``United States Code`` suffix.  This is a comparison-only projection:
# the enacted payload remains the legal-state text, and the suffix is admitted
# only when a unique source payload citation plus the complete after-edition
# comparison prove that it is the sole difference.
US_DRY_RUN_RESIDUAL_ORACLE_CITATION_SUFFIX_RULE_ID = (
    "us_dry_run_residual_oracle_citation_suffix_cleanup"
)
# A whole-subsection payload can carry its enacted ``(a) Heading.—`` catchline,
# while the section-text oracle starts at the first typed paragraph body.  This
# projection is admitted only from a typed subsection child + paragraph boundary
# and a complete comparison proof; the heading remains in source-faithful
# materialization.
US_DRY_RUN_RESIDUAL_ORACLE_SUBSECTION_HEADING_RULE_ID = (
    "us_dry_run_residual_oracle_subsection_heading_projection"
)
# A source-owned subsection RENUMBER can expose an oracle-only catchline
# expansion on the renamed node.  The annual edition may copy a phrase from the
# updated section catchline into the surviving subsection heading even though no
# amendatory operation owns that body-text insertion.  Keep the source-faithful
# renamed node and classify only the exact typed comparison projection.
US_DRY_RUN_RESIDUAL_ORACLE_REDESIGNATED_SUBSECTION_CATCHLINE_RULE_ID = (
    "us_dry_run_residual_oracle_redesignated_subsection_catchline_projection"
)
# A compound typed subsection replacement can carry a subsection catchline and
# paragraph catchlines that the section-body oracle omits.  Admit only the
# exact typed heading spans whose removal closes the complete comparison; the
# source-faithful catchlines remain in replay.
US_DRY_RUN_RESIDUAL_ORACLE_TYPED_SUBSECTION_CATCHLINE_RULE_ID = (
    "us_dry_run_residual_oracle_typed_subsection_catchline_projection"
)
# A fresh typed whole-section INSERT may carry USLM wrapper quotes and enacted
# curly apostrophes that the annual-edition surface drops or re-renders.  This
# classifier is narrower than the generic editorial normalizer: it requires one
# typed section child, an empty before edition, and exact equality after deleting
# only the witnessed quote characters.  Replay keeps the source-faithful payload.
US_DRY_RUN_RESIDUAL_ORACLE_TYPED_INSERT_QUOTE_WRAPPER_RULE_ID = (
    "us_dry_run_residual_oracle_typed_insert_quote_wrapper_projection"
)
# Explicit source text patches can change unique phrases while the after-edition
# retains the exact before text (for example, 10 U.S.C. §1410's ``paragraph
# (3)`` -> ``paragraph (3) or (4)`` correction).  This comparison projection is
# admitted only when the typed patches uniquely reproduce the materialized text;
# ambiguous/mis-routed patches remain lawvm_wrong.
US_DRY_RUN_RESIDUAL_ORACLE_RETAINED_SOURCE_TEXT_PATCH_RULE_ID = (
    "us_dry_run_residual_oracle_retained_source_text_patch"
)
# The OLRC after-edition may remove one comma immediately following a
# source-backed replacement boundary (for example, §429's ``(50 U.S.C. 3024),``
# rendered as ``(50 U.S.C. 3024)``).  The projection is admitted only when that
# exact one-comma deletion closes the full comparison gap.
US_DRY_RUN_RESIDUAL_ORACLE_PUNCTUATION_AFTER_SOURCE_PATCH_RULE_ID = (
    "us_dry_run_residual_oracle_punctuation_after_source_patch"
)
# The OLRC may restore one missing word-boundary space at a source replacement
# boundary (for example, striking ``, as a participant`` and inserting ``as a
# participant`` mechanically leaves ``titleas``).  The projection is admitted
# only when the exact source-backed patch is unique and adding that one space
# closes the complete comparison gap; it never edits the materialized text.
US_DRY_RUN_RESIDUAL_ORACLE_BOUNDARY_SPACE_AFTER_SOURCE_PATCH_RULE_ID = (
    "us_dry_run_residual_oracle_boundary_space_after_source_patch"
)
# The OLRC may resolve a source phrase such as ``the date of the enactment of the
# Intelligence Authorization Act for Fiscal Year 2024`` to the enacted calendar
# date in the after-edition.  The typed source date is the witness; this rule only
# explains that exact oracle projection and never rewrites the materialization.
US_DRY_RUN_RESIDUAL_ORACLE_ENACTED_DATE_EXPANSION_AFTER_SOURCE_PATCH_RULE_ID = (
    "us_dry_run_residual_oracle_enacted_date_expansion_after_source_patch"
)
# The OLRC notes can explicitly record that a source substitution was applied in
# multiple locations to reflect Congress's probable intent.  The enacted source
# operation remains the legal-state witness; this rule classifies the comparison
# gap as oracle editorial projection and never broadens the source operation.
US_DRY_RUN_RESIDUAL_ORACLE_PROBABLE_INTENT_SUBSTITUTION_RULE_ID = (
    "us_dry_run_residual_oracle_probable_intent_substitution"
)
# A subsection-level repeal is source-faithfully materialized by removing the
# live body.  The annual Code may retain an editorial ``[(d) Repealed. ...]``
# stub instead.  This comparison-only rule admits that exact typed repeal-note
# projection; it never keeps the stub in legal-state text or uses the note to
# authorize a repeal.
US_DRY_RUN_RESIDUAL_ORACLE_REPEALED_SUBUNIT_NOTE_RULE_ID = (
    "us_dry_run_residual_oracle_repealed_subunit_note"
)
# A same-wave RENUMBER may temporarily relabel a node into an occupied address
# (for example ``(a)->(b)`` while the original ``(b)`` is about to move to
# ``(c)``).  The section-text index cannot hold two nodes under one address, so
# the displaced identity is carried in a typed pending crosswalk until the
# incumbent destination is moved.  These are evidence rules, never a fallback
# that grants replay authority.
US_DRY_RUN_RENUMBER_PENDING_DESTINATION_RULE_ID = (
    "us_dry_run_renumber_occupied_destination_pending_crosswalk"
)
US_DRY_RUN_RENUMBER_PENDING_DESTINATION_ACTIVATED_RULE_ID = (
    "us_dry_run_renumber_pending_destination_crosswalk_activated"
)
# A section-level redesignation may vacate its native label before the same
# amendatory wave inserts a new section under that label (for example,
# ``section 2419 as section 2420`` followed by a new ``section 2419``).  The
# section-text surface cannot represent the move as an in-place string edit, so
# this source-witnessed projection carries the old body to the vacant
# destination and starts the reinserted source label from an empty base.  It is
# evidence only; replay remains behind the dry-run authorization boundary.
US_DRY_RUN_SECTION_RENUMBER_VACATED_DESTINATION_RULE_ID = (
    "us_dry_run_section_renumber_vacated_destination"
)
# A same-window section INSERT can create a section under a temporary label
# before a later Public Law explicitly renumbers that newly-created section. The
# source-level RENUMBER is structural, but the section-text comparison surface
# can carry the typed inserted body to the proven destination when the exact
# INSERT→RENUMBER pair is unambiguous. This is evidence only; replay authority
# remains with the typed operations and core migration semantics.
US_DRY_RUN_SECTION_RENUMBER_CREATED_DESTINATION_RULE_ID = (
    "us_dry_run_section_renumber_same_wave_inserted_section"
)
# The USC annual edition's source tree does not expose the structural level the
# amendment names: the target level is absent from the parsed section (e.g. a
# non-positive-law title that omits subsection/paragraph markers but renders
# deeper subparagraph/clause markers). The materialization cannot safely locate
# the node, and the gap is in the source comparison surface, so the residual is
# classified as a source-footing gap rather than a lawvm_wrong lowering bug.
US_DRY_RUN_RESIDUAL_TARGET_LEVEL_ABSENT_IN_SOURCE_TREE_RULE_ID = (
    "us_dry_run_residual_target_level_absent_in_source_tree"
)
# The USC annual edition's source tree exposes the structural level the
# amendment names, but the parsing of that section's markers is ambiguous
# (e.g. a section whose text precedes the first enumerated marker, or a marker
# that is genuinely ambiguous between levels). The materialization cannot safely
# locate a specific node without fabricating structure, so the residual is
# classified as a source-footing gap rather than a lawvm_wrong lowering bug.
US_DRY_RUN_RESIDUAL_SOURCE_TREE_PARSE_AMBIGUOUS_RULE_ID = (
    "us_dry_run_residual_source_tree_parse_ambiguous"
)
# The USC annual edition's source tree exposes the target's structural level
# deeper in the section, but an ancestor level named in the address is missing.
# An amendment targeting subsection (b)/paragraph (1) cannot be located when
# subsection (b) itself is not rendered in the source edition.  Like
# target_level_absent, this is a source-footing gap, not a lawvm_wrong bug.
US_DRY_RUN_RESIDUAL_TARGET_ANCESTOR_ABSENT_IN_SOURCE_TREE_RULE_ID = (
    "us_dry_run_residual_target_ancestor_absent_in_source_tree"
)

# Typed refusals (no materialization attempted / not representable at section level).
US_DRY_RUN_REFUSED_TARGET_NOT_TITLE_RULE_ID = "us_dry_run_refused_target_outside_proof_title"
US_DRY_RUN_REFUSED_SECTION_NOT_IN_BEFORE_RULE_ID = "us_dry_run_refused_target_section_not_present_in_before_edition"
US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID = (
    "us_dry_run_refused_structural_op_not_representable_at_section_granularity"
)
US_DRY_RUN_REFUSED_INSERT_DESTINATION_OCCUPIED_RULE_ID = (
    "us_dry_run_refused_insert_destination_occupied"
)
US_DRY_RUN_REFUSED_NO_TEXT_PATCH_RULE_ID = "us_dry_run_refused_text_op_missing_text_patch"
# APPEND is a typed text-patch kind, but the US materializer only admits its
# explicit ``TEXT_END`` selector.  Any other selector shape is refused rather
# than silently treating APPEND as an empty replacement.
US_DRY_RUN_REFUSED_APPEND_SELECTOR_RULE_ID = (
    "us_dry_run_refused_append_selector_shape"
)
# A text-patch (TEXT_REPLACE / TEXT_REPEAL) or RENUMBER op whose target node — or,
# for a whole-section text strike, whose match anchor — is not present in the
# before/running edition of this window. The node was introduced by an un-lowered
# sibling op, removed/renamed by an earlier op, or is simply absent from this
# window's before-edition. Striking/relabelling a node that is not there is a NO-OP
# against the before text, not a wrong materialization: it is refused (the honest
# absent-target gap stays a visible typed refusal) rather than composed as a
# section-tanking divergence that would CORRUPT a sibling op's correct
# materialization of the same section. Mirrors the REPEAL absent-node refusal.
US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID = (
    "us_dry_run_refused_text_or_renumber_target_node_absent_in_before_edition"
)
# A sentence-parent-scoped patch saw more than one live occurrence after an
# earlier typed sibling edit, but the original before-edition occurrence could
# not be mapped uniquely onto the running node.  Refuse rather than let ordinary
# first-occurrence semantics silently strike the sibling's newly inserted text.
US_DRY_RUN_REFUSED_SENTENCE_PARENT_ANCHOR_AMBIGUOUS_RULE_ID = (
    "us_dry_run_refused_sentence_parent_anchor_ambiguous_after_prior_patch"
)
# The instruction carries an effective date after the after-edition snapshot, so
# it is not yet in force for the dry-run window. It is skipped rather than applied
# as an immediate amendment, and surfaced as a visible typed refusal.
US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID = (
    "us_dry_run_deferred_op_not_yet_effective"
)
# A whole-section INSERT op whose payload opens with a section-level catchline
# (USLM positive-law form ``§ <num>. <heading>`` OR Statutes-at-Large form
# ``SEC. <num>. <heading>``, possibly behind a leading USLM wrapper quote) whose
# section number DIFFERS from the op's target section. The amendatory lowerer
# mis-routed the op — most often a Public Law section that creates an entirely
# separate USC section (e.g. PL 110-246 SEC. 416 creating USC 7:228d, routed to
# the existing 7:228d target; the payload literally opens with ``SEC. 416.``).
# Appending the body to the named target would silently materialize another
# section's text under the wrong address (AGENTS.md §1.1: no silent target
# hijacking; §0: declared-mutation boundary). Refused so the section's other ops
# keep composing on the unchanged before text (the safe wrong, over-retention).
# Source witness: the payload's leading catchline number versus the target's
# section number; both travel on the typed refusal so a reviewer can audit.
US_DRY_RUN_REFUSED_INSERT_CATCHLINE_MISMATCH_RULE_ID = (
    "us_dry_run_refused_insert_payload_catchline_section_mismatch"
)
# A whole-section amendment payload may carry its own enacted section catchline
# while the annual-edition comparison surface exposes only statutory body text.
# This is a source-owned editorial projection, never a replay rewrite: the
# typed section target/catchline collision plus a typed structural body marker
# must prove the cut before it is admitted.
US_DRY_RUN_SECTION_CATCHLINE_BODY_PROJECTION_RULE_ID = (
    "us_dry_run_section_catchline_body_projection"
)
# Two source-owned whole-section INSERT candidates may carry the same USC
# catchline while supplying incompatible bodies.  This is not an orderable
# sequence: choosing one (or concatenating both) would turn a source ambiguity
# into legal state.  Refuse every member before Phase 1a seeds a synthetic
# section, retaining the candidate ops and a bounded payload witness on each
# typed refusal (AGENTS.md §1.7/§1.8).
US_DRY_RUN_REFUSED_CONFLICTING_WHOLE_SECTION_INSERTS_RULE_ID = (
    "us_dry_run_refused_conflicting_whole_section_inserts_same_target"
)
# A container-scope (whole-title / whole-chapter) each-place text patch whose
# structured exception list is unusable: the lowerer poisoned it (``unparsed``)
# or a per-section exception unit could not be located in the running text.
# Applying the strike anyway could delete text the enacted exceptions protect,
# so the op (or its per-section application) is refused as typed instead.
US_DRY_RUN_REFUSED_EACH_PLACE_EXCEPTIONS_UNUSABLE_RULE_ID = (
    "us_dry_run_refused_each_place_strike_exceptions_unusable"
)
# An owned container-scope each-place patch whose before-edition container has no
# applicable section carrying the quoted anchor (including the case where every
# candidate section is explicitly exempted).  Treating this as a successful
# empty fan-out would silently drop the operation from the dry-run account; the
# typed refusal keeps the source claim visible without inventing a target.
US_DRY_RUN_REFUSED_EACH_PLACE_NO_APPLICABLE_SECTION_RULE_ID = (
    "us_dry_run_refused_each_place_no_applicable_section"
)
# A typed technical-amendment override was parsed, but the dry-run could not
# prove the unique earlier operation pair it is allowed to supersede.  Keep the
# earlier operations (safe over-retention) and emit this blocking receipt rather
# than letting the later source row silently choose or duplicate a wave.
US_DRY_RUN_REFUSED_TECHNICAL_AMENDMENT_OVERRIDE_UNPROVEN_RULE_ID = (
    "us_dry_run_refused_technical_amendment_override_unproven"
)

# Residual dispositions (AGENTS.md §0/§9). The oracle is a witness; a residual
# carries which side the gap is on, never a silent repair-to-oracle.
DISPOSITION_LAWVM_WRONG = "lawvm_wrong"
DISPOSITION_ORACLE_SUSPECT = "oracle_suspect"
# A LawVM-side over-materialization on a section the oracle did NOT change: the op
# appended a full section body the oracle never recorded (a classification-table
# mis-route). A distinct, gate-BILLABLE disposition (projects to ``replay_bug``,
# witness ``lawvm_wrong``) — kept separate from a plain ``lawvm_wrong`` text
# mismatch so the length-ratio mis-route is identifiable, but NOT downgraded to
# the benign ``oracle_suspect`` family that would absorb it out of the gate.
DISPOSITION_OVER_MATERIALIZED = "over_materialized_mis_route"
DISPOSITION_MISSING_SOURCE = "missing_source"
# A CLAIMED section whose composed text mismatches the oracle while at least one
# on-target op was DEFERRED on temporal grounds (not yet effective / pending a
# condition at the after-edition cutoff) and the oracle changed the section: the
# OLRC pre-incorporated the future-effective text (F3), so the comparison is
# temporally incommensurable — the mismatch is driven by ops we CORRECTLY did
# not apply, not by a wrong materialization. Mirrors the unclaimed-section
# ``deferred_op`` typing in ``deferred_op_section_keys``; never a repair-to-oracle.
DISPOSITION_DEFERRED_OP = "deferred_op"
# A changed section the amendment layer would call missing_source, but whose real
# mechanism is the expiry of a temporary provision reverting to the prior
# permanent form (F2). Carries a temporal witness; never repaired to the oracle.
# (``DISPOSITION_SUNSET_REVERSION`` is imported from :mod:`sunset`.)

# Mutation-boundary proof / agreement-surface identity constants.
_BOUNDARY_SURFACE = "us_dry_run_section_changed_set"
_AGREEMENT_SURFACE = "us_dry_run_section_text"
_OWNER_PHASE = "dry_run"
_BOUNDARY_SAFE_DEFAULT = "classify_section_change_boundary_without_authorizing_replay"
_BOUNDARY_FORBIDDEN_SHORTCUTS = (
    "dry_run_boundary_as_replay_authorization",
    "oracle_changed_set_as_source_truth",
)

# The OLRC consolidation sometimes editorially incorporates a future-effective
# amendment's text into the consolidation BEFORE its statutory effective date
# (an editorial pre-dating). LawVM correctly defers the op against the
# after-edition cutoff, so the section appears in oracle-changed-but-not-claimed
# (the honest ``missing_source`` shape). This is NOT a lowering gap: the
# amendment WAS lowered but refused on temporal grounds. Reclassify the residual
# from ``missing_source`` to ``oracle_suspect`` (OLRC editorial-on-the-oracle)
# so the finding type is honest and not inflated as a missing-amendment gap.
US_DRY_RUN_DEFERRED_OP_INFLATED_AS_MISSING_SOURCE_RULE_ID = (
    "us_dry_run_resdeferred_op_inflated_as_missing_source"
)

# The report has several independent evidence lanes (row outcome, temporal
# refusal, and the oracle changed-set boundary).  They can legitimately point
# at the same section, but the published section accounting must assign that
# section to exactly one disposition.  This observation names any such
# shadowed evidence so a consumer can audit the precedence decision instead of
# mistaking raw lane counts for a partition.
US_DRY_RUN_SECTION_PARTITION_OVERLAP_RULE_ID = "us_dry_run_section_partition_overlap"

# Owned target-resolution recovery (AGENTS.md §0/§2.1; family
# ``target_resolution_recovery``). When the amendatory lowerer emits a bare-leaf
# sub-section target — e.g. ``title:10/section:2432/paragraph:1`` WITHOUT the
# parent ``subsection:b`` segment — the materializer's strict-equality matcher
# (``_locate_subsection_text``) refused the op as ``..._target_node_not_located``
# even when the targeted node was unambiguously present in the source-tree split.
# This is the suffix-match fallback: when strict equality fails, collect every
# source-tree node whose sub-section segments END with the target's segments; if
# EXACTLY ONE matches, resolve to it. Multiple matches refuse (§1.1: no silent
# target hijacking — the ambiguity stays visible as the existing typed residual).
#
# §0 ownership: the heuristic is named (this rule id), witness-anchored (the bare-
# leaf target address + the resolved node segments travel on
# :class:`USDryRunTargetRecovery`), strict-mode rejectable (the dry-run surface is
# ``effect_execution_authorization=False`` always — the recovery cannot leak into replay; a
# reviewer can compare ``target_recoveries`` against the residual ledger to audit
# any agree that depended on a recovery), and pinned by a synthetic regression
# (the witnessing test). The source witness is the lowerer's bare-leaf address
# (parsed amendment prose naming a leaf sub-unit without its parent subsection).
US_DRY_RUN_RECOVERED_BARE_LEAF_TARGET_VIA_UNIQUE_SUFFIX_RULE_ID = (
    "us_dry_run_recovered_bare_leaf_target_via_unique_suffix_match"
)
# A typed source-tree node can carry the same USC structural label with a
# different case from the lowerer's canonical LegalAddress (e.g. ``(J)`` in the
# annual edition versus ``subparagraph:j`` in a lowered operation).  Case-only
# identity normalization is safe only when the normalized path is unique; it is
# observable and never authorizes replay by itself.
US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_CASE_NORMALIZED_LABEL_RULE_ID = (
    "us_dry_run_recovered_subsection_target_via_case_normalized_label"
)
# A source edition can expose a run-in child under an intermediate container
# (for example ``subsection:d/paragraph:1/subparagraph:A``) while the amendatory
# citation names that child directly under the subsection (``subsection:d/
# subparagraph:A``).  Admit this shape only when the target's ordered segments
# map to exactly one source node with source-owned intermediate containers; the
# ambiguity firewall remains the same as the other target recoveries.
US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_INTERVENING_SOURCE_CONTAINER_RULE_ID = (
    "us_dry_run_recovered_subsection_target_via_intervening_source_container"
)
# Some annual-edition publishers carry a subsection/paragraph identity only on
# the typed ``subsection-head`` parent path; the body paragraphs then begin with
# a child marker (or no marker at all).  Recover only a unique contiguous span
# whose typed ``source_parent_path`` proves the requested path.  This is source
# shape evidence, not a raw-prose target resolver.
US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_SOURCE_PARENT_PATH_RULE_ID = (
    "us_dry_run_recovered_subsection_target_via_source_parent_path"
)
# A subsection-head parent path can carry an omitted paragraph body before its
# numbered child markers.  Recover only the first uniquely typed child span when
# the target label agrees with the first nested marker; this is a source-shape
# recovery, not an ordinal search through rendered prose.
US_DRY_RUN_RECOVERED_PARAGRAPH_TARGET_VIA_SOURCE_PARENT_PATH_RULE_ID = (
    "us_dry_run_recovered_paragraph_target_via_source_parent_path"
)
# A source instruction can state a section-level first run-in marker operation
# immediately followed by a bare ``paragraph (N)`` operation.  When the before
# edition's typed tree proves that the first marker belongs to exactly one
# subsection and that subsection has the named paragraph sibling, recover the
# omitted parent scope for that one compound pair.  This is deliberately
# narrower than the ordinary bare-leaf suffix fallback: duplicate paragraph
# labels, non-adjacent operations, and unproved source groups remain refused.
US_DRY_RUN_RECOVERED_COMPOUND_SECTION_CHILD_SCOPE_RULE_ID = (
    "us_dry_run_recovered_compound_section_child_scope"
)
# The running-node and running-subtree helpers can inspect the same typed
# recovery twice while composing one operation (for example, a case-normalized
# child followed by an each-place subtree pass).  The duplicate is one witness,
# not two source occurrences; collapse only exact typed duplicates at the report
# boundary and retain the count under this named accounting rule.
US_DRY_RUN_TARGET_RECOVERY_DUPLICATE_OBSERVATION_RULE_ID = (
    "us_dry_run_target_recovery_duplicate_observation"
)
US_DRY_RUN_RECOVERED_TEXT_ANCHOR_ARTICLE_VARIANT_RULE_ID = (
    "us_dry_run_recovered_text_anchor_article_variant"
)
US_DRY_RUN_RECOVERED_TEXT_ANCHOR_APOSTROPHE_VARIANT_RULE_ID = (
    "us_dry_run_recovered_text_anchor_apostrophe_variant"
)
# A typed structural-end replacement may temporarily own a complete parent span
# while duplicate child labels are present (for example, a new paragraph (2)
# followed by the preserved old paragraph (2) before a later renumber).  When the
# replacement deliberately defers child indexing, a later patch against that
# parent must consume the complete typed override rather than trimming it at the
# stale first source child.  This is a source-tree span observation, not a prose
# reparse or a target-widening fallback.
US_DRY_RUN_STRUCTURAL_PARENT_OVERRIDE_FULL_SUBTREE_RULE_ID = (
    "us_dry_run_structural_parent_override_full_subtree"
)
# A typed insert-after/before operation can be replayed against text that already
# contains its exact inserted operand.  This occurs when one Public Law creates a
# section with the final phrase and a later conforming/clerical Public Law repeats
# the same insertion instruction (PL 112-29 §83 + PL 112-274's §123(a) patch).  The
# source witness is the typed insert-family rule plus the exact anchor/suffix in the
# already-resolved target node.  The materializer records a no-op observation rather
# than duplicating the suffix; this is evidence only and never replay authorization.
US_DRY_RUN_IDEMPOTENT_TEXT_INSERT_ALREADY_PRESENT_RULE_ID = (
    "us_dry_run_idempotent_text_insert_already_present"
)
# A lowered structural insert-after whose typed source-tree anchor is followed
# by an unlabeled flush node must splice the new sibling before that flush text.
# The ordinary direct-call path intentionally keeps its historical "after the
# full subtree" behavior; this rule is admitted only for the lowerer's explicit
# INSERT_NODE_AFTER witness and emits the preserved flush span for audit.
US_DRY_RUN_INSERT_AFTER_NODE_BEFORE_UNLABELED_TAIL_RULE_ID = (
    "us_dry_run_insert_after_node_before_unlabeled_tail"
)
# A run-in annual-edition node may carry its ancestor marker in the same source
# span as the targeted child (``(b)(1) ...``).  A child REPLACE payload repeats
# only its own marker (``(1)(A) ...``); preserve the source-owned ancestor prefix
# instead of deleting the subsection designation from the section surface.
US_DRY_RUN_PRESERVED_RUN_IN_PARENT_MARKER_RULE_ID = (
    "us_dry_run_preserved_run_in_parent_marker"
)
# A cross-level RENUMBER may move a source node whose source-tree span owns the
# complete run-in marker path (``(b)(1)``) to a new destination root
# (``subsection (a)``).  The section-text projection must rebuild only that
# source-owned marker run; the typed migration remains the authority and this
# observation is audit evidence for the surface projection.
US_DRY_RUN_RENUMBER_RUN_IN_MARKER_PROJECTION_RULE_ID = (
    "us_dry_run_renumber_run_in_marker_projection"
)
# A source-parent path can own a node identity even when the publisher omitted
# that node's leading marker from the statutory body.  A RENUMBER in this shape
# is an identity-only rekey: preserve the body surface, carry the typed
# migration/crosswalk, and never invent a marker by scanning prose.
US_DRY_RUN_RENUMBER_SOURCE_PARENT_PATH_IDENTITY_REKEY_RULE_ID = (
    "us_dry_run_renumber_source_parent_path_identity_rekey"
)
# A typed subsection payload may repeat a publisher-owned parent marker that is
# absent from the before-edition body span.  Strip only that root transport
# marker, retaining the typed payload and emitting a projection observation.
US_DRY_RUN_SOURCE_PARENT_PATH_BODY_PROJECTION_RULE_ID = (
    "us_dry_run_source_parent_path_body_projection"
)
# A source-owned heading/body pair can differ from the annual Code only in
# capitalization (for example, USLM ``<headingText class="smallCaps">or crsc``
# versus the Code's ``or CRSC``).  Preserve the enacted text and classify this
# exact comparison projection as oracle-suspect; never case-fold replay itself.
US_DRY_RUN_RESIDUAL_ORACLE_CASE_PROJECTION_RULE_ID = (
    "us_dry_run_residual_oracle_case_projection_after_source_patch"
)
# The annual Code may normalize one source-owned compound dash spelling while a
# same-wave inserted section is moved across identities (PL 114-92 §1082(a)'s
# ``propellant– actuated`` → ``propellant-actuated``). Admit only the complete,
# typed INSERT payload projection with exactly one witnessed dash-space token;
# replay keeps the enacted glyph and spacing.
US_DRY_RUN_RESIDUAL_ORACLE_CREATED_SECTION_DASH_PROJECTION_RULE_ID = (
    "us_dry_run_residual_oracle_created_section_dash_projection"
)

def _norm(text: str) -> str:
    return normalize_inline_comparison_text(text)


# The OLRC consolidation strips the quotation marks USLM wraps a quoted-inserted
# statutory block in (the enacted text reads ``"(1) ...; "(2) ...``; the published
# Code reads ``(1) ...; (2) ...``) and adds courtesy spacing after the em-dash that
# introduces the inserted block. These are editorial normalizations on the oracle
# side, not lowering defects: when our composed text matches the oracle after this
# editorial projection (but NOT before it), the residual is ``oracle_suspect``, the
# generalized F1 class — we never repair our materialized text to the oracle.
# Both curly AND straight quote marks are folded: the enacted USLM amendment
# wraps inserted matter and defined terms in curly quotes (``‘CARES forbearance
# claim’``), while the OLRC consolidated Code re-renders them as straight quotes
# (``"CARES forbearance claim"``) or drops them. Equating quote *shape* across the
# two surfaces can never manufacture a false agreement between texts that differ in
# any non-quote character; it only undoes the OLRC's quote re-rendering.
_EDITORIAL_QUOTE_CHARS = "“”‘’„‚«»\"'"
# The OLRC re-spaces the boundary where a quoted block is spliced in: the enacted
# text wraps the inserted matter in quotes (``if—“(1) ...``) and, with the quotes
# stripped, the published Code inserts a courtesy space after the introductory
# dash/colon (``if— (1) ...``). Collapse that boundary space for classification.
_EDITORIAL_DASH_PAREN_SPACE_RE = compile_classifier_regex(r"([—–:])\s+\(", classifier_id="us_federal.dry_run.module.853", enable_prefilter=False)
# OLRC dash-to-word courtesy space (40:6121 witness): enacted through-tail
# replacement joins the heading continuation directly after an em dash
# (``Firearms—Duties``); the Code renders a courtesy space
# (``Firearms— Duties``). Projection-only; never mutates materialized text.
_EDITORIAL_DASH_WORD_SPACE_RE = compile_classifier_regex(r"([—–])\s+(?=[A-Z])", classifier_id="us_federal.dry_run.module.858", enable_prefilter=False)
# OLRC quotedContent block-boundary spacing (AIA chapter 32 witness): USLM wraps
# inserted subsection/list markers in quotes, so after quote stripping the faithful
# materialization has ``review.(b)`` or ``321;(2)`` while the Code surface uses
# ``review. (b)`` / ``321; (2)``. Collapse only punctuation-to-parenthetical-marker
# space; other parenthetical spacing remains visible.
_EDITORIAL_PUNCT_PAREN_MARKER_SPACE_RE = compile_classifier_regex(r"([.;])\s+(\([A-Za-z0-9]+[)\.])", classifier_id="us_federal.dry_run.module.864", enable_prefilter=False)
# OLRC insert-after courtesy space (F1, §507(d) and the comma-anchor generalization):
# the enacted instruction inserts matter directly after an anchor that ends in a
# closing ``)`` (``inserting "excluding …" after "(a)(8)"`` -> faithful
# ``(a)(8)excluding``) or a comma (``inserting "1182(1)," after "707(b),"`` ->
# faithful ``707(b),1182(1),``; ``inserting "Mount Vernon," after "Tacoma,"`` ->
# ``Tacoma,Mount Vernon,``), but the published Code adds a courtesy space after the
# anchor (``(a)(8) excluding`` / ``707(b), 1182(1),`` / ``Tacoma, Mount Vernon,``).
# The quotedText literal carries NO leading space (verified against the source
# bytes), so the materialization is faithful and the space is oracle editorial.
# Collapse a single space the oracle adds after a closing ``)`` or a ``,`` that is
# followed by a word/quote character or the next structural marker. Applied to
# BOTH sides symmetrically: it only erases the difference when that anchor-adjacent
# space is the SOLE divergence — it never invents agreement between texts that
# differ in any other character.
_EDITORIAL_INSERT_AFTER_ANCHOR_SPACE_RE = compile_classifier_regex(
    r"([),])\s+(?=[\w“”‘’\"'(])",
    classifier_id="us_federal.dry_run.module.879",
    enable_prefilter=False,
)
# Same insert-after courtesy family for semicolon anchors, witnessed by AIA §25:
# ``inserting "and" after the semicolon`` faithfully yields ``;and`` while OLRC
# prints ``; and``. Keep this narrow to the conjunction token.
_EDITORIAL_SEMICOLON_AND_SPACE_RE = compile_classifier_regex(r";\s+(?=and\b)", classifier_id="us_federal.dry_run.module.885", enable_prefilter=False)
_EDITORIAL_CONJ_PAREN_MARKER_SPACE_RE = compile_classifier_regex(
    r"(;\s*(?:and|or))\s+(\([A-Za-z0-9]+[)\.])",
    classifier_id="us_federal.dry_run.module.886",
    enable_prefilter=False,
)
# USLM occasionally flattens a source phrase across an inline element boundary
# (PL 114-22 §101(a) renders ``undersection 3013``), while OLRC restores the
# ordinary word boundary in the annual Code.  This comparison-only projection is
# deliberately the single attested compound; it must not become a blanket
# whitespace repair or alter materialized legal text.
_EDITORIAL_UNDERSECTION_SPACE_RE = compile_classifier_regex(
    r"\bundersection\b",
    classifier_id="us.dry_run.editorial_undersection_space",
    enable_prefilter=False,
)
# OLRC hyphenated-compound line-wrap space (F1, ``non- Federal`` -> ``non-Federal``)
# is the jurisdiction-agnostic ``editorial_hyphen_wrap_space`` primitive, now owned
# by the shared comparison-normalization registry
# (:data:`EDITORIAL_HYPHEN_WRAP_SPACE_RULE`). The enacted USLM ``quotedText`` payload
# preserves a line-wrap space after an intra-word hyphen (``the non- Federal cost
# share`` — the PL text broke ``non-Federal`` across a line), which the materializer
# faithfully reproduces; the OLRC consolidated Code re-joins the hyphenated compound.
# The shared rule collapses ONLY a space BETWEEN two word characters joined by a
# hyphen (``\w-\s+\w``) — never a space after a standalone dash/em-dash introducer
# (those are handled by :data:`_EDITORIAL_DASH_PAREN_SPACE_RE`). Applied to BOTH sides
# symmetrically in :func:`_norm_editorial`: it only erases the difference when this
# intra-word hyphen-wrap space is the SOLE divergence.

# Detect a payload that opens with a new-section catchline (possibly after the USLM
# quotedContent wrapper's leading quote). Used to decide when a whole-section INSERT
# should project its own catchline off the body-only oracle surface.
_SECTION_CATCHLINE_RE = re.compile(
    r"^\s*(?:[\"“]\s*)?\[?\s*§+\s*"
    r"(?P<num>[0-9]+[A-Za-z]*(?:[-‐‑–][0-9]+[A-Za-z]*)?)\.\s*"
)


def _payload_section_number(payload_text: str) -> str | None:
    m = _SECTION_CATCHLINE_RE.match(payload_text or "")
    return m.group("num") if m is not None else None


def _structured_section_payload_body(
    payload: IRNode | None, section_number: str
) -> str | None:
    """Return a source-owned body for a single structured section payload.

    ``amendatory._quoted_content_node`` retains this child carrier when USLM's
    ``<num>`` and ``<content>`` flatten without a quote boundary. The text field
    remains the raw payload witness; this helper only consumes the typed child at
    the materialization waist, so the dry-run never re-derives a heading/body cut
    by scanning raw prose.
    """
    if payload is None:
        return None
    matches = tuple(
        child
        for child in payload.children
        if child.kind is IRNodeKind.SECTION and child.label == section_number
    )
    if len(matches) != 1:
        return None
    return matches[0].text


def _typed_section_catchline_projection(
    payload: IRNode | None,
    section_number: str,
    *,
    source_witness: str,
) -> _FlattenedSectionCatchlineProjection | None:
    """Return a projection witness for a typed whole-section INSERT.

    The typed SECTION child owns the body boundary, so replay must consume its
    descendants rather than split the flattened payload.  The comparison plane
    still needs the same catchline/body accounting as the historical flat
    INSERT lane.  Admit that observation only when the child exposes a first
    structural descendant, the payload's typed section identity matches the
    operation section, and the source clause carries the same catchline/body
    boundary.  This never changes the materialized body or grants replay
    authority.
    """
    if payload is None or not payload.text or len(payload.children) != 1:
        return None
    section = payload.children[0]
    if (
        section.kind is not IRNodeKind.SECTION
        or not section.label
        or not US_LABEL_ALGEBRA.collides(
            US_LABEL_ALGEBRA.parse(section.label),
            (US_LABEL_ALGEBRA.parse(section_number),),
        )
    ):
        return None
    descendants = tuple(
        child
        for child in section.children
        if child.kind in _TYPED_PAYLOAD_INDEX_KINDS and child.label
    )
    if not descendants:
        return None
    body_marker = f"({descendants[0].label})"
    catchline_match = _SECTION_CATCHLINE_RE.match(payload.text)
    if catchline_match is None:
        return None
    body_start = payload.text.find(body_marker, catchline_match.end())
    if body_start < 0:
        return None
    catchline_text = payload.text[:body_start].strip()
    if not catchline_text:
        return None
    # Source bytes are an evidence footing for this projection, not a second
    # parser.  Require the typed catchline and first marker to occur in the
    # operation's own clause before recording the observation.
    if not source_witness or catchline_text not in source_witness:
        return None
    source_marker = source_witness.find(body_marker, source_witness.find(catchline_text))
    if source_marker < 0:
        return None
    return _FlattenedSectionCatchlineProjection(
        body_text=section.text,
        catchline_text=catchline_text,
        body_marker=body_marker,
        mode="typed_child",
    )


@dataclass(frozen=True, slots=True)
class _FlattenedSectionCatchlineProjection:
    """Typed witness for a flat section-catchline/body projection.

    USLM sometimes flattens a whole-section ``quotedContent`` carrier after its
    typed child has been lost: ``§ 28. Heading. (a) Body``.  The catchline is
    source-owned metadata while the annual-edition comparison surface begins at
    the first typed subsection marker.  This carrier records the exact cut; it
    is not a semantic operation and is only admitted after the structural split
    proves the marker that follows the catchline.
    """

    body_text: str
    catchline_text: str
    body_marker: str
    mode: str = "flattened_marker"


def _project_flattened_section_catchline(
    payload_text: str,
    section_number: str,
    *,
    source_witness: str,
) -> _FlattenedSectionCatchlineProjection | None:
    """Project a flat ``§ <section>. <heading> (a)…`` payload to body text.

    The leading ``§`` predicate is only a structural prefilter.  Admission also
    requires the typed section parser to expose a first child node and to emit
    its explicit ``statutory text precedes the first enumerated marker`` witness;
    the marker token found in the carrier must equal that node's label; and the
    operation's carried source clause must independently show the quoted
    catchline/body boundary.  A heading/reference with no source boundary stays
    untouched even if a parenthetical happens to look like ``(a)``.
    """
    candidate = payload_text or ""
    if candidate and candidate[0] in {'"', "“"}:
        after_quote = candidate[1:].lstrip()
        if _payload_section_number(after_quote) == section_number:
            candidate = after_quote
    match = _SECTION_CATCHLINE_RE.match(candidate)
    if match is None or match.group("num") != section_number:
        return None

    synthetic = synthetic_usc_section(
        title=1,
        section=section_number,
        text=candidate,
    )
    nodes, findings = split_statutory_subsections(synthetic)
    if not nodes:
        return None
    first = nodes[0]
    if first.address.path[:-1] != synthetic.address.path:
        return None
    if not any(
        finding.get("rule_id") == _SUBSECTION_PARSE_AMBIGUOUS
        and finding.get("reason")
        == "statutory text precedes the first enumerated marker"
        for finding in findings
    ):
        return None

    marker_scan = candidate.translate({ord(char): " " for char in '\"“”'})
    marker = _BOUNDARY_MARKER_RE.search(marker_scan, match.end())
    if marker is None or marker.group("token") != first.label:
        return None
    catchline_text = candidate[match.start() : marker.start()].strip()
    if not catchline_text:
        return None
    # The source clause is an evidence witness, not a second parser: it must
    # carry this exact section's quoted catchline and the same first marker.  A
    # raw parenthetical elsewhere in the flattened payload cannot authorize the
    # projection without this source-boundary proof (§1.11/§1.12).
    section_needle = f"§ {section_number}."
    source_boundary_proven = False
    source_offset = source_witness.find(section_needle)
    while source_offset >= 0:
        body_quote = source_witness.find(
            f"“{marker.group(0)}", source_offset + len(section_needle)
        )
        if body_quote >= 0:
            source_boundary_proven = True
            break
        source_offset = source_witness.find(section_needle, source_offset + 1)
    if not source_boundary_proven:
        return None
    body_marker = marker.group(0)
    return _FlattenedSectionCatchlineProjection(
        body_text=candidate[marker.start() :],
        catchline_text=catchline_text,
        body_marker=body_marker,
    )


def _typed_payload_section_number(payload: IRNode | None) -> str | None:
    """Return a unique section label carried by a structured INSERT payload.

    The flattened USLM catchline is not always punctuation-complete (for
    example ``§ 2350n`` without a period), while the quoted ``<num>`` child is
    typed and stable.  This helper is only used by synthetic-before seeding;
    it never scans prose or broadens a target beyond the operation's own
    section address.
    """
    if payload is None or len(payload.children) != 1:
        return None
    candidate = payload.text.lstrip()
    if candidate[:1] in {'"', "“"}:
        candidate = candidate[1:].lstrip()
    if not candidate.startswith("§"):
        return None
    child = payload.children[0]
    if child.kind is not IRNodeKind.SECTION or not child.label:
        return None
    return child.label


# Statutes-at-Large-style section catchline: ``SEC. <num>. <heading>`` (no ``§``).
# USLM quotes a Public Law section's heading verbatim into the quotedContent
# block, so a mis-routed INSERT (PL section X routed to the wrong USC target)
# carries the PL section's heading at the very start of the payload. Used to
# detect silent target hijacking for INSERT ops (AGENTS.md §1.1) — the
# existing ``_SECTION_CATCHLINE_RE`` only recognizes USLM ``§`` form and so
# misses the Statutes-at-Large shape entirely.
_INSERT_SEC_CATCHLINE_RE = re.compile(
    r"^\s*(?:[\"“]\s*)?SEC\.\s*"
    r"(?P<num>[0-9]+[A-Za-z]*(?:[-‐‑–][0-9]+[A-Za-z]*)?)\.\s*",
    re.IGNORECASE,
)


def _insert_payload_catchline_section_number(payload_text: str) -> str | None:
    """Return the leading catchline's section number on an INSERT payload.

    Recognizes both USLM positive-law form (``§ <num>. <heading>``) and
    Statutes-at-Large form (``SEC. <num>. <heading>``), tolerating an optional
    leading wrapper double-quote (the USLM converter precedes
    ``quotedContent`` with ``"``). Returns ``None`` when the payload does not
    open with a section-level catchline (a body-only insert like ``(a) Foo.``
    or a fresh-section subsection insert).

    Used by the INSERT-materialization path to detect a mis-routed op whose
    payload carries a different section's catchline: appending that body to
    the named target would silently materialize another section's text under
    the wrong address (AGENTS.md §1.1: no silent target hijacking).
    """
    if not payload_text:
        return None
    uslm = _payload_section_number(payload_text)
    if uslm is not None:
        return uslm
    m = _INSERT_SEC_CATCHLINE_RE.match(payload_text)
    return m.group("num") if m is not None else None


@dataclass(frozen=True, slots=True)
class _WholeSectionInsertCandidate:
    """Typed identity/body witness for one whole-section INSERT candidate."""

    target_key: str
    section: str
    payload_signature: str


def _whole_section_insert_target_key(
    operation: LegalOperation, *, title: int
) -> _WholeSectionInsertCandidate | None:
    """Return a typed target/body witness for a whole-section INSERT candidate.

    This is deliberately a typed-operation validator, not a replay fallback:
    the operation already owns the ``INSERT`` action, the bare section address,
    and the payload carrier.  The leading catchline is used only as a structural
    identity prefilter (the same source-owned helper used by the INSERT
    materializer); the payload text is then compared as the candidate's typed
    body witness.  A body-less or non-catchline insert is outside this guard and
    remains on the existing lowering/refusal lanes.
    """
    if operation.action is not StructuralAction.INSERT:
        return None
    path = operation.target.path
    if (
        len(path) != 2
        or path[0][0] != "title"
        or path[0][1] != str(title)
        or path[1][0] != "section"
    ):
        return None
    payload = operation.payload
    if payload is None or not payload.text:
        return None
    section = path[1][1]
    payload_section = _insert_payload_catchline_section_number(payload.text)
    if payload_section is None:
        return None
    # Catchline/target identity is owned by the US label algebra.  Do not group
    # a payload that names a different section here; that is the separate
    # catchline-mismatch refusal and must retain its more specific diagnosis.
    if not US_LABEL_ALGEBRA.collides(
        US_LABEL_ALGEBRA.parse(payload_section),
        (US_LABEL_ALGEBRA.parse(section),),
    ):
        return None
    target_key = f"{path[0][1]}:{US_LABEL_ALGEBRA.parse(section).collision_key}"
    # Keep the complete typed payload as the comparison witness.  Whitespace
    # normalization only prevents line wrapping from manufacturing a conflict;
    # quotation/punctuation/content differences remain incompatible.
    return _WholeSectionInsertCandidate(
        target_key=target_key,
        section=section,
        payload_signature=_normalize_text(payload.text),
    )


def _conflicting_whole_section_insert_groups(
    operations: Iterable[LegalOperation], *, title: int
) -> dict[str, tuple[LegalOperation, ...]]:
    """Find same-target whole-section INSERT groups with incompatible bodies.

    The result is evidence only: no winner is selected and no operation is
    removed here.  The caller emits one refusal for *every* member before
    materialization, so the source candidates stay conserved and strict mode can
    reject the unresolved branch.
    """
    grouped: dict[str, list[tuple[LegalOperation, _WholeSectionInsertCandidate]]] = {}
    for operation in operations:
        candidate = _whole_section_insert_target_key(operation, title=title)
        if candidate is None:
            continue
        grouped.setdefault(candidate.target_key, []).append((operation, candidate))

    conflicts: dict[str, tuple[LegalOperation, ...]] = {}
    for target_key, entries in grouped.items():
        if len({candidate.payload_signature for _operation, candidate in entries}) < 2:
            continue
        ordered = tuple(
            operation
            for operation, _candidate in sorted(
                entries,
                key=lambda entry: (
                    entry[0].source.enacted if entry[0].source else "",
                    entry[0].source.statute_id if entry[0].source else "",
                    entry[0].sequence,
                    entry[0].op_id,
                ),
            )
        )
        conflicts[target_key] = ordered
    return conflicts


def _norm_editorial(text: str) -> str:
    """Comparison projection that additionally undoes OLRC editorial splicing.

    Drops the quote marks the USLM amendment wraps inserted statutory matter in,
    the courtesy space the OLRC inserts after the introductory dash/colon of an
    inserted block, and the courtesy space it inserts after an insert-after anchor
    ending in ``)`` or ``,``. Used only to CLASSIFY a residual (lawvm_wrong vs
    oracle_suspect); never to repair the materialized text. A residual that vanishes
    under this projection but not under :func:`_norm` is editorial on the oracle
    side — the generalized F1 class.
    """
    stripped = text.translate({ord(ch): None for ch in _EDITORIAL_QUOTE_CHARS})
    respaced = _EDITORIAL_DASH_PAREN_SPACE_RE.sub(r"\1(", stripped)
    respaced = _EDITORIAL_DASH_WORD_SPACE_RE.sub(r"\1", respaced)
    respaced = _EDITORIAL_PUNCT_PAREN_MARKER_SPACE_RE.sub(r"\1\2", respaced)
    respaced = _EDITORIAL_INSERT_AFTER_ANCHOR_SPACE_RE.sub(r"\1", respaced)
    respaced = _EDITORIAL_SEMICOLON_AND_SPACE_RE.sub(";", respaced)
    respaced = _EDITORIAL_CONJ_PAREN_MARKER_SPACE_RE.sub(r"\1\2", respaced)
    respaced = _EDITORIAL_UNDERSECTION_SPACE_RE.sub("under section", respaced)
    respaced = normalize_comparison_text(
        respaced, (EDITORIAL_HYPHEN_WRAP_SPACE_RULE,)
    ).text
    return _norm(respaced)


def _has_oracle_created_section_dash_projection(
    *,
    insert_operation: LegalOperation,
    materialized: str,
    oracle: str,
) -> bool:
    """Prove one typed inserted-section dash projection on the comparison plane.

    This is deliberately not part of the global editorial normalizer: a lone
    dash glyph can be legally meaningful elsewhere. Admission requires the
    exact typed whole-section INSERT payload, exactly one source/materialized
    dash-plus-space token, and complete equality after changing only that token
    (with the existing quote/editorial projection). The helper never mutates the
    materialized text or grants replay authority.
    """
    if (
        insert_operation.action is not StructuralAction.INSERT
        or insert_operation.payload is None
        or insert_operation.source is None
        or not materialized
        or not oracle
        or _norm(materialized) == _norm(oracle)
    ):
        return False
    payload_text = insert_operation.payload.text
    if not payload_text:
        return False
    source_witness = insert_operation.source.raw_text
    if not source_witness:
        return False
    dash_variants = ("‐", "‑", "‒", "–", "—", "―", "−")
    for dash in dash_variants:
        token = f"{dash} "
        if (
            payload_text.count(token) != 1
            or source_witness.count(token) != 1
            or materialized.count(token) != 1
        ):
            continue
        token_start = materialized.find(token)
        token_end = token_start + len(token)
        if (
            token_start <= 0
            or token_end >= len(materialized)
            or not materialized[token_start - 1].isalpha()
            or not materialized[token_end].isalpha()
        ):
            continue
        projected = materialized.replace(token, "-", 1)
        if _norm_editorial(materialized) == _norm_editorial(oracle):
            return False
        if _norm_editorial(projected) == _norm_editorial(oracle):
            return True
    return False


def _norm_olrc_grammar_cleanup(text: str) -> str:
    respaced = re.sub(r"\s+([,;:.])", r"\1", text)
    respaced = respaced.replace(
        "issued a certificate correcting such error",
        "issue a certificate correcting such error",
    )
    return _norm_editorial(respaced)


def _heading_projection_operands(raw_text: str) -> tuple[str, str] | None:
    """Extract the two quoted operands from a typed heading finding witness."""
    operands = tuple(
        match.group("text")
        for match in _HEADING_QUOTED_OPERAND_RE.finditer(raw_text)
    )
    if len(operands) < 2:
        return None
    return operands[0], operands[1]


def _heading_projection_matches(
    materialized: str,
    oracle_text: str,
    projections: Iterable[USDryRunHeadingProjection],
) -> bool:
    """Prove a mismatch is exactly a held-out heading projection.

    The candidate substitution is made only from the quoted operands carried by
    the typed heading finding, and is used for comparison classification—not to
    mutate or authorize the materialized text.
    """
    for projection in projections:
        if not projection.old_text or projection.old_text not in materialized:
            continue
        projected = materialized.replace(projection.old_text, projection.new_text, 1)
        if _norm_editorial(projected) == _norm_editorial(oracle_text):
            return True
    return False


def _probable_intent_oracle_finding(
    *,
    section_key: str,
    after_section: UscSection | None,
    operations: Sequence[LegalOperation],
) -> USDryRunOracleEditorialFinding | None:
    """Return a typed OLRC note witness for a probable-intent substitution.

    The note is admitted only when its quoted old/new terms match a whole-section
    typed text patch in the source operation stream.  This is a comparison-side
    classification: it never changes the operation's selector or materialized
    text, and a subsection-scoped or unrelated patch cannot acquire the finding.
    """
    if after_section is None:
        return None
    if not any(
        operation.action is StructuralAction.TEXT_PATCH
        and len(operation.target.path) == 2
        and operation.target.path[0][0] == "title"
        and operation.target.path[1][0] == "section"
        and operation.text_patch is not None
        and bool(operation.text_patch.replacement)
        for operation in operations
    ):
        return None

    for note in after_section.notes:
        if _ORACLE_PROBABLE_INTENT_SUBSTITUTION_RE.search(note.text) is None:
            continue
        body = _norm(note.text).casefold()
        matching_ids = tuple(
            operation.op_id
            for operation in operations
            if operation.action is StructuralAction.TEXT_PATCH
            and len(operation.target.path) == 2
            and operation.target.path[0][0] == "title"
            and operation.target.path[1][0] == "section"
            and operation.text_patch is not None
            and operation.text_patch.replacement
            and _norm(operation.text_patch.selector.match_text).casefold() in body
            and _norm(operation.text_patch.replacement).casefold() in body
        )
        if matching_ids:
            return USDryRunOracleEditorialFinding(
                section_key=section_key,
                operation_ids=matching_ids,
                note_head=note.head,
                note_text=note.text[:400],
            )
    return None


_SECTION_REFERENCE_REKEY_RE = compile_classifier_regex(
    r"\bsection\s+(?P<label>\d+[A-Za-z]?)\b",
    re.IGNORECASE,
    classifier_id="us_federal.dry_run.module.1433",
    enable_prefilter=True,
)

# A bounded source/reference surface parser for Act-relative section citations.
# It is only a candidate extractor; the typed lowerer mapping and full-text
# equality proof below are required before a comparison residual is classified.
_ACT_SECTION_REFERENCE_SURFACE_RE = compile_classifier_regex(
    r"\bsection\s{1,3}(?P<section>"
    # Try the dashed label before the bare prefix so ``464z–4`` is one typed
    # citation rather than ``464z`` followed by an unowned tail.
    r"(?:[0-9]{1,5}[A-Za-z]{0,4}[-‐‑‒–][0-9]{1,5}[A-Za-z]{0,4}|"
    r"[0-9]{1,5}[A-Za-z]{0,4})"
    r")"
    r"(?![A-Za-z0-9])",
    re.IGNORECASE,
    classifier_id="us.dry_run.act_section_reference_projection",
)
_ACT_SECTION_REFERENCE_SEGMENT_RE = compile_classifier_regex(
    r"\s{0,3}\([A-Za-z0-9]{1,8}\)",
    classifier_id="us_federal.dry_run.module.1452",
    enable_prefilter=True,
)


# A complete U.S.C. citation is a source-language object here, not a raw
# substring predicate.  The bounded grammar deliberately excludes prose such
# as ``Section 102A ... (50 U.S.C. 403-1)``: only a text patch whose complete
# selector/replacement operands are citations can witness a comparison-only
# codification rekey.
_USC_REFERENCE_RE = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(?P<title>\d{1,3})[ \t]{1,3}U\.S\.C\.[ \t]{0,3}"
    r"(?P<section>\d{1,5}[A-Za-z]?"
    r"(?:[ \t]{0,3}[-\u2010-\u2015][ \t]{0,3}\d{1,5}[A-Za-z]?)?)"
    r"(?P<subsections>(?:\([A-Za-z0-9]{1,4}\)){0,8})"
    r"(?P<qualifier>[ \t]{1,3}(?:et[ \t]{1,3}seq\.?|note))?"
    r"(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_USC_SECTION_DASH_SPACE_RE = compile_classifier_regex(r"[ \t]{0,3}[-\u2010-\u2015][ \t]{0,3}", classifier_id="us_federal.dry_run.module.1472", enable_prefilter=False)
# Complete prose-form citation whose OLRC projection may drop the trailing
# ``United States Code`` courtesy suffix.  This recognizer is a bounded source
# predicate only; the typed operation payload and full-text equality proof below
# authorize the comparison classification.
_PROSE_USC_CITATION_SUFFIX_RE = compile_classifier_regex(
    r"(?P<prefix>\bsection[ ]+[0-9A-Za-z()]{1,40}[ ]+of[ ]+title[ ]+[0-9]{1,3})"
    r"(?P<suffix>,[ ]+United[ ]+States[ ]+Code)\b",
    re.IGNORECASE,
    classifier_id="us.dry_run.prose_usc_citation_suffix",
)


@dataclass(frozen=True, slots=True)
class _USCReferenceIdentity:
    """Canonical semantic identity of one complete U.S.C. citation."""

    title: str
    section: str
    subsections: str
    qualifier: str


@dataclass(frozen=True, slots=True)
class _USCReference:
    """One parsed citation, retaining its source surface for projection."""

    identity: _USCReferenceIdentity
    surface: str


@dataclass(frozen=True, slots=True)
class _USCReferenceRekey:
    """A source-witnessed old-to-new U.S.C. citation mapping."""

    old: _USCReference
    new: _USCReference


@dataclass(frozen=True, slots=True)
class _ActSectionReferenceSurfaceMatch:
    """One bounded Act-relative citation surface extracted from typed text."""

    section: str
    segments: str
    surface: str
    start: int
    end: int


def _act_section_reference_surface_matches(
    text: str,
) -> tuple[_ActSectionReferenceSurfaceMatch, ...]:
    """Extract complete bounded section-label surfaces from one typed string."""
    matches: list[_ActSectionReferenceSurfaceMatch] = []
    for match in _ACT_SECTION_REFERENCE_SURFACE_RE.finditer(text):
        cursor = match.end()
        segment_parts: list[str] = []
        for _ in range(8):
            segment = _ACT_SECTION_REFERENCE_SEGMENT_RE.match(text, cursor)
            if segment is None:
                break
            segment_parts.append(segment.group(0))
            cursor = segment.end()
        surface = text[match.start() : cursor].strip()
        matches.append(
            _ActSectionReferenceSurfaceMatch(
                section=match.group("section"),
                segments="".join(segment_parts),
                surface=surface,
                start=match.start(),
                end=cursor,
            )
        )
    return tuple(matches)


def _usc_reference_from_match(match: re.Match[str]) -> _USCReference:
    section = _USC_SECTION_DASH_SPACE_RE.sub("-", match.group("section"))
    qualifier = (match.group("qualifier") or "").strip()
    return _USCReference(
        identity=_USCReferenceIdentity(
            title=match.group("title").casefold(),
            section=section.casefold(),
            subsections=match.group("subsections").casefold(),
            qualifier=qualifier.casefold(),
        ),
        surface=match.group(0).strip(),
    )


def _parse_usc_reference_operand(text: str) -> _USCReference | None:
    """Parse a complete citation operand, allowing one enclosing pair."""
    candidate = text.strip().replace("\u00a0", " ")
    for _ in range(2):
        match = _USC_REFERENCE_RE.fullmatch(candidate)
        if match is not None:
            return _usc_reference_from_match(match)
        if not (candidate.startswith("(") and candidate.endswith(")")):
            break
        candidate = candidate[1:-1].strip()
    return None


def _usc_reference_rekey_pairs(
    operations: Iterable[LegalOperation],
) -> tuple[_USCReferenceRekey, ...]:
    """Collect complete source-witnessed U.S.C. citation rekeys.

    The pair is evidence for an OLRC comparison projection only.  It is not a
    replay operation and cannot turn a failed source patch into an authorized
    mutation.  Same-title mappings are the conservative codification family;
    cross-title citation edits remain ordinary text mismatches until separately
    owned by a typed rule.
    """
    pairs: list[_USCReferenceRekey] = []
    for operation in operations:
        patch = operation.text_patch
        if patch is None or patch.replacement is None:
            continue
        old = _parse_usc_reference_operand(patch.selector.match_text)
        new = _parse_usc_reference_operand(patch.replacement)
        if old is None or new is None:
            continue
        if old.identity.title != new.identity.title:
            continue
        if old.identity == new.identity:
            continue
        pair = _USCReferenceRekey(old=old, new=new)
        if pair not in pairs:
            pairs.append(pair)
    return tuple(pairs)


def _replace_usc_reference(
    text: str,
    old: _USCReference,
    new: _USCReference,
) -> tuple[str, bool]:
    """Replace complete citations matching ``old`` with ``new``'s surface."""
    matches = [
        match
        for match in _USC_REFERENCE_RE.finditer(text)
        if _usc_reference_from_match(match).identity == old.identity
    ]
    if not matches:
        return text, False
    pieces: list[str] = []
    cursor = 0
    for match in matches:
        pieces.append(text[cursor : match.start()])
        pieces.append(new.surface)
        cursor = match.end()
    pieces.append(text[cursor:])
    return "".join(pieces), True


def _has_oracle_usc_reference_rekey(
    *,
    before_text: str,
    materialized: str,
    oracle_text: str,
    pairs: tuple[_USCReferenceRekey, ...],
) -> bool:
    """Prove an oracle-only complete U.S.C. citation rekey projection."""
    if not before_text or not materialized or not oracle_text or not pairs:
        return False
    projected = materialized
    witnessed = False
    for pair in pairs:
        if not any(
            _usc_reference_from_match(match).identity == pair.new.identity
            for match in _USC_REFERENCE_RE.finditer(oracle_text)
        ):
            continue
        before_projected, before_has_old = _replace_usc_reference(
            before_text, pair.old, pair.new
        )
        projected, materialized_has_old = _replace_usc_reference(
            projected, pair.old, pair.new
        )
        if before_has_old and materialized_has_old and before_projected != before_text:
            witnessed = True
    if not witnessed or projected == materialized:
        return False
    return _norm_editorial(projected) == _norm_editorial(oracle_text)


def _has_oracle_citation_suffix_cleanup(
    *,
    before_text: str,
    materialized: str,
    oracle_text: str,
    operations: Sequence[LegalOperation],
) -> bool:
    """Prove an OLRC-only ``United States Code`` citation suffix cleanup.

    The source witness must be a typed operation payload or text-patch
    replacement that carries the complete prose-form citation.  The exact
    citation must be absent from the before text, occur once in the materialized
    text, and leave one matching prefix in the oracle after removing only the
    suffix.  This keeps a raw phrase from becoming comparison authority and
    rejects ambiguous/repeated citations conservatively.
    """
    if not before_text or not materialized or not oracle_text:
        return False
    source_citations: list[tuple[str, str]] = []
    for operation in operations:
        payload_texts: list[str] = []
        if operation.payload is not None and operation.payload.text:
            payload_texts.append(operation.payload.text)
        if operation.text_patch is not None and operation.text_patch.replacement:
            payload_texts.append(operation.text_patch.replacement)
        for payload_text in payload_texts:
            for match in _PROSE_USC_CITATION_SUFFIX_RE.finditer(payload_text):
                pair = (
                    match.group(0).casefold(),
                    match.group("prefix").casefold(),
                )
                if pair not in source_citations:
                    source_citations.append(pair)
    if not source_citations:
        return False

    projected = materialized
    projected_any = False
    for full_folded, prefix_folded in source_citations:
        if any(
            match.group(0).casefold() == full_folded
            for match in _PROSE_USC_CITATION_SUFFIX_RE.finditer(before_text)
        ):
            continue
        materialized_matches = tuple(
            match
            for match in _PROSE_USC_CITATION_SUFFIX_RE.finditer(projected)
            if match.group(0).casefold() == full_folded
        )
        if len(materialized_matches) != 1:
            continue
        if oracle_text.casefold().count(prefix_folded) != 1:
            continue
        match = materialized_matches[0]
        replacement = match.group("prefix")
        projected = (
            projected[: match.start()]
            + replacement
            + projected[match.end() :]
        )
        projected_any = True
    if not projected_any or projected == materialized:
        return False
    return _norm_editorial(projected) == _norm_editorial(oracle_text)


def _has_oracle_subsection_heading_projection(
    *,
    before_text: str,
    materialized: str,
    oracle_text: str,
    operations: Sequence[LegalOperation],
) -> bool:
    """Prove that a typed subsection catchline is outside the oracle body.

    The payload must carry exactly one subsection child matching the operation's
    target.  When typed paragraph children are present, the first paragraph's
    source text is the body boundary.  A whole-subsection payload may instead
    carry only its own text; in that case the first bounded em dash in the
    subsection catchline supplies the body boundary.  In either form the body
    must be unique in the materialized text, absent from the before edition, and
    preceded only by the matching typed subsection prefix.  Removing that prefix
    is a comparison projection, never a replay rewrite.
    """
    if not before_text or not materialized or not oracle_text:
        return False
    for operation in operations:
        if (
            operation.action is not StructuralAction.REPLACE
            or operation.source is None
            or operation.payload is None
            or operation.target.leaf_kind() != "subsection"
        ):
            continue
        target_label = _normalized_label_key(operation.target.leaf_label())
        subsection_children = tuple(
            child
            for child in operation.payload.children
            if child.kind is IRNodeKind.SUBSECTION
            and child.label
            and _normalized_label_key(child.label) == target_label
        )
        if len(subsection_children) != 1:
            continue
        subsection = subsection_children[0]
        paragraphs = tuple(
            child
            for child in subsection.children
            if child.kind is IRNodeKind.PARAGRAPH and child.text
        )
        if paragraphs:
            body = paragraphs[0].text
            body_start = subsection.text.find(body)
        else:
            # Some source payloads own a complete subsection as one typed text
            # node without paragraph children (PL 117-58 §40221 / 42 U.S.C.
            # §15882).  Recover only the explicit catchline/body seam carried by
            # that typed node; never infer a body boundary from the raw section
            # text or from an oracle surface.
            if subsection.label is None:
                continue
            marker = f"({subsection.label})"
            marker_surface = subsection.text.lstrip().translate(
                {ord(char): None for char in _EDITORIAL_QUOTE_CHARS}
            )
            if not marker_surface.startswith(marker):
                continue
            dash = subsection.text.find("—", 0, 280)
            if dash <= 0:
                continue
            body_start = dash + 1
            while body_start < len(subsection.text) and subsection.text[body_start].isspace():
                body_start += 1
            # USLM may wrap a whole quoted subsection in editorial curly quotes;
            # those wrappers are not part of the section-body oracle.  Strip
            # only the typed quote markers for the literal witness, retaining
            # the original prefix boundary for the comparison projection.
            body = subsection.text[body_start:].translate(
                {ord(char): None for char in _EDITORIAL_QUOTE_CHARS}
            )
        if len(body) < 40 or body_start <= 0:
            continue
        source_prefix = subsection.text[:body_start]
        if body in before_text:
            continue
        hits: list[int] = []
        search_start = 0
        while True:
            hit = materialized.find(body, search_start)
            if hit < 0:
                break
            hits.append(hit)
            search_start = hit + 1
        if len(hits) != 1:
            continue
        body_position = hits[0]
        prefix_candidates = [source_prefix.strip()]
        quote_stripped = source_prefix.strip().translate(
            {ord(char): None for char in _EDITORIAL_QUOTE_CHARS}
        )
        if quote_stripped and quote_stripped not in prefix_candidates:
            prefix_candidates.append(quote_stripped)
        if subsection.label:
            marker = f"({subsection.label})"
            for candidate in tuple(prefix_candidates):
                if candidate.casefold().startswith(marker.casefold()):
                    without_marker = candidate[len(marker) :].lstrip()
                    if without_marker and without_marker not in prefix_candidates:
                        prefix_candidates.append(without_marker)
        prefix_start: int | None = None
        for candidate in prefix_candidates:
            candidate_start = body_position - len(candidate)
            if (
                candidate_start >= 0
                and _norm_editorial(
                    materialized[candidate_start:body_position]
                )
                == _norm_editorial(candidate)
            ):
                prefix_start = candidate_start
                break
        if prefix_start is None:
            continue
        projected = materialized[:prefix_start] + materialized[body_position:]
        if _norm_editorial(projected) == _norm_editorial(oracle_text):
            return True
    return False


def _has_oracle_redesignated_subsection_catchline_projection(
    *,
    before_text: str,
    materialized: str,
    oracle_text: str,
    before_section: UscSection | None,
    after_section: UscSection | None,
    operations: Sequence[LegalOperation],
) -> bool:
    """Prove an oracle-only catchline expansion on a renamed subsection.

    Some annual-edition surfaces copy a phrase from the updated section
    catchline into an existing subsection when a Public Law renumbers that
    subsection.  The source operation owns only the identity migration (and any
    separately typed body edits); it does *not* authorize adding the copied
    phrase to the legal-state text.  Admit this comparison lane only when:

    * a typed subsection ``RENUMBER`` resolves uniquely in the before source;
    * the renamed node's source catchline is present exactly once in the
      materialization;
    * the oracle inserts one bounded ``From <section-heading tail>`` phrase
      before that same catchline's em dash; and
    * removing only that typed oracle span closes the complete comparison after
      the existing editorial normalizer.

    The after-section heading is a typed annual-edition witness for the
    publisher's projection.  It is never used to create an operation or mutate
    replay text.
    """
    if not before_text or not materialized or not oracle_text:
        return False
    if before_section is None or after_section is None:
        return False
    heading = after_section.heading.strip()
    if ";" not in heading:
        return False
    heading_tail = heading.split(";", 1)[1].strip()
    if len(heading_tail) < 12:
        return False
    heading_tail_folded = heading_tail.casefold()

    for operation in operations:
        if (
            operation.action is not StructuralAction.RENUMBER
            or operation.destination is None
            or operation.source is None
            or operation.target.leaf_kind() != "subsection"
            or operation.destination.leaf_kind() != "subsection"
        ):
            continue
        resolved = _locate_subsection_text_resolved(before_section, operation.target)
        if resolved is None:
            continue
        source_text = resolved.text.lstrip()
        source_marker = f"({operation.target.leaf_label()})"
        if not source_text.startswith(source_marker):
            continue
        source_body = source_text[len(source_marker) :].lstrip()
        dash = source_body.find("—", 0, 280)
        if dash <= 0:
            continue
        source_catchline = source_body[:dash].rstrip()
        terminal_start = len(source_catchline)
        while (
            terminal_start > 0
            and source_catchline[terminal_start - 1] in ".?!:;"
        ):
            terminal_start -= 1
        if terminal_start == len(source_catchline):
            continue
        source_catchline_prefix = source_catchline[:terminal_start].rstrip()
        source_catchline_terminal = source_catchline[terminal_start:]
        destination_prefix = (
            f"({operation.destination.leaf_label()}) {source_catchline_prefix}"
        )
        prefix_folded = destination_prefix.casefold()
        materialized_folded = materialized.casefold()
        oracle_folded = oracle_text.casefold()
        if materialized_folded.count(prefix_folded) != 1:
            continue
        if oracle_folded.count(prefix_folded) != 1:
            continue
        materialized_prefix_start = materialized_folded.index(prefix_folded)
        materialized_prefix_end = materialized_prefix_start + len(destination_prefix)
        materialized_dash = materialized.find("—", materialized_prefix_end, materialized_prefix_end + 280)
        if materialized_dash < 0:
            continue
        materialized_catchline_tail = materialized[
            materialized_prefix_end:materialized_dash
        ]
        if _norm(materialized_catchline_tail) != _norm(source_catchline_terminal):
            continue
        oracle_prefix_start = oracle_folded.index(prefix_folded)
        oracle_prefix_end = oracle_prefix_start + len(destination_prefix)
        oracle_dash = oracle_text.find("—", oracle_prefix_end, oracle_prefix_end + 280)
        if oracle_dash < 0:
            continue
        oracle_catchline_tail = oracle_text[oracle_prefix_end:oracle_dash]
        terminal_folded = source_catchline_terminal.casefold()
        if not oracle_catchline_tail.casefold().endswith(terminal_folded):
            continue
        oracle_added = oracle_catchline_tail[: -len(source_catchline_terminal)]
        added_folded = oracle_added.casefold()
        if not oracle_added.strip() or f"from {heading_tail_folded}" not in added_folded:
            continue
        # The source heading phrase must be absent from the renamed materialized
        # catchline; otherwise this would merely reclassify an unrelated body
        # mismatch that happens to mention the same words.
        if heading_tail_folded in materialized_catchline_tail.casefold():
            continue
        projected = (
            oracle_text[:oracle_prefix_end]
            + materialized_catchline_tail
            + oracle_text[oracle_dash:]
        )
        if _norm_editorial(projected) != _norm_editorial(materialized):
            continue
        if _norm(materialized) == _norm(oracle_text):
            continue
        return True
    return False


def _has_oracle_typed_subsection_catchline_projection(
    *,
    before_text: str,
    materialized: str,
    oracle_text: str,
    operations: Sequence[LegalOperation],
) -> bool:
    """Prove omission of typed subsection/paragraph catchlines in the oracle.

    Compound amendatory chains can replace several subsections while the
    section-body oracle omits each source catchline (and nested paragraph
    catchlines).  The candidate spans are derived only from typed subsection
    children and their typed paragraph text.  Every selected span must be
    unique in the materialization, the complete projection must close the
    comparison, and no replay text is changed.
    """
    if not before_text or not materialized or not oracle_text:
        return False
    heading_spans: list[tuple[int, int]] = []
    typed_subsections = 0
    for operation in operations:
        if (
            operation.action is not StructuralAction.REPLACE
            or operation.source is None
            or operation.payload is None
            or operation.target.leaf_kind() != "subsection"
        ):
            continue
        target_label = _normalized_label_key(operation.target.leaf_label())
        subsection_children = tuple(
            child
            for child in operation.payload.children
            if child.kind is IRNodeKind.SUBSECTION
            and child.label
            and _normalized_label_key(child.label) == target_label
        )
        if len(subsection_children) != 1:
            continue
        subsection = subsection_children[0]
        paragraphs = tuple(
            child
            for child in subsection.children
            if child.kind is IRNodeKind.PARAGRAPH and child.text
        )
        # Keep the established one-paragraph subsection projection as its own
        # narrower family.  This rule owns the compound/nested catchline shape
        # that motivated it; a single catchline must continue through the
        # existing classifier below.
        if len(paragraphs) < 2:
            continue
        first_body = paragraphs[0].text
        first_body_start = subsection.text.find(first_body)
        if first_body_start <= 0:
            continue
        if any(paragraph.text in before_text for paragraph in paragraphs):
            # A repeated typed body is not a source-owned insertion witness:
            # without a unique after-edition body boundary, choosing one copy
            # would make the projection depend on incidental text occurrence.
            return False
        typed_subsections += 1
        subsection_label = subsection.label
        if subsection_label is None:
            return False

        def add_heading_variants(
            prefix: str,
            *,
            strip_subsection_label: bool,
            anchor_text: str,
            subsection_marker: str = subsection_label,
        ) -> bool:
            candidates: list[str] = [prefix.strip()]
            quote_stripped = prefix.strip().translate(
                {ord(char): None for char in _EDITORIAL_QUOTE_CHARS}
            )
            if quote_stripped and quote_stripped not in candidates:
                candidates.append(quote_stripped)
            if strip_subsection_label:
                for candidate in tuple(candidates):
                    marker = f"({subsection_marker})"
                    candidate_without_marker = candidate.lstrip().casefold()
                    marker_folded = marker.casefold()
                    if candidate_without_marker.startswith(marker_folded):
                        stripped = candidate.lstrip()[len(marker) :].lstrip()
                        if stripped and stripped not in candidates:
                            candidates.append(stripped)
            anchor_variants = [anchor_text]
            anchor_quote_stripped = anchor_text.translate(
                {ord(char): None for char in _EDITORIAL_QUOTE_CHARS}
            )
            if anchor_quote_stripped and anchor_quote_stripped != anchor_text:
                anchor_variants.append(anchor_quote_stripped)
            anchor_hits: set[tuple[int, int]] = set()
            for anchor in anchor_variants:
                hits = _iter_literal_matches(materialized, anchor)
                if len(hits) > 1:
                    return False
                anchor_hits.update(hits)
            if not anchor_hits:
                return False
            anchor_starts = {start for start, _end in anchor_hits}
            matches: list[tuple[int, int, int]] = []
            for candidate in candidates:
                for start, end in _iter_literal_matches(materialized, candidate):
                    if end not in anchor_starts:
                        continue
                    if not any(
                        existing_start == start and existing_end == end
                        for existing_start, existing_end, _length in matches
                    ):
                        matches.append((start, end, len(candidate)))
            if not matches:
                return False
            longest = max(length for _start, _end, length in matches)
            selected = [
                (start, end)
                for start, end, length in matches
                if length == longest
            ]
            if len(selected) != 1:
                return False
            start, end = selected[0]
            if oracle_text.casefold().count(materialized[start:end].casefold()):
                return False
            heading_spans.append((start, end))
            return True

        if not add_heading_variants(
            subsection.text[:first_body_start],
            strip_subsection_label=True,
            anchor_text=first_body,
        ):
            return False
        for paragraph in paragraphs:
            dash = paragraph.text.find("—", 0, 240)
            if dash <= 0 or not add_heading_variants(
                paragraph.text[: dash + 1],
                strip_subsection_label=False,
                anchor_text=paragraph.text[dash + 1 :],
            ):
                return False

    if typed_subsections == 0 or not heading_spans:
        return False
    if len(set(heading_spans)) != len(heading_spans):
        return False
    projected = materialized
    for start, end in sorted(heading_spans, reverse=True):
        projected = projected[:start] + projected[end:]
    return _norm_editorial(projected) == _norm_editorial(oracle_text)


def _has_oracle_retained_source_text_patch(
    *,
    before_text: str,
    materialized: str,
    oracle_text: str,
    operations: Sequence[LegalOperation],
) -> bool:
    """Prove that explicit unique source patches were retained by the oracle.

    This is deliberately narrower than a generic ``before == oracle`` check:
    each admitted operation must be a source-backed, section-scoped REPLACE with
    one unique anchor, and composing those typed patches onto the before text
    must reproduce the materialization.  The oracle is classified as stale only
    after those independent witnesses agree; replay text is never changed.
    """
    if not before_text or not materialized or not oracle_text:
        return False
    if _norm_editorial(before_text) != _norm_editorial(oracle_text):
        return False
    if _norm(before_text) == _norm(materialized):
        return False
    projected = before_text
    applied = False
    for operation in operations:
        patch = operation.text_patch
        if (
            operation.action is not StructuralAction.TEXT_PATCH
            or operation.source is None
            or patch is None
            or patch.kind is not TextPatchKindEnum.REPLACE
            or patch.replacement is None
            or patch.selector.occurrence != 0
            or patch.selector.occurrence_mode != "Auto"
            or patch.selector.end_match_text is not None
        ):
            continue
        match_text = patch.selector.match_text
        if projected.count(match_text) != 1:
            continue
        candidate = _replace_token_in_text(
            projected,
            match_text,
            patch.replacement,
            1,
        )
        if candidate == projected:
            continue
        projected = candidate
        applied = True
    return applied and _norm_editorial(projected) == _norm_editorial(materialized)


def _has_oracle_repealed_subunit_note_projection(
    *,
    before_text: str,
    materialized: str,
    oracle_text: str,
    operations: Sequence[LegalOperation],
) -> bool:
    """Prove an annual-Code repealed-subunit stub is an oracle projection.

    A typed subunit ``REPEAL`` owns removal of that subunit's enacted body.  The
    annual Code can instead retain a bracketed ``(d) Repealed. ...`` editorial
    note.  Admission is deliberately comparison-only: the target/action/source
    carrier must prove the repeal, the note label must match that typed target,
    the note must occur exactly once, and removing only the note must reproduce
    the source-faithful materialization.  Raw note text therefore explains the
    oracle surface but cannot authorize replay or widen a target.
    """
    if not before_text or not materialized or not oracle_text:
        return False

    repeal_operations = tuple(
        operation
        for operation in operations
        if (
            operation.action is StructuralAction.REPEAL
            and operation.source is not None
            and operation.target.path
            and operation.target.path[-1][0]
            in {"subsection", "paragraph", "subparagraph", "clause"}
        )
    )
    # A single source-owned subunit repeal must account for the note.  Multiple
    # repeals in one composed row are ambiguous at the comparison waist and stay
    # on the ordinary residual lane rather than letting a matching label choose.
    if len(repeal_operations) != 1:
        return False

    target_labels: set[str] = set()
    value = repeal_operations[0].target.path[-1][1]
    if value:
        target_labels.add(value)
    if not target_labels:
        return False

    matches = tuple(
        match
        for match in _ORACLE_REPEALED_SUBUNIT_NOTE_RE.finditer(oracle_text)
        if match.group("label") in target_labels
    )
    if len(matches) != 1:
        return False
    match = matches[0]
    projected = oracle_text[: match.start()] + oracle_text[match.end() :]
    return projected != oracle_text and _norm_editorial(projected) == _norm_editorial(
        materialized
    )


def _has_oracle_case_projection_after_source_patch(
    *,
    materialized: str,
    oracle_text: str,
    operations: Sequence[LegalOperation],
) -> bool:
    """Prove a case-only annual-Code projection for a typed heading/body edit."""
    if not materialized or not oracle_text:
        return False
    materialized_norm = _norm_editorial(materialized)
    oracle_norm = _norm_editorial(oracle_text)
    if materialized_norm == oracle_norm or materialized_norm.casefold() != oracle_norm.casefold():
        return False
    return any(
        operation.action is StructuralAction.TEXT_PATCH
        and operation.source is not None
        and operation.text_patch is not None
        and RULE_PARAGRAPH_BODY_ANCHOR_OCCURRENCE in operation.provenance_tags
        for operation in operations
    )


def _has_oracle_punctuation_after_source_patch(
    *,
    before_text: str,
    materialized: str,
    oracle_text: str,
    operations: Sequence[LegalOperation],
) -> bool:
    """Prove a one-character oracle punctuation projection at a source boundary.

    The source-faithful materialization may carry one comma/period that the OLRC
    projection omits, or the projection may add that one punctuation character
    after the typed replacement.  Either direction is admitted only when removing
    exactly that adjacent character makes the two surfaces agree; punctuation
    elsewhere remains an ordinary replay mismatch.
    """
    if not before_text or not materialized or not oracle_text:
        return False
    if _norm_editorial(materialized) == _norm_editorial(oracle_text):
        return False
    for operation in operations:
        patch = operation.text_patch
        if (
            operation.action is not StructuralAction.TEXT_PATCH
            or operation.source is None
            or patch is None
            or patch.kind is not TextPatchKindEnum.REPLACE
            or patch.replacement is None
            or patch.selector.occurrence != 0
            or patch.selector.occurrence_mode != "Auto"
            or patch.selector.end_match_text is not None
        ):
            continue
        match_text = patch.selector.match_text
        replacement = patch.replacement
        if before_text.count(match_text) != 1 or materialized.count(replacement) != 1:
            continue
        replacement_start = materialized.find(replacement)
        if replacement_start < 0:
            continue
        comma_position = replacement_start + len(replacement)
        materialized_punctuation = materialized[comma_position : comma_position + 1]
        if materialized_punctuation in {",", "."}:
            projected = (
                materialized[:comma_position]
                + materialized[comma_position + 1 :]
            )
            if _norm_editorial(projected) == _norm_editorial(oracle_text):
                return True
        oracle_start = oracle_text.find(replacement)
        if oracle_start < 0:
            continue
        oracle_position = oracle_start + len(replacement)
        oracle_punctuation = oracle_text[oracle_position : oracle_position + 1]
        if oracle_punctuation not in {",", "."}:
            continue
        projected = (
            oracle_text[:oracle_position] + oracle_text[oracle_position + 1 :]
        )
        if _norm_editorial(projected) == _norm_editorial(materialized):
            return True
    return False


def _has_oracle_boundary_space_after_source_patch(
    *,
    before_text: str,
    materialized: str,
    oracle_text: str,
    operations: Sequence[LegalOperation],
) -> bool:
    """Prove one OLRC courtesy space at a source replacement boundary.

    The source patch is the authority for the replacement operands; this helper
    only explains a comparison residual.  It admits exactly one projection shape:
    a unique replacement whose source match begins with punctuation + whitespace,
    whose materialized replacement now touches a preceding word, and whose one-space
    insertion makes the complete materialized/oracle comparison agree.  A missing
    space elsewhere, an ambiguous replacement, or any second text difference stays
    a normal replay residual.
    """
    if not before_text or not materialized or not oracle_text:
        return False
    if _norm_editorial(materialized) == _norm_editorial(oracle_text):
        return False
    for operation in operations:
        patch = operation.text_patch
        if (
            operation.action is not StructuralAction.TEXT_PATCH
            or operation.source is None
            or patch is None
            or patch.kind is not TextPatchKindEnum.REPLACE
            or patch.replacement is None
            or patch.selector.occurrence != 0
            or patch.selector.occurrence_mode != "Auto"
            or patch.selector.end_match_text is not None
        ):
            continue
        match_text = patch.selector.match_text
        replacement = patch.replacement
        if (
            before_text.count(match_text) < 1
            or len(match_text) < 2
            or match_text[0] not in ",;:"
            or not match_text[1].isspace()
            or not replacement
            or replacement[0].isspace()
        ):
            continue
        matching_projections = 0
        search_start = 0
        while True:
            replacement_start = materialized.find(replacement, search_start)
            if replacement_start < 0:
                break
            search_start = replacement_start + 1
            if replacement_start <= 0 or not materialized[replacement_start - 1].isalnum():
                continue
            projected = (
                materialized[:replacement_start]
                + " "
                + materialized[replacement_start:]
            )
            if _norm_editorial(projected) == _norm_editorial(oracle_text):
                matching_projections += 1
        if matching_projections == 1:
            return True
    return False


def _has_oracle_enacted_date_expansion_after_source_patch(
    *,
    before_text: str,
    materialized: str,
    oracle_text: str,
    operations: Sequence[LegalOperation],
) -> bool:
    """Prove an OLRC calendar-date expansion at a source patch boundary.

    A source-backed replacement that names a future enactment date may be
    rendered by the OLRC as the concrete enacted date.  Admit exactly one
    replacement whose typed ``OperationSource.enacted`` date formats to an
    oracle replacement and whose one-for-one projection closes the complete
    comparison gap.  Ambiguous occurrences, an unparseable source date, or any
    second text difference stays a normal replay residual.
    """
    if not before_text or not materialized or not oracle_text:
        return False
    if _norm_editorial(materialized) == _norm_editorial(oracle_text):
        return False
    for operation in operations:
        patch = operation.text_patch
        source = operation.source
        if (
            operation.action is not StructuralAction.TEXT_PATCH
            or source is None
            or patch is None
            or patch.kind is not TextPatchKindEnum.REPLACE
            or patch.replacement is None
            or patch.selector.occurrence != 0
            or patch.selector.occurrence_mode != "Auto"
            or patch.selector.end_match_text is not None
            or "date of the enactment" not in patch.replacement.casefold()
        ):
            continue
        try:
            enacted = date.fromisoformat(source.enacted)
        except ValueError:
            continue
        match_text = patch.selector.match_text
        replacement = patch.replacement
        if before_text.count(match_text) != 1:
            continue
        date_phrase_start = replacement.casefold().find("the date of the enactment")
        if date_phrase_start < 0:
            continue
        oracle_date = f"{enacted.strftime('%B')} {enacted.day}, {enacted.year}"
        oracle_replacement = replacement[:date_phrase_start] + oracle_date
        if oracle_text.count(oracle_replacement) != 1:
            continue
        matching_projections = 0
        search_start = 0
        while True:
            replacement_start = materialized.find(replacement, search_start)
            if replacement_start < 0:
                break
            search_start = replacement_start + 1
            projected = (
                materialized[:replacement_start]
                + oracle_replacement
                + materialized[replacement_start + len(replacement) :]
            )
            if _norm_editorial(projected) == _norm_editorial(oracle_text):
                matching_projections += 1
        if matching_projections == 1:
            return True
    return False


def _cross_reference_rekey_pairs(
    operations: Iterable[LegalOperation],
) -> tuple[tuple[str, str], ...]:
    """Collect exact source-witnessed ``section N`` -> ``section M`` rekeys.

    Only a typed text-patch selector/replacement whose COMPLETE operands are one
    section reference is admitted.  A broad payload containing references is not a
    mapping witness and stays out of this comparison projection.  The source
    operation is intentionally not restricted to the scored title: codification
    rekeys are often declared in one title and projected by OLRC into references
    in another title in the same Public Law window.  The complete-text proof in
    :func:`_has_oracle_cross_reference_rekey` remains the authority for admitting
    the comparison classification; this helper only collects typed candidates.
    """
    pairs: list[tuple[str, str]] = []
    for operation in operations:
        if operation.action is not StructuralAction.TEXT_PATCH:
            continue
        if operation.source is None:
            continue
        patch = operation.text_patch
        if (
            patch is None
            or patch.kind is not TextPatchKindEnum.REPLACE
            or patch.replacement is None
        ):
            continue
        old_match = _SECTION_REFERENCE_REKEY_RE.fullmatch(
            patch.selector.match_text.strip()
        )
        new_match = _SECTION_REFERENCE_REKEY_RE.fullmatch(patch.replacement.strip())
        if old_match is None or new_match is None:
            continue
        old_ref = old_match.group(0)
        new_ref = new_match.group(0)
        if old_ref.casefold() == new_ref.casefold():
            continue
        pair = (old_ref, new_ref)
        if pair not in pairs:
            pairs.append(pair)
    return tuple(pairs)


def _has_oracle_act_section_reference_rekey(
    *,
    before_text: str,
    materialized: str,
    oracle_text: str,
    operations: Sequence[LegalOperation],
    mappings: Sequence[USActSectionReferenceMapping],
) -> bool:
    """Prove an OLRC projection of a typed Act-relative section mapping.

    The source mapping comes from an amendatory chapeau and its own USC ref;
    the operation payload/replacement is a second typed witness that the mapped
    Act label was actually introduced in this section.  The materialization is
    never changed.  A candidate is admitted only when the exact one-reference
    projection closes the complete oracle comparison and the old reference was
    absent from the before edition.
    """
    if not before_text or not materialized or not oracle_text or not mappings:
        return False
    matching_projections = 0
    source_statute_ids = {
        operation.source.statute_id
        for operation in operations
        if operation.source is not None
    }
    for mapping in mappings:
        if mapping.source_statute_id not in source_statute_ids:
            continue
        target_section = mapping.target.path[-1][1]
        for operation in operations:
            source = operation.source
            if source is None or source.statute_id != mapping.source_statute_id:
                continue
            source_payloads: list[str] = []
            if operation.payload is not None and operation.payload.text:
                source_payloads.append(operation.payload.text)
            if (
                operation.text_patch is not None
                and operation.text_patch.replacement
                and operation.text_patch.replacement not in source_payloads
            ):
                source_payloads.append(operation.text_patch.replacement)
            for source_payload in source_payloads:
                for source_match in _act_section_reference_surface_matches(
                    source_payload
                ):
                    if (
                        source_match.section.casefold()
                        != mapping.act_section.casefold()
                    ):
                        continue
                    old_ref = source_match.surface
                    segments = source_match.segments
                    new_ref = f"section {target_section}{segments} of this title"
                    before_matches = tuple(
                        match
                        for match in _act_section_reference_surface_matches(before_text)
                        if match.surface.casefold() == old_ref.casefold()
                    )
                    if before_matches:
                        continue
                    materialized_matches = tuple(
                        match
                        for match in _act_section_reference_surface_matches(materialized)
                        if match.surface.casefold() == old_ref.casefold()
                    )
                    if len(materialized_matches) != 1:
                        continue
                    if oracle_text.casefold().count(new_ref.casefold()) != 1:
                        continue
                    match = materialized_matches[0]
                    projected = (
                        materialized[: match.start]
                        + new_ref
                        + materialized[match.end :]
                    )
                    if _norm_editorial(projected) == _norm_editorial(oracle_text):
                        matching_projections += 1
    return matching_projections == 1


def _has_oracle_act_section_reference_typo(
    *,
    before_text: str,
    materialized: str,
    oracle_text: str,
    operations: Sequence[LegalOperation],
    mappings: Sequence[USActSectionReferenceMapping],
) -> bool:
    """Prove a one-character OLRC typo against a typed Act-section mapping.

    This classifier is deliberately separate from the exact Act-reference
    rekey rule.  The source payload owns the complete old citation, the source
    chapeau mapping owns the expected USC label, and the after-edition owns one
    unique ``of this title`` candidate whose normalized label differs by one
    character.  Only an exact full-text projection may classify the residual;
    this helper never changes replay state.
    """
    if not before_text or not materialized or not oracle_text or not mappings:
        return False
    matching_projections = 0
    source_statute_ids = {
        operation.source.statute_id
        for operation in operations
        if operation.source is not None
    }
    for mapping in mappings:
        if mapping.source_statute_id not in source_statute_ids:
            continue
        expected_section = mapping.target.path[-1][1]
        for operation in operations:
            source = operation.source
            if source is None or source.statute_id != mapping.source_statute_id:
                continue
            source_payloads: list[str] = []
            if operation.payload is not None and operation.payload.text:
                source_payloads.append(operation.payload.text)
            if (
                operation.text_patch is not None
                and operation.text_patch.replacement
                and operation.text_patch.replacement not in source_payloads
            ):
                source_payloads.append(operation.text_patch.replacement)
            for source_payload in source_payloads:
                for source_match in _act_section_reference_surface_matches(
                    source_payload
                ):
                    if (
                        source_match.section.casefold()
                        != mapping.act_section.casefold()
                    ):
                        continue
                    old_ref = _source_section_reference_surface(
                        source_payload, source_match
                    )
                    # The typo family owns an Act-relative citation surface;
                    # an already-codified ``section N(...)`` operand belongs to
                    # the exact rekey family and must not be widened here.
                    if old_ref.casefold() == source_match.surface.casefold():
                        continue
                    before_matches = tuple(
                        match
                        for match in _act_section_reference_surface_matches(before_text)
                        if _source_section_reference_surface(
                            before_text, match
                        ).casefold()
                        == old_ref.casefold()
                    )
                    if before_matches:
                        continue
                    materialized_matches = tuple(
                        match
                        for match in _act_section_reference_surface_matches(materialized)
                        if _source_section_reference_surface(
                            materialized, match
                        ).casefold()
                        == old_ref.casefold()
                    )
                    if len(materialized_matches) != 1:
                        continue
                    candidates: list[
                        tuple[_ActSectionReferenceSurfaceMatch, str]
                    ] = []
                    for oracle_match in _act_section_reference_surface_matches(
                        oracle_text
                    ):
                        if oracle_match.segments != source_match.segments:
                            continue
                        oracle_ref = _oracle_section_reference_surface(
                            oracle_text, oracle_match
                        )
                        if oracle_ref.casefold() == oracle_match.surface.casefold():
                            continue
                        if not _one_character_act_section_label_substitution(
                            expected_section, oracle_match.section
                        ):
                            continue
                        candidates.append((oracle_match, oracle_ref))
                    if len(candidates) != 1:
                        continue
                    materialized_match = materialized_matches[0]
                    materialized_end = materialized_match.start + len(old_ref)
                    _oracle_match, new_ref = candidates[0]
                    projected = (
                        materialized[: materialized_match.start]
                        + new_ref
                        + materialized[materialized_end:]
                    )
                    if _norm_editorial(projected) == _norm_editorial(oracle_text):
                        matching_projections += 1
    return matching_projections == 1


def _has_oracle_act_section_insert_catchline_rekey(
    *,
    before_text: str,
    materialized: str,
    oracle_text: str,
    operations: Sequence[LegalOperation],
    mappings: Sequence[USActSectionReferenceMapping],
) -> bool:
    """Prove a typed INSERT's Act-reference rekey plus omitted catchline.

    PL 118-31 §7310(a) is the motivating shape: the inserted subsection ``(d)``
    is source-owned, but the OLRC section body starts at its first sentence and
    rekeys the Act-relative ``section 103K`` to ``section 3034b``.  Both changes
    must be witnessed by the typed payload/mapping, and one composed projection
    must close the complete comparison before the residual is admitted.
    """
    if not before_text or not materialized or not oracle_text or not mappings:
        return False
    matching_projections = 0
    source_statute_ids = {
        operation.source.statute_id
        for operation in operations
        if operation.source is not None
    }
    for operation in operations:
        if (
            operation.action is not StructuralAction.INSERT
            or operation.source is None
            or operation.payload is None
            or operation.target.leaf_kind() != "section"
        ):
            continue
        subsection_children = tuple(
            child
            for child in operation.payload.children
            if child.kind is IRNodeKind.SUBSECTION and child.label and child.text
        )
        if len(subsection_children) != 1:
            continue
        subsection = subsection_children[0]
        child_text = subsection.text.strip()
        marker = f"({subsection.label})"
        marker_start = child_text.find(marker)
        if marker_start < 0:
            continue
        dash_start = child_text.find("—", marker_start + len(marker), marker_start + 320)
        if dash_start < 0:
            continue
        source_prefix = child_text[marker_start : dash_start + 1]
        body = child_text[dash_start + 1 :].lstrip(" \t\r\n\"“‘")
        if len(body) < 40 or _norm_editorial(body) in _norm_editorial(before_text):
            continue
        body_variants = tuple(
            variant
            for variant in dict.fromkeys(
                (
                    body,
                    body.rstrip("\"“”‘’' "),
                    body[:160],
                    body[:160].rstrip("\"“”‘’' "),
                )
            )
            if variant
        )
        body_hits: list[tuple[int, str]] = []
        for variant in body_variants:
            search_start = 0
            while True:
                hit = materialized.find(variant, search_start)
                if hit < 0:
                    break
                body_hits.append((hit, variant))
                search_start = hit + 1
        if not body_hits:
            continue
        distinct_hits = {hit for hit, _variant in body_hits}
        if len(distinct_hits) != 1:
            continue
        body_start = next(iter(distinct_hits))
        marker_start_materialized = materialized.rfind(marker, 0, body_start)
        if marker_start_materialized < 0:
            continue
        catchline = materialized[marker_start_materialized:body_start]
        if _norm_editorial(catchline) != _norm_editorial(source_prefix):
            continue
        projected_without_catchline = (
            materialized[:marker_start_materialized] + materialized[body_start:]
        )
        for mapping in mappings:
            if mapping.source_statute_id not in source_statute_ids:
                continue
            if mapping.source_statute_id != operation.source.statute_id:
                continue
            target_section = mapping.target.path[-1][1]
            for source_match in _act_section_reference_surface_matches(
                operation.payload.text
            ):
                if source_match.section.casefold() != mapping.act_section.casefold():
                    continue
                old_ref = source_match.surface
                new_ref = f"section {target_section}{source_match.segments} of this title"
                if any(
                    match.surface.casefold() == old_ref.casefold()
                    for match in _act_section_reference_surface_matches(before_text)
                ):
                    continue
                materialized_matches = tuple(
                    match
                    for match in _act_section_reference_surface_matches(
                        projected_without_catchline
                    )
                    if match.surface.casefold() == old_ref.casefold()
                )
                if len(materialized_matches) != 1:
                    continue
                if oracle_text.casefold().count(new_ref.casefold()) != 1:
                    continue
                match = materialized_matches[0]
                projected = (
                    projected_without_catchline[: match.start]
                    + new_ref
                    + projected_without_catchline[match.end :]
                )
                if _norm_editorial(projected) == _norm_editorial(oracle_text):
                    matching_projections += 1
    return matching_projections == 1


def _replace_case_insensitive_section_reference(
    text: str,
    old: str,
    new: str,
) -> tuple[str, bool]:
    """Replace exact section-reference tokens without per-row regex compilation.

    Matching through the shared bounded recognizer prevents ``section 2432`` from
    being treated as a prefix of ``section 2432a``.  Only case differences are
    tolerated; the source witness and projection must otherwise carry the same
    reference surface.
    """
    old_folded = old.casefold()
    matches = [
        match
        for match in _SECTION_REFERENCE_REKEY_RE.finditer(text)
        if match.group(0).casefold() == old_folded
    ]
    if not matches:
        return text, False
    pieces: list[str] = []
    cursor = 0
    for match in matches:
        pieces.append(text[cursor : match.start()])
        pieces.append(new)
        cursor = match.end()
    pieces.append(text[cursor:])
    return "".join(pieces), True


def _has_oracle_cross_reference_rekey(
    *,
    before_text: str,
    materialized: str,
    oracle_text: str,
    pairs: tuple[tuple[str, str], ...],
) -> bool:
    """True when a live source mapping explains an oracle-only reference rekey."""
    if not before_text or not materialized or not oracle_text or not pairs:
        return False
    projected = materialized
    witnessed = False
    for old_ref, new_ref in pairs:
        if new_ref.casefold() not in oracle_text.casefold():
            continue
        before_projected, before_has_old = _replace_case_insensitive_section_reference(
            before_text, old_ref, new_ref
        )
        projected, materialized_has_old = _replace_case_insensitive_section_reference(
            projected, old_ref, new_ref
        )
        if before_has_old and materialized_has_old and before_projected != before_text:
            witnessed = True
    if not witnessed or projected == materialized:
        return False
    return _norm_editorial(projected) == _norm_editorial(oracle_text)


def _has_olrc_grammar_cleanup(
    materialized: str,
    oracle_text: str,
    before_text: str,
) -> bool:
    """True when the residual is only OLRC's retained-verb grammar cleanup.

    Classification-only. The dry-run materialization remains the source-faithful
    text produced by enacted operations; this predicate only prevents the oracle's
    grammatical cleanup from being billed as a replay bug.
    """
    stale = "issued a certificate correcting such error"
    cleaned = "issue a certificate correcting such error"
    if stale not in before_text or stale not in materialized or cleaned not in oracle_text:
        return False
    if _norm(materialized) == _norm(oracle_text):
        return False
    return _norm_olrc_grammar_cleanup(materialized) == _norm_olrc_grammar_cleanup(
        oracle_text
    )


def _has_oracle_retained_title_scope_strike(
    *,
    op_id: str,
    section: str,
    match_text: str,
    materialized: str,
    oracle_text: str,
) -> bool:
    """True when the oracle retained text a proven title-scope strike removed.

    Classification-only. The dry-run has already applied a section-fanned
    title-wide each-place op (``...@s<section>``) whose match text is present in
    ``row_match``. This predicate only asks whether deleting that exact phrase
    from the oracle explains LawVM's materialized text after ordinary editorial
    quote/spacing projection.
    """
    phrase = "of this title"
    if phrase not in match_text:
        return False
    if f"@s{section}" not in op_id:
        return False
    if phrase in materialized or phrase not in oracle_text:
        return False
    return _norm_editorial(materialized) == _norm_editorial(
        oracle_text.replace(phrase, "")
    )


def _is_subsection_target(address: LegalAddress) -> bool:
    """True when the op target is deeper than ``section`` (paragraph/clause/...).

    A REPLACE/INSERT whose payload is a sub-section body cannot be faithfully
    materialized at the section-text surface (it would substitute the whole section
    with a fragment). Such ops are typed-refused, not wrong-materialized.
    """
    seen_section = False
    for kind, _label in address.path:
        if kind == "section":
            seen_section = True
            continue
        if seen_section and kind not in ("title",):
            return True
    return False


def _subsection_segments(address: LegalAddress) -> tuple[tuple[str, str], ...]:
    """The sub-section segments of an address (everything below ``section``)."""
    out: list[tuple[str, str]] = []
    seen_section = False
    for kind, label in address.path:
        if kind == "section":
            seen_section = True
            continue
        if seen_section and kind != "title":
            out.append((kind, label))
    return tuple(out)


def _normalized_subsection_segments(
    segments: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, str], ...]:
    """Return the canonical identity path for sub-section segments.

    USC structural marker spelling is presentation-level: the source tree may
    preserve ``(J)`` while the typed lowerer carries ``subparagraph:j``.  The
    shared label algebra's normalizer is deliberately used here so identity
    comparisons have the same case/punctuation contract as core tree lookups.
    Kind remains part of the identity; a paragraph and a subparagraph with the
    same label never collide.
    """
    return tuple((kind, _normalized_label_key(label)) for kind, label in segments)


def _subsection_segments_equal(
    left: tuple[tuple[str, str], ...], right: tuple[tuple[str, str], ...]
) -> bool:
    return _normalized_subsection_segments(left) == _normalized_subsection_segments(
        right
    )


def _ordered_intervening_subsection_path_matches(
    source_segments: tuple[tuple[str, str], ...],
    target_segments: tuple[tuple[str, str], ...],
) -> bool:
    """Whether ``target_segments`` survives in order inside a source path.

    The source-only container recovery may admit extra structural levels, but it
    must not turn an unordered set of labels into a legal path.  The cited first
    and last segments remain the explicit scope boundary; any cited intermediate
    segments must occur as an ordered subsequence between them.
    """
    if len(source_segments) <= len(target_segments):
        return False
    if not _subsection_segments_equal(source_segments[:1], target_segments[:1]):
        return False
    if not _subsection_segments_equal(source_segments[-1:], target_segments[-1:]):
        return False
    source_cursor = 1
    source_end = len(source_segments) - 1
    for target_segment in target_segments[1:-1]:
        while source_cursor < source_end and not _subsection_segments_equal(
            (source_segments[source_cursor],), (target_segment,)
        ):
            source_cursor += 1
        if source_cursor >= source_end:
            return False
        source_cursor += 1
    return True


def _subsection_segments_prefix(
    value: tuple[tuple[str, str], ...],
    prefix: tuple[tuple[str, str], ...],
) -> bool:
    return len(value) >= len(prefix) and _subsection_segments_equal(
        value[: len(prefix)], prefix
    )


def _address_path_prefix(
    value: tuple[tuple[str, str], ...],
    prefix: tuple[tuple[str, str], ...],
) -> bool:
    """Compare a full LegalAddress path by kind plus normalized labels."""
    return len(value) >= len(prefix) and all(
        value_kind == prefix_kind
        and _normalized_label_key(value_label)
        == _normalized_label_key(prefix_label)
        for (value_kind, value_label), (prefix_kind, prefix_label) in zip(
            value[: len(prefix)], prefix, strict=True
        )
    )


def _node_override_key(
    node_overrides: NodeOverrides,
    segments: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, str], ...] | None:
    """Resolve one live node override by exact or unique normalized identity.

    Exact keys retain precedence.  A case-normalized lookup is admitted only for
    one candidate; duplicate normalized keys remain unresolved rather than
    selecting whichever dictionary entry happened to be visited first.
    """
    if segments in node_overrides:
        return segments
    candidates = tuple(
        key
        for key in node_overrides
        if _subsection_segments_equal(key, segments)
    )
    return candidates[0] if len(candidates) == 1 else None


def _source_tree_resolution_state(
    section: UscSection, address: LegalAddress
) -> tuple[bool, bool, bool]:
    """Returns ``(target_level_absent, target_ancestor_absent, parse_ambiguous)``.

    ``target_level_absent`` is true when the section exposes no node at the
    target's deepest structural level at all.  ``target_ancestor_absent`` is
    true when the target level occurs somewhere in the section, but no node has
    the target's ancestor sequence (e.g. an amendment targets ``paragraph:1`` of
    a ``subsection:b`` that is not rendered).  ``parse_ambiguous`` is true when
    the section's source-tree split emitted ambiguity findings, so locating a
    specific target node is unsafe even if the levels look present.
    """
    target_segments = _subsection_segments(address)
    if not target_segments:
        return False, False, False
    target_level = target_segments[-1][0]
    nodes, findings = split_statutory_subsections(section)
    rendered_node_segment_sets = {
        _normalized_subsection_segments(_subsection_segments(node.address))
        for node in nodes
    }
    # A publisher-owned heading path is a typed source-tree level even when the
    # flat splitter could not emit a standalone node for that indentation shape
    # (for example a subsection heading followed only by paragraph-depth bodies).
    # Count it for source-footing diagnostics, but do not use it to authorize a
    # mutation; resolution still requires the contiguous-span witness above.
    source_parent_segment_sets = {
        _normalized_subsection_segments(paragraph.source_parent_path)
        for paragraph in section.paragraphs
        if paragraph.source_parent_path
    }
    # ``source_parent_path`` is typed evidence for a publisher-owned span, not a
    # rendered structural node.  Keep it available for level-presence accounting,
    # but do not let an omitted parent masquerade as an executable ancestor: a
    # target below that path remains a source-footing gap.  This distinction is
    # what keeps markerless/hanging-indent sections (for example 7:3222a) from
    # being billed as generic parser ambiguity.
    normalized_target_segments = _normalized_subsection_segments(target_segments)
    has_target_level = any(
        _subsection_segments(node.address)[-1][0] == target_level
        for node in nodes
    ) or any(
        source_path[-1][0] == target_level
        for source_path in source_parent_segment_sets
        if source_path
    )
    # A missing ancestor prefix is diagnosed before a missing node: even if the
    # target level exists elsewhere, the specific address anchor is absent.
    target_ancestor_absent = False
    for i in range(1, len(target_segments)):
        prefix = normalized_target_segments[:i]
        if prefix not in rendered_node_segment_sets:
            target_ancestor_absent = True
            break
    parse_ambiguous = any(
        f.get("rule_id") == _SUBSECTION_PARSE_AMBIGUOUS for f in findings
    )
    return (
        not has_target_level,
        target_ancestor_absent,
        parse_ambiguous,
    )


def _source_tree_gap_rule_for_address(
    section: UscSection, address: LegalAddress
) -> str | None:
    """Return a dedicated source-footing-gap rule id if the section's source tree
    cannot cleanly locate ``address``, otherwise ``None``.
    """
    level_absent, ancestor_absent, parse_ambiguous = _source_tree_resolution_state(
        section, address
    )
    if level_absent:
        return US_DRY_RUN_RESIDUAL_TARGET_LEVEL_ABSENT_IN_SOURCE_TREE_RULE_ID
    if ancestor_absent:
        return US_DRY_RUN_RESIDUAL_TARGET_ANCESTOR_ABSENT_IN_SOURCE_TREE_RULE_ID
    if parse_ambiguous:
        return US_DRY_RUN_RESIDUAL_SOURCE_TREE_PARSE_AMBIGUOUS_RULE_ID
    return None


# Conservative pattern for a structural clause introduced by a redesignation payload
# whose quotedContent was truncated by the USLM converter: a lowercase clause label
# directly after an em-dash/colon introducer, followed by a very short body (1-3
# words).  The oracle may show the same words plus a longer completing phrase.
_SOURCE_TRUNCATED_CLAUSE_RE = re.compile(
    r"(?P<intro>[—–:])\s*\((?P<label>[a-z]+)\)\s*(?P<body>(?:[^\s()]+\s*){1,3})"
)
_STATUTORY_BODY_UNIT_RE = compile_classifier_regex(r"^\s*\([A-Za-z0-9]+(?:[)\.])", classifier_id="us_federal.dry_run.module.3143", enable_prefilter=True)
_SOURCE_BODY_MARKER_RE = compile_classifier_regex(r"[\"“]\s*\([A-Za-z0-9]+(?:[)\.])", classifier_id="us_federal.dry_run.module.3144", enable_prefilter=True)
_HEADINGLESS_SUBSECTION_PAYLOAD_RE = re.compile(
    r"^\s*(?P<parent>\([A-Za-z0-9]+\))\s*"
    r"(?P<child>\([A-Za-z0-9]+\))\s+(?P<body>.+)$",
    re.DOTALL,
)


def _has_source_truncated_clause_payload(materialized: str, oracle: str) -> bool:
    """Detect a clause body the source XML truncated during lowering.

    Some USLM redesignations wrap a new clause in quotedContent that ends after a
    bare noun phrase.  The oracle after-edition supplies the full clause body.  The
    materialization is source-faithful; the gap belongs to the source/oracle surface,
    so the residual should be oracle_suspect, not lawvm_wrong.

    This test is intentionally narrow: the clause must be introduced by a structural
    dash/colon, the materialized body must be a short prefix of the oracle body, and
    the oracle body must continue with substantial additional text.  It never
    modifies either text; it only guides classification.
    """
    for m in _SOURCE_TRUNCATED_CLAUSE_RE.finditer(materialized):
        label = m.group("label")
        body = m.group("body").strip()
        if not body or body.rstrip().endswith((".", ";")):
            continue
        # The oracle must have the same label and its body must start with the same
        # words and continue significantly.
        pattern = rf"[—–:]\s*\({re.escape(label)}\)\s*"
        for om in re.finditer(pattern, oracle):
            rest = oracle[om.end():]
            # Compare case-insensitively and quote-insensitively for the prefix.
            prefix_match = (
                rest.lower().startswith(body.lower())
                or _norm(body).lower() == _norm(rest[: len(body)]).lower()
            )
            if prefix_match:
                tail = rest[len(body):]
                # Require substantial oracle continuation that looks like completed
                # clause text, not just conjunctions or punctuation.
                trimmed_tail = tail.lstrip(" \t\n\r\u201c\u201d\"'")
                if len(trimmed_tail) >= 30 and not trimmed_tail[:8].lower().startswith(
                    ("and", "or")
                ):
                    return True
    return False


def _has_source_truncated_section_insert_payload(
    *,
    before_text: str,
    materialized: str,
    oracle: str,
    operations: Sequence[LegalOperation],
) -> bool:
    """Detect a typed whole-section INSERT whose source ends at its catchline.

    A small number of USLM amendments introduce a new USC section but the source
    clause carries only the section catchline: the typed payload has no structural
    child and the source witness ends after ``§ <num>. <heading>``.  When the
    after-edition has a substantial statutory body, that mismatch belongs to the
    source/oracle surface.  This is deliberately an evidence-only classifier: it
    does not synthesize the missing body or grant replay authority.

    The operation and raw-source witnesses are required so an oracle body cannot,
    by itself, turn an ordinary failed INSERT into an ``oracle_suspect`` residual.
    Requiring exactly one active section INSERT and an empty before body keeps the
    rule conservative around compound same-window compositions.
    """
    if before_text.strip() or len(operations) != 1:
        return False
    operation = operations[0]
    if operation.action is not StructuralAction.INSERT:
        return False
    target_path = operation.target.path
    if (
        len(target_path) != 2
        or target_path[0][0] != "title"
        or target_path[1][0] != "section"
    ):
        return False
    payload = operation.payload
    if payload is None or not payload.text:
        return False
    if _SOURCE_BODY_MARKER_RE.search(payload.text) is not None:
        return False
    # The source-owned section parser may retain the catchline in one typed
    # SECTION child even when that child has no statutory descendants.  Admit
    # that shape only as the same catchline-only witness: one exact child,
    # empty descendants, and no body marker in the child text.  A rich typed
    # subtree stays outside this residual classifier; its missing material is
    # then a replay/composition question rather than an oracle-surface gap.
    typed_child: IRNode | None = None
    if payload.children:
        if len(payload.children) != 1:
            return False
        candidate = payload.children[0]
        if (
            candidate.kind is not IRNodeKind.SECTION
            or not candidate.label
            or candidate.children
            or _SOURCE_BODY_MARKER_RE.search(candidate.text) is not None
        ):
            return False
        typed_child = candidate
        payload_section = _typed_payload_section_number(payload)
    else:
        payload_section = _insert_payload_catchline_section_number(payload.text)
    if payload_section is None or not US_LABEL_ALGEBRA.collides(
        US_LABEL_ALGEBRA.parse(payload_section),
        (US_LABEL_ALGEBRA.parse(target_path[1][1]),),
    ):
        return False
    # The materialized section must still be the catchline-only payload.  A
    # later body-bearing operation would make this rule inapplicable rather than
    # laundering that composition failure into a source residual.
    if len(materialized.strip()) > len(payload.text.strip()) + 16:
        return False
    if _STATUTORY_BODY_UNIT_RE.match(materialized) is not None:
        return False
    source = operation.source
    if source is None or not source.raw_text:
        return False
    source_witnesses = (payload.text, typed_child.text) if typed_child is not None else (payload.text,)
    source_match = next(
        (
            (candidate, source.raw_text.find(candidate))
            for candidate in source_witnesses
            if candidate and source.raw_text.find(candidate) >= 0
        ),
        None,
    )
    if source_match is None:
        return False
    matched_text, payload_start = source_match
    source_tail = source.raw_text[payload_start + len(matched_text) :]
    if _SOURCE_BODY_MARKER_RE.search(source_tail) is not None:
        return False
    # A body-shaped oracle with enough continuation is required; a short heading
    # or formatting-only difference is not a source-truncated section payload.
    return (
        len(oracle.strip()) >= 128
        and _STATUTORY_BODY_UNIT_RE.match(oracle) is not None
    )


def _has_source_truncated_headingless_subsection_payload(
    *,
    materialized: str,
    oracle: str,
    operations: Sequence[LegalOperation],
) -> bool:
    """Detect a source-owned subsection replacement that omits its catchline.

    A source ``amended to read as follows`` payload can begin with the parent
    marker immediately followed by its first child marker (``(e) (1) ...``), while
    the consolidated oracle retains a heading between them (``(e) Heading.—(1)``).
    Admit this residual only when a typed subsection ``REPLACE`` carries that
    headingless payload, its raw clause has the quoted body marker, the payload's
    body is present in our materialization, and the oracle has the same body after
    the inserted heading.  This is comparison evidence, never a heading repair.
    """
    materialized_norm = _norm_editorial(materialized)
    for operation in operations:
        if operation.action is not StructuralAction.REPLACE:
            continue
        target_path = operation.target.path
        if (
            len(target_path) != 3
            or target_path[0][0] != "title"
            or target_path[1][0] != "section"
            or target_path[2][0] != "subsection"
        ):
            continue
        payload = operation.payload
        source = operation.source
        if (
            payload is None
            or not payload.text
            or payload.children
            or source is None
            or not source.raw_text
            or "amended to read as follows" not in source.raw_text.casefold()
            or _SOURCE_BODY_MARKER_RE.search(source.raw_text) is None
        ):
            continue
        match = _HEADINGLESS_SUBSECTION_PAYLOAD_RE.match(payload.text)
        if match is None or match.group("parent")[1:-1].casefold() != target_path[2][1].casefold():
            continue
        source_body = match.group("body").strip()
        if len(source_body) < 40:
            continue
        body_probe = source_body[:160]
        payload_norm = _norm_editorial(payload.text)
        if payload_norm not in materialized_norm:
            continue
        parent_pattern = _label_followed_by_space_pattern(match.group("parent"))
        child_pattern = _label_followed_by_space_pattern(match.group("child"))
        for oracle_parent in parent_pattern.finditer(oracle):
            remainder = oracle[oracle_parent.end() :]
            oracle_child = child_pattern.search(remainder)
            if oracle_child is None or oracle_child.start() == 0:
                continue
            heading = remainder[: oracle_child.start()].strip()
            if "—" not in heading and not re.search(r"[.-]\s*$", heading):
                continue
            oracle_body = remainder[oracle_child.end() :]
            if _norm_editorial(oracle_body[: len(body_probe) + 20]).startswith(
                _norm_editorial(body_probe)
            ):
                return True
    return False


_ORACLE_THIS_TITLE_SUFFIX_RE = compile_classifier_regex(
    r"\s+of\s+this\s+title\b",
    re.IGNORECASE,
    classifier_id="us.dry_run.oracle_this_title_suffix",
)
_ORACLE_TITLE_SUFFIX_RE = compile_classifier_regex(
    r"\s+of\s+title\s+(?P<title>\d{1,3})\b",
    re.IGNORECASE,
    classifier_id="us.dry_run.oracle_title_suffix",
)

_ACT_SECTION_REFERENCE_SOURCE_SUFFIX_RE = compile_classifier_regex(
    r"\s+of\s+(?:(?:this|such)\s+Act|the\s+Act)\b",
    re.IGNORECASE,
    classifier_id="us.dry_run.act_section_reference_source_suffix",
)


def _source_section_reference_surface(
    text: str, match: _ActSectionReferenceSurfaceMatch
) -> str:
    """Include a typed source citation's bounded ``of this Act`` suffix."""
    suffix = _ACT_SECTION_REFERENCE_SOURCE_SUFFIX_RE.match(text, match.end)
    end = suffix.end() if suffix is not None else match.end
    return text[match.start : end]


def _oracle_section_reference_surface(
    text: str, match: _ActSectionReferenceSurfaceMatch
) -> str:
    """Include the oracle's typed ``of this title`` citation suffix when present."""
    suffix = _ORACLE_THIS_TITLE_SUFFIX_RE.match(text, match.end)
    end = suffix.end() if suffix is not None else match.end
    return text[match.start : end]


def _oracle_title_reference_surface(
    text: str, match: _ActSectionReferenceSurfaceMatch
) -> tuple[str, str] | None:
    """Return a typed ``of title N`` citation surface and its title."""
    suffix = _ORACLE_TITLE_SUFFIX_RE.match(text, match.end)
    if suffix is None:
        return None
    return text[match.start : suffix.end()], suffix.group("title")


def _iter_literal_matches(text: str, needle: str) -> tuple[tuple[int, int], ...]:
    """Return all exact literal spans without granting semantic authority."""
    if not needle:
        return ()
    spans: list[tuple[int, int]] = []
    start = 0
    while True:
        hit = text.find(needle, start)
        if hit < 0:
            return tuple(spans)
        spans.append((hit, hit + len(needle)))
        start = hit + 1


def _canonical_act_section_label(label: str) -> str:
    """Normalize only dash presentation for a typed section-label comparison."""
    return _USC_SECTION_DASH_SPACE_RE.sub("-", label).casefold()


def _one_character_act_section_label_substitution(
    expected: str, observed: str
) -> bool:
    """Return whether two normalized labels differ at exactly one position."""
    expected_label = _canonical_act_section_label(expected)
    observed_label = _canonical_act_section_label(observed)
    if len(expected_label) != len(observed_label):
        return False
    return sum(
        left != right
        for left, right in zip(expected_label, observed_label, strict=True)
    ) == 1


def _has_oracle_typed_child_codified_reference_projection(
    *,
    materialized: str,
    oracle: str,
    operations: Sequence[LegalOperation],
) -> bool:
    """Prove an oracle-only codification projection for one typed paragraph.

    A paragraph-level ``amend-to-read`` payload can intentionally carry the
    Public Health Service Act's section labels while the annual USC body renders
    the equivalent positive-law labels (and drops the source paragraph's
    ``(1) In general.—`` catchline).  This comparison-only classifier admits the
    residual only when the typed payload child supplies the source labels, those
    labels occur once in the materialization, their ordinal oracle counterparts
    are unique, and one exact projection closes the complete text difference.
    No label is inferred for replay and the oracle remains a fallible witness.
    """
    if not materialized or not oracle or len(operations) != 1:
        return False
    operation = operations[0]
    if (
        operation.action is not StructuralAction.REPLACE
        or operation.target.leaf_kind() != "paragraph"
        or RULE_AMEND_TO_READ_TYPED_CHILD_SCOPE
        not in operation.provenance_tags
        or operation.payload is None
        or len(operation.payload.children) != 1
        or operation.source is None
        or "amended to read as follows" not in operation.source.raw_text.casefold()
    ):
        return False
    child = operation.payload.children[0]
    if child.kind is not IRNodeKind.PARAGRAPH or not child.text:
        return False
    source_refs = _act_section_reference_surface_matches(child.text)
    if not source_refs:
        return False
    material_refs = _act_section_reference_surface_matches(materialized)
    oracle_refs = _act_section_reference_surface_matches(oracle)
    if len(material_refs) != len(oracle_refs):
        return False

    # Each source-owned payload citation must occur exactly once in the composed
    # text.  Duplicate labels are an ambiguity, not an invitation to choose by
    # occurrence order.
    selected: list[tuple[_ActSectionReferenceSurfaceMatch, int]] = []
    for source_ref in source_refs:
        hits = tuple(
            (index, candidate)
            for index, candidate in enumerate(material_refs)
            if candidate.surface.casefold() == source_ref.surface.casefold()
        )
        if len(hits) != 1:
            return False
        index, candidate = hits[0]
        if any(existing_index == index for _existing, existing_index in selected):
            return False
        selected.append((candidate, index))

    projected = materialized
    # Replace only the exact source citation spans, from right to left so the
    # typed offsets remain valid.  The oracle counterpart must actually differ;
    # otherwise this is not a codification projection.
    replacements: list[tuple[int, int, str]] = []
    for material_ref, index in selected:
        oracle_ref = oracle_refs[index]
        oracle_surface = _oracle_section_reference_surface(oracle, oracle_ref)
        if oracle_surface.casefold() == material_ref.surface.casefold():
            return False
        replacements.append((material_ref.start, material_ref.end, oracle_surface))
    for start, end, replacement in sorted(replacements, reverse=True):
        projected = projected[:start] + replacement + projected[end:]

    # The source child owns the leading catchline.  Annual section text may
    # project that paragraph into the body without it, but only when the exact
    # typed prefix is the sole remaining difference.
    child_text = child.text.strip()
    dash = child_text.find("—")
    if dash <= 0 or dash > 180 or not child_text.startswith("("):
        return False
    catchline = child_text[: dash + 1]
    if projected.count(catchline) != 1 or oracle.count(catchline) != 0:
        return False
    projected = projected.replace(catchline, "", 1)
    return _norm_editorial(projected) == _norm_editorial(oracle)


def _has_oracle_typed_insert_usc_reference_projection(
    *,
    before_text: str,
    materialized: str,
    oracle: str,
    operations: Sequence[LegalOperation],
) -> bool:
    """Prove an inserted paragraph's explicit USC citation projection.

    An amendatory INSERT may carry a named-Act citation together with its
    parenthetical USC citation.  OLRC can render the codified section directly
    (``section 1606(a) of title 30``) and omit the enacted Act-name/Citation
    wrapper.  The typed paragraph payload, exact USC identity, unique material
    span, and complete comparison closure are all required; no citation is
    rewritten in legal state.
    """
    if not before_text or not materialized or not oracle:
        return False
    insert_operations = tuple(
        operation
        for operation in operations
        if operation.action is StructuralAction.INSERT
    )
    if len(insert_operations) != 1:
        return False
    operation = insert_operations[0]
    if (
        operation.action is not StructuralAction.INSERT
        or operation.payload is None
        or len(operation.payload.children) != 1
        or operation.source is None
    ):
        return False
    child = operation.payload.children[0]
    if child.kind is not IRNodeKind.PARAGRAPH or not child.text:
        return False
    payload_text = child.text
    usc_matches = tuple(_USC_REFERENCE_RE.finditer(payload_text))
    source_refs = _act_section_reference_surface_matches(payload_text)
    if not usc_matches or not source_refs:
        return False
    matching_projections = 0
    for usc_match in usc_matches:
        usc_reference = _usc_reference_from_match(usc_match)
        preceding_refs = tuple(
            source_ref
            for source_ref in source_refs
            if source_ref.end <= usc_match.start()
            and source_ref.segments.casefold()
            == usc_reference.identity.subsections.casefold()
        )
        if len(preceding_refs) != 1:
            continue
        source_ref = preceding_refs[0]
        source_end = usc_match.end()
        # The parenthetical USC citation is itself wrapped by one additional
        # closing parenthesis in the named-Act construction.  Include exactly
        # that wrapper in the comparison operand and leave outer prose intact.
        if payload_text[source_end : source_end + 1] != ")":
            continue
        source_end += 1
        old_ref = payload_text[source_ref.start : source_end]
        materialized_hits = tuple(
            match
            for match in _iter_literal_matches(materialized, old_ref)
        )
        if len(materialized_hits) != 1:
            continue
        if any(
            match
            for match in _iter_literal_matches(before_text, old_ref)
        ):
            continue
        candidates: list[str] = []
        for oracle_ref in _act_section_reference_surface_matches(oracle):
            if oracle_ref.segments.casefold() != source_ref.segments.casefold():
                continue
            oracle_surface = _oracle_title_reference_surface(oracle, oracle_ref)
            if oracle_surface is None:
                continue
            rendered_ref, rendered_title = oracle_surface
            if (
                rendered_title.casefold() != usc_reference.identity.title.casefold()
                or _canonical_act_section_label(oracle_ref.section)
                != usc_reference.identity.section
            ):
                continue
            candidates.append(rendered_ref)
        if len(candidates) != 1:
            continue
        materialized_hit = materialized_hits[0]
        projected = (
            materialized[: materialized_hit[0]]
            + candidates[0]
            + materialized[materialized_hit[1] :]
        )
        if _norm_editorial(projected) == _norm_editorial(oracle):
            matching_projections += 1
    return matching_projections == 1


def _has_oracle_typed_insert_quote_wrapper_projection(
    *,
    before_text: str,
    materialized: str,
    oracle: str,
    operations: Sequence[LegalOperation],
) -> bool:
    """Prove a fresh typed section INSERT differs only by quote glyphs.

    USLM wraps a newly inserted section in smart quotes, while the annual Code
    may drop the wrapper and render an enacted curly apostrophe as a straight
    apostrophe.  The typed SECTION child owns the body; this helper only
    classifies that comparison surface when deleting the declared editorial
    quote characters makes the two complete strings byte-identical.  It never
    strips quotes during replay and refuses a non-fresh or multi-operation row.
    """
    if before_text.strip() or not materialized or not oracle:
        return False
    if len(operations) != 1:
        return False
    operation = operations[0]
    if (
        operation.action is not StructuralAction.INSERT
        or operation.target.leaf_kind() != "section"
        or operation.payload is None
        or len(operation.payload.children) != 1
        or operation.source is None
    ):
        return False
    child = operation.payload.children[0]
    target_section = operation.target.path[-1][1]
    if (
        child.kind is not IRNodeKind.SECTION
        or not child.label
        or not US_LABEL_ALGEBRA.collides(
            US_LABEL_ALGEBRA.parse(child.label),
            (US_LABEL_ALGEBRA.parse(target_section),),
        )
        or not child.text
    ):
        return False
    quote_table = {ord(char): None for char in _EDITORIAL_QUOTE_CHARS}
    if _norm(child.text.translate(quote_table)) != _norm(
        materialized.translate(quote_table)
    ):
        return False
    # The source wrapper is a required witness; a quote-only comparison without
    # a source quote boundary is not this family and stays on the generic lane.
    source_text = operation.source.raw_text
    source_boundary_proven = any(
        f"{marker}§" in source_text or f"{marker}({child.label}" in source_text
        for marker in ('“', '"', '‘')
    )
    if not source_boundary_proven:
        return False
    materialized_unquoted = materialized.translate(quote_table)
    oracle_unquoted = oracle.translate(quote_table)
    if materialized_unquoted != oracle_unquoted:
        return False
    # Ensure this rule is doing work.  If ordinary comparison already agrees,
    # admitting the row here would hide an unrelated ordering/transport issue.
    return _norm(materialized) != _norm(oracle)


def _locate_subsection_text(
    section: UscSection | None, address: LegalAddress
) -> str | None:
    """Return the verbatim before-text of the sub-section node ``address`` names.

    Uses :func:`split_statutory_subsections` (the pinned USC address convention) to
    find the node whose address segments below the section match the op target.
    Returns ``None`` when the section is unavailable, the split flags the node as
    ambiguous (it is not emitted as a clean node), or no node matches — in which
    case the caller surfaces a typed residual rather than guessing a span. The node
    text is the leading enumerated paragraph plus its attached continuation lines,
    so substituting it inside the section text is faithful, not a fragment.

    When strict-equality fails, a suffix-match recovery (rule
    ``US_DRY_RUN_RECOVERED_BARE_LEAF_TARGET_VIA_UNIQUE_SUFFIX_RULE_ID``, family
    ``target_resolution_recovery`` — see :func:`_locate_subsection_text_resolved`)
    is attempted: if exactly one source-tree node ENDS with the target's sub-section
    segments, that node is returned. Multiple matches refuse (§1.1).
    """
    resolved = _locate_subsection_text_resolved(section, address)
    return resolved.text if resolved is not None else None


@dataclass(frozen=True)
class _ResolvedSubsectionNode:
    """Located sub-section node text plus the segments it actually resolved to.

    ``resolved_segments`` equals ``_subsection_segments(address)`` on a strict-
    equality match. When a normalized-label or suffix-match recovery fired, it
    carries the source-tree segments actually resolved (the recovered ancestor
    included for suffix matches), so callers can surface a witness
    (:class:`USDryRunTargetRecovery`).
    """

    text: str
    resolved_segments: tuple[tuple[str, str], ...]
    # Empty for an exact path match.  Non-empty values name the owned recovery
    # rule that made a normalized/suffix match possible and are copied onto the
    # public target-recovery observation by the materializer.
    recovery_rule_id: str = ""


@dataclass(frozen=True, slots=True)
class _CompoundSectionChildScopeResolution:
    """Typed resolution of one omitted parent in a compound source group.

    The lowerer owns the source instruction identity and action family, while
    the annual-edition tree owns the only safe parent-selection witness.  Keep
    both the rewritten operation and its audit segments together so the
    composition loop cannot apply one without accounting for the other.
    """

    operation: LegalOperation
    original_segments: tuple[tuple[str, str], ...]
    resolved_segments: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class _SourceParentPathResolution:
    """A unique contiguous span witnessed by ``source_parent_path`` metadata.

    The annual-edition parser keeps publisher-owned subsection headings on each
    body paragraph even when the heading marker is not repeated in the body text.
    This carrier lets the dry-run locate that span without treating a raw marker
    or an oracle string as a semantic target.  ``resolved_segments`` preserves
    the source spelling of the path prefix; ``marker_visible`` records whether
    the requested leaf marker is actually present at the span's leading edge.
    """

    text: str
    resolved_segments: tuple[tuple[str, str], ...]
    source_parent_path: tuple[tuple[str, str], ...]
    marker_visible: bool
    # Source-node keys whose spans are proven to lie inside this recovered span.
    # A publisher may expose an omitted parent body plus numbered child markers
    # as sibling nodes; replacing the recovered child must retire those stale
    # keys together with the owned span.
    covered_segments: tuple[tuple[tuple[str, str], ...], ...] = ()


def _source_parent_path_resolution(
    section: UscSection | None,
    target_segments: tuple[tuple[str, str], ...],
) -> _SourceParentPathResolution | None:
    """Resolve a target from one unique typed ``source_parent_path`` span.

    A parent path is usable only when its matching paragraphs form one contiguous
    source span and every paragraph in that interval carries the same target as a
    prefix.  This rejects interleaved/ambiguous publisher structure rather than
    joining distant prose.  The final normalized span must occur exactly once in
    the parsed section body; that check is a span-integrity witness, not a target
    resolver from text.
    """

    if section is None or not target_segments:
        return None
    normalized_target = _normalized_subsection_segments(target_segments)
    matching_indices: list[int] = []
    for index, paragraph in enumerate(section.paragraphs):
        parent_path = paragraph.source_parent_path
        if len(parent_path) < len(target_segments):
            continue
        if _normalized_subsection_segments(parent_path[: len(target_segments)]) == normalized_target:
            matching_indices.append(index)
    if not matching_indices:
        return None
    first = matching_indices[0]
    last = matching_indices[-1]
    span_paragraphs = section.paragraphs[first : last + 1]
    if len(span_paragraphs) != len(matching_indices):
        return None
    if any(
        not paragraph.source_parent_path
        or len(paragraph.source_parent_path) < len(target_segments)
        or _normalized_subsection_segments(
            paragraph.source_parent_path[: len(target_segments)]
        )
        != normalized_target
        for paragraph in span_paragraphs
    ):
        return None
    text = _normalize_text(" ".join(paragraph.text for paragraph in span_paragraphs))
    if not text or section.statutory_text.count(text) != 1:
        return None
    source_parent_path = span_paragraphs[0].source_parent_path
    resolved_segments = source_parent_path[: len(target_segments)]
    leading_marker = _leading_structural_marker_label(text)
    marker_visible = (
        leading_marker is not None
        and _normalized_label_key(leading_marker)
        == _normalized_label_key(resolved_segments[-1][1])
    )
    return _SourceParentPathResolution(
        text=text,
        resolved_segments=resolved_segments,
        source_parent_path=source_parent_path,
        marker_visible=marker_visible,
    )


def _source_parent_path_implicit_paragraph_resolution(
    section: UscSection | None,
    target_segments: tuple[tuple[str, str], ...],
) -> _SourceParentPathResolution | None:
    """Recover one omitted paragraph body under a typed subsection heading.

    One annual-edition shape renders a paragraph's introductory body at
    paragraph depth without its ``(1)`` marker, then renders numbered child
    markers as if they were siblings.  The first nested marker and the typed
    target label jointly prove the bounded span: it starts at the unique
    unmarked direct body and ends before the next unmarked direct body under
    the same ``source_parent_path``.  Only paragraph ``(1)`` is admitted;
    later implicit ordinals remain residual until a source-owned marker exists.
    """

    if (
        section is None
        or len(target_segments) < 2
        or target_segments[-1][0] != "paragraph"
        or _normalized_label_key(target_segments[-1][1]) != "1"
    ):
        return None
    parent_segments = target_segments[:-1]
    normalized_parent = _normalized_subsection_segments(parent_segments)
    matching = [
        (index, paragraph)
        for index, paragraph in enumerate(section.paragraphs)
        if paragraph.source_parent_path
        and _normalized_subsection_segments(paragraph.source_parent_path)
        == normalized_parent
    ]
    if not matching:
        return None
    direct = [
        (index, paragraph)
        for index, paragraph in matching
        if paragraph.indent_depth == len(parent_segments)
        and _leading_structural_marker_label(paragraph.text) is None
    ]
    if not direct or not direct[0][1].text.strip():
        return None
    first_index = direct[0][0]
    next_direct_index = next(
        (index for index, _paragraph in direct[1:]),
        len(section.paragraphs),
    )
    span_paragraphs = section.paragraphs[first_index:next_direct_index]
    if not span_paragraphs or any(
        _normalized_subsection_segments(paragraph.source_parent_path)
        != normalized_parent
        for paragraph in span_paragraphs
    ):
        return None
    nested_markers = tuple(
        marker
        for paragraph in span_paragraphs[1:]
        if (marker := _leading_structural_marker_label(paragraph.text)) is not None
    )
    if not nested_markers or _normalized_label_key(nested_markers[0]) != "1":
        return None
    text = _normalize_text(" ".join(paragraph.text for paragraph in span_paragraphs))
    if not text or section.statutory_text.count(text) != 1:
        return None
    span_start = section.statutory_text.find(text)
    span_end = span_start + len(text)
    covered: list[tuple[tuple[str, str], ...]] = []
    for node in split_statutory_subsections(section)[0]:
        node_segments = _subsection_segments(node.address)
        if not _subsection_segments_prefix(node_segments, parent_segments):
            continue
        if len(node_segments) <= len(parent_segments):
            continue
        node_start = section.statutory_text.find(
            node.text[: min(60, len(node.text))], span_start, span_end
        )
        if node_start >= span_start and node_start < span_end:
            covered.append(node_segments)
    return _SourceParentPathResolution(
        text=text,
        resolved_segments=target_segments,
        source_parent_path=span_paragraphs[0].source_parent_path,
        # The paragraph marker is the legal target's own payload marker, not a
        # transport wrapper for the omitted subsection heading.
        marker_visible=True,
        covered_segments=tuple(dict.fromkeys(covered)),
    )


def _locate_subsection_text_resolved(
    section: UscSection | None, address: LegalAddress
) -> _ResolvedSubsectionNode | None:
    """Locate ``address``'s node and report which segments it resolved to.

    :returns: ``None`` when no node matches OR the suffix match is ambiguous (more
        than one node ends with the target's segments — §1.1 no silent target
        hijacking, the caller takes its existing residual path); otherwise the
        node text and its full sub-section segments.
    """
    if section is None:
        return None
    target_segments = _subsection_segments(address)
    if not target_segments:
        return None
    nodes, _findings = split_statutory_subsections(section)
    implicit_paragraph = _source_parent_path_implicit_paragraph_resolution(
        section, target_segments
    )
    if implicit_paragraph is not None:
        return _ResolvedSubsectionNode(
            text=implicit_paragraph.text,
            resolved_segments=implicit_paragraph.resolved_segments,
            recovery_rule_id=(
                US_DRY_RUN_RECOVERED_PARAGRAPH_TARGET_VIA_SOURCE_PARENT_PATH_RULE_ID
            ),
        )
    for node in nodes:
        node_segments = _subsection_segments(node.address)
        if node_segments == target_segments:
            return _ResolvedSubsectionNode(text=node.text, resolved_segments=node_segments)
    source_parent = _source_parent_path_resolution(section, target_segments)
    if source_parent is not None:
        return _ResolvedSubsectionNode(
            text=source_parent.text,
            resolved_segments=source_parent.resolved_segments,
            recovery_rule_id=(
                US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_SOURCE_PARENT_PATH_RULE_ID
            ),
        )
    # The lowerer canonicalizes labels, while the source tree preserves the
    # publisher's marker case.  Admit one exact structural path whose labels
    # differ only under the shared identity normalizer; duplicate normalized
    # paths remain unresolved (§1.1, no silent target hijacking).
    normalized_target_segments = _normalized_subsection_segments(target_segments)
    normalized_matches = [
        _ResolvedSubsectionNode(
            text=node.text,
            resolved_segments=_subsection_segments(node.address),
            recovery_rule_id=(
                US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_CASE_NORMALIZED_LABEL_RULE_ID
            ),
        )
        for node in nodes
        if _normalized_subsection_segments(_subsection_segments(node.address))
        == normalized_target_segments
    ]
    if len(normalized_matches) == 1:
        return normalized_matches[0]
    # Some annual-edition run-in shapes retain a publisher container that is
    # absent from the amendatory citation: the cited ``subsection:d /
    # subparagraph:A`` is rendered by the source tree as
    # ``subsection:d / paragraph:1 / subparagraph:A``.  This is not the bare-leaf
    # suffix case: the citation's parent is explicit and must remain the scope
    # boundary.  Recover only an ordered, same-parent path with exactly one
    # source node; duplicate children under the same parent stay unresolved.
    if target_segments:
        intervening_matches = [
            _ResolvedSubsectionNode(
                text=node.text,
                resolved_segments=_subsection_segments(node.address),
                recovery_rule_id=(
                    US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_INTERVENING_SOURCE_CONTAINER_RULE_ID
                ),
            )
            for node in nodes
            if _ordered_intervening_subsection_path_matches(
                _subsection_segments(node.address), target_segments
            )
        ]
        if len(intervening_matches) == 1:
            return intervening_matches[0]
    # Suffix-match fallback (AGENTS.md §0 owned heuristic, family
    # ``target_resolution_recovery``). When the lowerer emitted a bare-leaf
    # address (no parent subsection prefix) and exactly one source-tree node ends
    # with the target's segments, recover that node. Multiple matches refuse
    # (§1.1 no silent target hijacking): the caller surfaces the existing typed
    # residual rather than guess.
    suffix_matches: list[_ResolvedSubsectionNode] = []
    for node in nodes:
        node_segments = _subsection_segments(node.address)
        if (
            len(node_segments) >= len(target_segments)
            and _subsection_segments_equal(
                node_segments[-len(target_segments) :], target_segments
            )
        ):
            suffix_matches.append(
                _ResolvedSubsectionNode(
                    text=node.text,
                    resolved_segments=node_segments,
                    recovery_rule_id=(
                        US_DRY_RUN_RECOVERED_BARE_LEAF_TARGET_VIA_UNIQUE_SUFFIX_RULE_ID
                    ),
                )
            )
    if len(suffix_matches) == 1:
        return suffix_matches[0]
    return None


def _resolve_compound_section_child_scope(
    operation: LegalOperation,
    operations: Sequence[LegalOperation],
    operation_index: int,
    before_section: UscSection | None,
    running_text: str,
) -> _CompoundSectionChildScopeResolution | None:
    """Recover one omitted subsection from an adjacent typed source group.

    A small USLM family writes a run-in first paragraph as a section-level
    ``striking \"(1)\"`` operation and immediately follows it with ``striking
    paragraph (2)``.  The second lowered address contains only ``paragraph:2``;
    ordinary suffix resolution must refuse when several subsections have a
    paragraph ``(2)``.  Admit this one compound shape only when the source group
    and the before-edition typed tree prove the same subsection: the preceding
    operation is the exact section-level ``(1)`` strike, both operations are
    adjacent siblings of the same source instruction, and the earliest typed
    run-in ``subsection/(1)`` has exactly one ``paragraph/(2)`` sibling.

    Raw source text is used solely as a witness for the already-typed action
    family; it never supplies the target or the parent label.  Any missing,
    duplicate, non-adjacent, or reordered evidence returns ``None`` so the
    existing refusal remains visible.
    """
    if (
        before_section is None
        or operation_index <= 0
        or operation_index >= len(operations)
        or operation.action is not StructuralAction.REPEAL
        or _subsection_segments(operation.target) != (("paragraph", "2"),)
    ):
        return None
    previous = operations[operation_index - 1]
    previous_patch = previous.text_patch
    if (
        previous.action is not StructuralAction.TEXT_PATCH
        or previous.target.leaf_kind() != "section"
        or _subsection_segments(previous.target)
        or previous_patch is None
        or previous_patch.kind is not TextPatchKindEnum.DELETE
        or previous_patch.selector.match_text != "(1)"
        or previous_patch.selector.occurrence != 0
        or previous_patch.selector.occurrence_mode != "Auto"
        or previous.source is None
        or operation.source is None
        or not previous.source.statute_id
        or previous.source.statute_id != operation.source.statute_id
        or previous.op_id.rsplit("/", 1)[0] != operation.op_id.rsplit("/", 1)[0]
        or operation.sequence != previous.sequence + 1
        or previous.target.path[:2] != operation.target.path[:2]
        or previous.target.path[:2] != before_section.address.path[:2]
    ):
        return None
    previous_source = previous.source.raw_text.casefold()
    operation_source = operation.source.raw_text.casefold()
    if (
        "striking" not in previous_source
        or "(1)" not in previous_source
        or "striking" not in operation_source
        or "paragraph (2)" not in operation_source
    ):
        return None

    nodes, _findings = split_statutory_subsections(before_section)
    run_in_candidates: list[tuple[int, int, tuple[tuple[str, str], ...]]] = []
    source_text = before_section.statutory_text
    for node_index, node in enumerate(nodes):
        node_segments = _subsection_segments(node.address)
        if (
            len(node_segments) != 2
            or node_segments[0][0] != "subsection"
            or _normalized_label_key(node_segments[1][1]) != "1"
        ):
            continue
        parent_label = node_segments[0][1]
        marker_prefix = f"({parent_label})({node_segments[1][1]})"
        leading_text = node.text.lstrip()
        if not leading_text.startswith(marker_prefix):
            continue
        node_start = source_text.find(node.text)
        if node_start < 0 or source_text.count(node.text) != 1:
            continue
        marker_start = node_start + node.text.find(f"({node_segments[1][1]})")
        run_in_candidates.append((node_index, marker_start, node_segments))
    if not run_in_candidates:
        return None
    earliest_marker = min(marker_start for _index, marker_start, _segments in run_in_candidates)
    earliest = [
        candidate
        for candidate in run_in_candidates
        if candidate[1] == earliest_marker
    ]
    if len(earliest) != 1:
        return None
    first_index, _marker_start, first_segments = earliest[0]
    parent_segments = first_segments[:-1]
    resolved_segments = parent_segments + (("paragraph", "2"),)
    second_matches = [
        (node_index, node)
        for node_index, node in enumerate(nodes)
        if _normalized_subsection_segments(_subsection_segments(node.address))
        == _normalized_subsection_segments(resolved_segments)
    ]
    if len(second_matches) != 1 or second_matches[0][0] <= first_index:
        return None
    # The running composition must still carry the sibling named by the source
    # group.  This prevents a prior non-local mutation from making the recovery
    # look valid merely because the pristine tree had the right labels.
    second_text = second_matches[0][1].text
    if second_text not in running_text and _normalize_text(second_text) not in _normalize_text(
        running_text
    ):
        return None
    resolved_path = operation.target.path[:2] + resolved_segments
    rewritten = _dc_replace(
        operation,
        target=LegalAddress(path=resolved_path),
        provenance_tags=tuple(
            dict.fromkeys(
                (*operation.provenance_tags, US_DRY_RUN_RECOVERED_COMPOUND_SECTION_CHILD_SCOPE_RULE_ID)
            )
        ),
    )
    return _CompoundSectionChildScopeResolution(
        operation=rewritten,
        original_segments=_subsection_segments(operation.target),
        resolved_segments=resolved_segments,
    )


def _section_key_from_address(address: LegalAddress) -> tuple[str, str] | None:
    """Return ``(title, section)`` for a pinned USC address, or None.

    Sub-section segments are dropped: the section-level surface compares at the
    section address, so any deeper target resolves to its enclosing section.
    """
    title = ""
    section = ""
    for kind, label in address.path:
        if kind == "title":
            title = label
        elif kind == "section":
            section = label
    if not title or not section:
        return None
    return title, section


def _deferred_whole_chapter_rewrite(
    address: LegalAddress, raw_text: str
) -> str | None:
    """Return the chapter label iff ``address`` is a bare chapter target AND the
    finding's raw text is a genuine whole-chapter "amended to read as follows" body
    rewrite (e.g. AIA §6's "Chapter 31 of title 35 ... is amended to read as
    follows"), NOT a "the item relating to section X in the table of sections"
    conforming amendment (which is also deferred + chapter-targeted but touches no
    section BODY — only the former editorially pre-dates section bodies into the OLRC
    consolidation). Plain substring predicate (no regex): the drafting form is
    literal and the address already pins the chapter scope."""
    chapter = ""
    has_section = False
    for kind, label in address.path:
        if kind == "chapter":
            chapter = label
        elif kind == "section":
            has_section = True
    if has_section or not chapter:
        return None
    lowered = (raw_text or "").lower()
    # A whole-chapter body rewrite reads "chapter <n> of title <m> ... is amended to
    # read as follows"; the table-of-sections conforming form reads "the item
    # relating to section <s> in the table of sections ...". Require the body-rewrite
    # witness and exclude the table-of-sections witness.
    if "amended to read as follows" not in lowered:
        return None
    if "chapter " not in lowered or "table of sections" in lowered:
        return None
    return chapter


def _each_place_exception_entries(operation: LegalOperation) -> frozenset[str] | None:
    """Return the op's typed each-place-strike exception entries, or None.

    ``None`` means the op carries NO exception predicate (every other op in the
    corpus — the fast path). An op lowered by the whole-title each-place strike
    re-scope always carries the predicate (possibly empty = unconditional).
    """
    for predicate in operation.applicability:
        if predicate.dimension == US_EACH_PLACE_STRIKE_EXCEPTION_DIMENSION:
            return predicate.includes
    return None


@dataclass(frozen=True)
class _ContainerScopeFanout:
    """A container-scope each-place patch resolved to its per-section fan-out."""

    sections: tuple[str, ...]
    considered_sections: tuple[str, ...] = ()
    exempted_sections: tuple[str, ...] = ()
    poisoned: bool = False


def _container_scope_fanout(
    operation: LegalOperation,
    *,
    title: int,
    before_doc: UscSourceDocument,
) -> _ContainerScopeFanout | None:
    """Resolve a whole-title / whole-chapter each-place text patch to sections.

    Returns ``None`` for every op this fan-out does not own (non-text-patch,
    non-each-place, or a target that names a section or another title). For an
    owned op, returns the before-edition sections the patch touches: sections in
    the container whose statutory text carries the match anchor, minus sections a
    typed WHOLE-SECTION exception exempts. Sub-unit / first-instance exceptions
    stay on the op (the materializer protects those spans). A poisoned exception
    list (``unparsed``) returns ``poisoned=True`` — the caller refuses the op.

    Membership is derived from the BEFORE edition's section set (the honest,
    source-witnessed container extent); a section first created by a window law
    is outside this fan-out's footing and stays a visible residual if the oracle
    struck the term there.
    """
    if operation.action is not StructuralAction.TEXT_PATCH:
        return None
    patch = operation.text_patch
    if patch is None:
        return None
    if patch.selector.selection is TextOccurrenceSelection.LAST:
        return None
    if patch.selector.selection is not TextOccurrenceSelection.EACH and (
        patch.selector.occurrence != -1 or patch.selector.occurrence_mode != "Auto"
    ):
        # occurrence=-1 with mode "Last" is the terminal-punct family ("striking
        # the period at the end"), never an each-place container strike — fanning
        # it would strike a period in EVERY section of the container (a real
        # mis-resolved chapter-target op did exactly that in PL 113-291 §901(h)).
        # An explicit Each selection is the each-place witness; Last is not.
        return None
    source_text = (operation.source.raw_text if operation.source else "").lower()
    if "each place" not in source_text and "both places" not in source_text:
        # A container-wide text patch is only enacted through the explicit
        # all-occurrence witness ("each place" or the equivalent "both places");
        # without that witness the op is a mis-resolved single-target patch.
        return None
    path = operation.target.path
    if not path or path[0] != ("title", str(title)):
        return None
    chapter = ""
    if len(path) == 2 and path[1][0] == "chapter":
        chapter = path[1][1]
    elif len(path) != 1:
        return None

    entries = _each_place_exception_entries(operation)
    if entries is None:
        if not chapter:
            # A bare-TITLE each-place patch WITHOUT the typed exception
            # predicate was not deliberately re-scoped by the whole-title
            # strike lowering hook — it is a target-resolution failure. Never
            # fan a mis-lowered op across a whole title (that converts one
            # unresolved target into title-wide wrong claims); let it fall
            # through to the typed out-of-scope refusal.
            return None
        # Chapter-target each-place patches are lowered directly from an
        # explicit "Chapter N of title M" head with no predicate. Treat the
        # absent predicate as "no exceptions".
        entries = frozenset()
    if "unparsed" in entries:
        return _ContainerScopeFanout(sections=(), poisoned=True)
    whole_section_exempt = {
        parts[1]
        for entry in entries
        if (parts := entry.split(":")) and len(parts) == 2 and parts[0] == "s"
    }
    match_text = patch.selector.match_text
    sections: list[str] = []
    considered_sections: list[str] = []
    exempted_sections: list[str] = []
    for source_section in before_doc.sections:
        if chapter and source_section.chapter != chapter:
            continue
        if source_section.repealed:
            continue
        considered_sections.append(source_section.section)
        if source_section.section in whole_section_exempt:
            exempted_sections.append(source_section.section)
            continue
        if not _token_in_text(source_section.statutory_text, match_text):
            continue
        sections.append(source_section.section)
    return _ContainerScopeFanout(
        sections=tuple(sections),
        considered_sections=tuple(considered_sections),
        exempted_sections=tuple(exempted_sections),
    )


def _section_target_number(address: LegalAddress) -> str | None:
    """Return the ``section`` label of a pinned USC address (``"2196"``), or None."""
    key = _section_key_from_address(address)
    return key[1] if key is not None else None


def _exact_title_section_target(address: LegalAddress, *, title: int) -> str | None:
    """Return a section label only for an exact title→section address."""
    path = address.path
    if (
        len(path) != 2
        or path[0][0] != "title"
        or path[0][1] != str(title)
        or path[1][0] != "section"
    ):
        return None
    return path[1][1]


def _section_renumber_reinsert_plans(
    operations: Sequence[LegalOperation],
    *,
    title: int,
    before_section_by_number: Mapping[str, UscSection],
) -> tuple[_SectionRenumberReinsertPlan, ...]:
    """Find explicit section rekeys whose old label is immediately recreated.

    This recognizer is deliberately narrower than a general section migration:
    it requires all of the source witnesses needed by the section-text surface:

    * an exact title/section ``RENUMBER`` with a distinct exact destination;
    * the source section exists in the before edition, while the destination is
      vacant there;
    * no earlier operation touched the source and no other operation names the
      destination (so a prior running mutation or a migration chain cannot be
      guessed); and
    * exactly one later whole-section ``INSERT`` targets the old label and its
      typed payload catchline names that same section.

    Anything outside that proof stays on the existing structural-refusal lane.
    The returned plan is a comparison/materialization carrier, not replay
    authority (§0/§2.10).
    """
    plans: list[_SectionRenumberReinsertPlan] = []
    planned_sources: set[str] = set()
    planned_destinations: set[str] = set()
    for index, operation in enumerate(operations):
        if operation.action is not StructuralAction.RENUMBER:
            continue
        if operation.destination is None:
            continue
        source_section = _exact_title_section_target(operation.target, title=title)
        destination_section = _exact_title_section_target(
            operation.destination, title=title
        )
        if (
            source_section is None
            or destination_section is None
            or _normalized_label_key(source_section)
            == _normalized_label_key(destination_section)
        ):
            continue
        source_node = before_section_by_number.get(source_section)
        if source_node is None or destination_section in before_section_by_number:
            continue
        if (
            source_section in planned_sources
            or destination_section in planned_destinations
        ):
            continue
        # A source already touched earlier in the same ordered stream would need
        # the running text, not the pristine before body.  Keep that more general
        # composition explicit until a typed section-level carrier owns it.
        if any(
            _exact_title_section_target(previous.target, title=title)
            == source_section
            for previous in operations[:index]
        ):
            continue
        # A destination named anywhere else would make this vacant-destination
        # projection compete with another typed operation.  Preserve the
        # ambiguity instead of selecting by dictionary/list order.
        if any(
            _exact_title_section_target(other.target, title=title)
            == destination_section
            or (
                other.destination is not None
                and _exact_title_section_target(
                    other.destination, title=title
                )
                == destination_section
            )
            for other_index, other in enumerate(operations)
            if other_index != index
        ):
            continue
        reinserts: list[LegalOperation] = []
        for later in operations[index + 1 :]:
            if later.action is not StructuralAction.INSERT:
                continue
            if _exact_title_section_target(later.target, title=title) != source_section:
                continue
            payload = later.payload
            payload_section = (
                _insert_payload_catchline_section_number(payload.text)
                if payload is not None
                else None
            )
            if payload_section is None or not US_LABEL_ALGEBRA.collides(
                US_LABEL_ALGEBRA.parse(payload_section),
                (US_LABEL_ALGEBRA.parse(source_section),),
            ):
                continue
            reinserts.append(later)
        if len(reinserts) != 1:
            continue
        plans.append(
            _SectionRenumberReinsertPlan(
                operation=operation,
                source_section=source_section,
                destination_section=destination_section,
                source_text=source_node.statutory_text,
                source_heading=source_node.heading,
            )
        )
        planned_sources.add(source_section)
        planned_destinations.add(destination_section)
    return tuple(plans)


def _section_renumber_created_plans(
    operations: Sequence[LegalOperation],
    *,
    title: int,
    before_section_by_number: Mapping[str, UscSection],
    original_before_section_by_number: Mapping[str, UscSection],
) -> tuple[_SectionRenumberCreatedPlan, ...]:
    """Admit a source-witnessed INSERT→RENUMBER pair for a new section.

    A section created by one window law can be renumbered by a later law in the
    same window (PL 114-92 §1082(a) creates §383, then PL 114-328 §1241(a)(2)
    renumbers it to §283). The ordinary section-text RENUMBER lane correctly
    refuses structural moves, but leaving this exact typed pair at the source
    label loses the legal identity migration and bills a deterministic gap.

    This recognizer is intentionally strict. It requires the source label to be
    absent from the pristine before edition but present in the typed synthetic
    before map seeded from an INSERT; the destination must be vacant in the
    pristine edition; exactly one earlier whole-section INSERT must carry the
    source catchline; and no other operation may target either section (at any
    descendant level or as a destination). The inserted body is materialized by
    :func:`_materialize_one`, so this helper never derives legal text from raw
    source prose. Anything outside this proof remains a visible structural
    refusal rather than a guessed migration.
    """

    plans: list[_SectionRenumberCreatedPlan] = []
    planned_sources: set[str] = set()
    planned_destinations: set[str] = set()

    def _section_touches(operation: LegalOperation, section: str) -> bool:
        for address in (operation.target, operation.destination):
            if address is None:
                continue
            key = _section_key_from_address(address)
            if key is None or int(key[0]) != int(title):
                continue
            if US_LABEL_ALGEBRA.collides(
                US_LABEL_ALGEBRA.parse(key[1]),
                (US_LABEL_ALGEBRA.parse(section),),
            ):
                return True
        return False

    for renumber_index, operation in enumerate(operations):
        if operation.action is not StructuralAction.RENUMBER:
            continue
        if operation.destination is None:
            continue
        source_section = _exact_title_section_target(operation.target, title=title)
        destination_section = _exact_title_section_target(
            operation.destination, title=title
        )
        if (
            source_section is None
            or destination_section is None
            or US_LABEL_ALGEBRA.collides(
                US_LABEL_ALGEBRA.parse(source_section),
                (US_LABEL_ALGEBRA.parse(destination_section),),
            )
        ):
            continue
        if (
            source_section in original_before_section_by_number
            or destination_section in original_before_section_by_number
            or source_section not in before_section_by_number
            or source_section in planned_sources
            or destination_section in planned_destinations
        ):
            continue
        # The migration is only admitted when the source operation itself carries
        # a typed source footing. A source-less synthetic RENUMBER must stay on
        # the ordinary structural-refusal lane.
        if operation.source is None:
            continue

        insert_candidates: list[tuple[int, LegalOperation]] = []
        for insert_index, candidate in enumerate(operations[:renumber_index]):
            if candidate.action is not StructuralAction.INSERT:
                continue
            if _exact_title_section_target(candidate.target, title=title) != source_section:
                continue
            if candidate.source is None or candidate.payload is None:
                continue
            payload_section = _insert_payload_catchline_section_number(
                candidate.payload.text
            )
            if payload_section is None or not US_LABEL_ALGEBRA.collides(
                US_LABEL_ALGEBRA.parse(payload_section),
                (US_LABEL_ALGEBRA.parse(source_section),),
            ):
                continue
            insert_candidates.append((insert_index, candidate))
        if len(insert_candidates) != 1:
            continue
        _insert_index, insert_operation = insert_candidates[0]

        # Any additional source/destination operation would make the running
        # composition a different family (and could make source order matter).
        # Preserve that ambiguity rather than letting this narrow projection pick
        # a winner by list order.
        if any(
            _section_touches(other, source_section)
            or _section_touches(other, destination_section)
            for other_index, other in enumerate(operations)
            if other_index not in {_insert_index, renumber_index}
        ):
            continue

        # Reuse the canonical typed INSERT materializer to obtain the body that
        # moves to the destination. A synthetic empty source section provides the
        # target context without making the inserted text a semantic authority.
        inserted_before = synthetic_usc_section(
            title=title,
            section=source_section,
            text="",
        )
        materialized = _materialize_one(
            insert_operation,
            "",
            before_section=inserted_before,
            node_overrides={},
        )
        if isinstance(materialized, USDryRunRefusal):
            continue
        source_text, signal_rule_id, _signal_disposition = materialized
        if signal_rule_id:
            continue
        plans.append(
            _SectionRenumberCreatedPlan(
                operation=operation,
                insert_operation=insert_operation,
                source_section=source_section,
                destination_section=destination_section,
                source_text=source_text,
            )
        )
        planned_sources.add(source_section)
        planned_destinations.add(destination_section)
    return tuple(plans)


def _section_tree_path(title: str, section: str) -> TreePath:
    return tree_path_from_legal_address(
        LegalAddress(path=(("title", title), ("section", section)))
    )


# ---------------------------------------------------------------------------
# Typed row + refusal carriers
# ---------------------------------------------------------------------------


class USDryRunRowStatus(StrEnum):
    """Closed set of per-section dry-run outcomes.

    A ``StrEnum`` so existing string consumers (JSON dict keys, test
    ``== "..."`` comparisons) keep working byte-for-byte while the value set is
    closed and dispatch can be made exhaustive.
    """

    AGREE = "agree"
    """Materialized text matches the oracle after-text."""

    RESIDUAL = "residual"
    """Materialized text diverges; ``disposition`` carries the witness-side gap."""


@dataclass(frozen=True)
class USDryRunSectionRow:
    """One claimed-section outcome: materialized text vs oracle after-text.

    ``row_status`` is a :class:`USDryRunRowStatus` (``agree`` or ``residual``);
    ``disposition`` is empty on agreement and carries the witness-side gap on a
    residual.
    """

    op_id: str
    action: str
    target_address: str
    section_key: str
    row_status: USDryRunRowStatus
    rule_id: str
    disposition: str = ""
    match_text: str = ""
    replacement: str = ""
    before_text: str = ""
    materialized_text: str = ""
    oracle_text: str = ""
    oracle_changed: bool = False

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "op_id": self.op_id,
            "action": self.action,
            "target_address": self.target_address,
            "section_key": self.section_key,
            "row_status": self.row_status,
            "rule_id": self.rule_id,
            "disposition": self.disposition,
            "match_text": self.match_text,
            "replacement": self.replacement,
            "materialized_text_len": len(self.materialized_text),
            "oracle_text_len": len(self.oracle_text),
            "oracle_changed": self.oracle_changed,
        }


class USDryRunSourceOccurrenceStatus(StrEnum):
    """Whether a lowered operation carries a proved source byte span."""

    PROVED = "proved"
    INCOMPLETE = "incomplete"


@dataclass(frozen=True, slots=True)
class USDryRunSourceOccurrence:
    """Typed source-footing witness for one lowered operation.

    The dry-run section row may compose several operations into one comparison
    row.  This carrier keeps the operation-level source identity available at
    the report waist so evidence projections can account for it without
    re-scanning Public Law prose.  ``byte_span`` is copied from the already
    validated core ``SourceAnchor``; an absent span remains an explicit
    incomplete occurrence rather than an invented ordinal.
    """

    operation_id: str
    source_artifact_id: str
    construction_family: str
    normalized_surface: str
    byte_span: tuple[int, int] | None = None
    quote_hash: str = ""
    status: USDryRunSourceOccurrenceStatus = USDryRunSourceOccurrenceStatus.INCOMPLETE
    # A proved source clause may fan out into several typed operations.  Keep
    # every association on the evidence carrier while deriving occurrence
    # identity from the source witness rather than from one arbitrary op ID.
    operation_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for field_name, value in (
            ("operation_id", self.operation_id),
            ("source_artifact_id", self.source_artifact_id),
            ("construction_family", self.construction_family),
        ):
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"USDryRunSourceOccurrence.{field_name} must be non-blank"
                )
        if type(self.normalized_surface) is not str:
            raise TypeError("USDryRunSourceOccurrence.normalized_surface must be str")
        if type(self.status) is not USDryRunSourceOccurrenceStatus:
            raise TypeError("USDryRunSourceOccurrence.status must be typed")
        if type(self.operation_ids) is not tuple:
            raise TypeError("USDryRunSourceOccurrence.operation_ids must be a tuple")
        if any(
            type(operation_id) is not str or not operation_id.strip()
            for operation_id in self.operation_ids
        ):
            raise ValueError(
                "USDryRunSourceOccurrence.operation_ids must contain non-empty strings"
            )
        if self.byte_span is not None:
            if (
                type(self.byte_span) is not tuple
                or len(self.byte_span) != 2
                or any(type(value) is not int for value in self.byte_span)
                or self.byte_span[0] < 0
                or self.byte_span[1] <= self.byte_span[0]
            ):
                raise TypeError(
                    "USDryRunSourceOccurrence.byte_span must be a non-empty "
                    "half-open tuple[int, int]"
                )
        if self.status is USDryRunSourceOccurrenceStatus.PROVED and self.byte_span is None:
            raise ValueError("proved source occurrence requires a byte span")
        if self.status is USDryRunSourceOccurrenceStatus.INCOMPLETE and self.quote_hash:
            raise ValueError("incomplete source occurrence cannot carry a quote hash")
        object.__setattr__(self, "operation_id", self.operation_id.strip())
        object.__setattr__(self, "source_artifact_id", self.source_artifact_id.strip())
        object.__setattr__(self, "construction_family", self.construction_family.strip())
        object.__setattr__(
            self,
            "normalized_surface",
            " ".join(self.normalized_surface.split()),
        )
        operation_id = self.operation_id.strip()
        operation_ids = tuple(
            dict.fromkeys(
                operation_id
                for operation_id in self.operation_ids
                if operation_id.strip()
            )
        )
        if operation_id and operation_id not in operation_ids:
            operation_ids = (operation_id, *operation_ids)
        if not operation_ids:
            raise ValueError("USDryRunSourceOccurrence needs at least one operation id")
        object.__setattr__(self, "operation_id", operation_ids[0])
        object.__setattr__(self, "operation_ids", tuple(sorted(operation_ids)))

    @property
    def source_span(self) -> str:
        """Stable textual projection consumed by the measurement account."""

        if self.byte_span is None:
            return ""
        start, end = self.byte_span
        return f"{self.source_artifact_id}#byte:{start}:{end}"

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "operation_id": self.operation_id,
            "operation_ids": list(self.operation_ids),
            "source_artifact_id": self.source_artifact_id,
            "source_span": self.source_span,
            "byte_span": list(self.byte_span) if self.byte_span is not None else None,
            "quote_hash": self.quote_hash,
            "construction_family": self.construction_family,
            "normalized_surface": self.normalized_surface,
            "status": self.status.value,
        }


def source_occurrence_for_operation(operation: LegalOperation) -> USDryRunSourceOccurrence:
    """Project existing typed operation provenance into the dry-run evidence waist."""

    source = operation.source
    artifact = source.statute_id.strip() if source is not None and source.statute_id else ""
    if not artifact:
        artifact = "unattributed"
    anchor = source.source_anchor if source is not None else None
    byte_span = (
        (anchor.byte_offset, anchor.byte_offset + anchor.byte_len)
        if anchor is not None
        else None
    )
    surface = (
        source.raw_text
        if source is not None and source.raw_text
        else operation.raw_text
    )
    if not surface and operation.text_patch is not None:
        patch = operation.text_patch
        surface = " ".join(
            part
            for part in (patch.selector.match_text, patch.replacement)
            if part
        )
    return USDryRunSourceOccurrence(
        operation_id=operation.op_id,
        source_artifact_id=artifact,
        construction_family=operation.witness_rule_id or operation.action.value,
        normalized_surface=surface,
        byte_span=byte_span,
        quote_hash=anchor.quote_hash if anchor is not None else "",
        status=(
            USDryRunSourceOccurrenceStatus.PROVED
            if anchor is not None
            else USDryRunSourceOccurrenceStatus.INCOMPLETE
        ),
    )


def build_us_dry_run_source_occurrences(
    operations: Iterable[LegalOperation],
) -> tuple[USDryRunSourceOccurrence, ...]:
    """Build a stable, duplicate-preserving source-occurrence census.

    Proved source occurrences are keyed by the source artifact, byte span,
    construction family, and normalized surface.  Operation IDs are association
    evidence, not source identity: a fan-out that lowers one source clause into
    several typed operations therefore contributes one occurrence with all
    member IDs retained.  Incomplete occurrences have no canonical span; they
    remain conservatively distinct by operation ID rather than being merged on
    text equality alone.
    """

    unique: dict[
        tuple[str, str, str, tuple[int, int] | None, str],
        USDryRunSourceOccurrence,
    ] = {}
    for operation in operations:
        occurrence = source_occurrence_for_operation(operation)
        key = (
            occurrence.source_artifact_id,
            occurrence.construction_family,
            occurrence.normalized_surface,
            occurrence.byte_span,
            # Without a source span, equal text is not enough to prove that two
            # source instructions are one occurrence. Keep the typed operation
            # identity in that explicitly incomplete key.
            "" if occurrence.byte_span is not None else occurrence.operation_id,
        )
        existing = unique.get(key)
        if existing is None:
            unique[key] = occurrence
            continue
        merged_ids = tuple(
            sorted(set(existing.operation_ids) | set(occurrence.operation_ids))
        )
        unique[key] = _dc_replace(existing, operation_ids=merged_ids)
    return tuple(
        sorted(
            unique.values(),
            key=lambda occurrence: (
                occurrence.operation_id,
                occurrence.source_artifact_id,
                occurrence.byte_span or (-1, -1),
                occurrence.construction_family,
                occurrence.normalized_surface,
            ),
        )
    )


def _build_us_codification_source_join(
    *,
    plaw_blobs: Mapping[str, bytes],
    mappings: Sequence[USActSectionReferenceMapping],
    operations: Sequence[LegalOperation],
) -> tuple[USCodificationSourceJoin | None, tuple[str, ...]]:
    """Join explicit Act-section mappings to their typed source operations.

    ``USActSectionReferenceMapping.operation_ids`` is the only admissible
    association.  A mapping with no such association remains a projection
    relation and is reported in ``unresolved_mapping_ids``; it is never
    attached to a sibling operation by title, target text, or list order.  The
    resulting join is evidence-only and therefore cannot authorize replay.
    """

    if not mappings:
        return None, ()
    operation_members: dict[str, list[LegalOperation]] = {}
    for operation in operations:
        operation_members.setdefault(operation.op_id, []).append(operation)

    work_cache: dict[str, USOriginatingWorkId] = {}

    def work_for(mapping: USActSectionReferenceMapping) -> USOriginatingWorkId | None:
        existing = work_cache.get(mapping.source_statute_id)
        if existing is not None:
            return existing
        blob = plaw_blobs.get(mapping.source_statute_id)
        if blob is None:
            return None
        work = USOriginatingWorkId(
            work_ref=mapping.source_statute_id,
            source_artifact_id=mapping.source_statute_id,
            source_digest="sha256:" + hashlib.sha256(blob).hexdigest(),
        )
        work_cache[mapping.source_statute_id] = work
        return work

    def mapping_key(mapping: USActSectionReferenceMapping) -> str:
        return (
            f"{mapping.source_statute_id}:{mapping.source_instruction_id}:"
            f"{mapping.act_section}:{mapping.target}"
        )

    # First collect the source-owned mapping candidates for each operation.  A
    # one-to-many association is intentionally unresolved: choosing one Act
    # section would erase a codification branch.
    mapping_candidates_by_operation: dict[
        str, list[USActSectionReferenceMapping]
    ] = {}
    for mapping in mappings:
        for operation_id in mapping.operation_ids:
            mapping_candidates_by_operation.setdefault(operation_id, []).append(mapping)

    claims: list[USCodificationWitnessClaim] = []
    coordinates: dict[str, USUnderlyingActCoordinate] = {}
    relations: list[USCodificationRelation] = []
    unresolved: list[str] = []
    claimed_mapping_keys: set[str] = set()
    selected_operations: dict[str, LegalOperation] = {}

    for mapping in mappings:
        key = mapping_key(mapping)
        work = work_for(mapping)
        witness = (
            NonPositiveTargetWitness(
                resolve_status=NonPositiveResolveStatus.HREF,
                rule_id=mapping.rule_id,
                address=mapping.target,
                target_phrase=mapping.source_text,
            )
            if work is not None
            else None
        )
        if not mapping.operation_ids or work is None:
            unresolved.append(key)
        elif any(
            len(operation_members.get(operation_id, ())) != 1
            for operation_id in mapping.operation_ids
        ):
            unresolved.append(key)
        elif any(
            not (
                (source := operation_members[operation_id][0].source) is not None
                and source.statute_id == mapping.source_statute_id
            )
            for operation_id in mapping.operation_ids
        ):
            unresolved.append(key)
        elif any(
            len(mapping_candidates_by_operation.get(operation_id, ())) != 1
            for operation_id in mapping.operation_ids
        ):
            unresolved.append(key)
        else:
            for operation_id in mapping.operation_ids:
                operation = operation_members[operation_id][0]
                selected_operations[operation_id] = operation
                claim = USCodificationWitnessClaim(
                    operation_id=operation_id,
                    originating_work=work,
                    act_key=mapping.source_statute_id,
                    act_section=mapping.act_section,
                    source_citation=mapping.source_text,
                    nonpositive=witness,
                    valid_from=operation.source.effective if operation.source else "",
                    valid_until=operation.source.expires if operation.source else "",
                )
                claims.append(claim)
            claimed_mapping_keys.add(key)

        if work is not None and key not in claimed_mapping_keys:
            relations.append(
                relation_from_nonpositive_witness(
                    work,
                    witness
                    or NonPositiveTargetWitness(
                        resolve_status=NonPositiveResolveStatus.UNMAPPED,
                        rule_id=mapping.rule_id,
                        address=None,
                        target_phrase=mapping.source_text,
                    ),
                    act_key=mapping.source_statute_id,
                    act_section=mapping.act_section,
                )
            )

    # Claims are operation-keyed; duplicate mappings for one operation are
    # withheld above, so a coordinate cannot be selected by iteration order.
    for claim in claims:
        coordinates[claim.operation_id] = claim.coordinate()
        relations.append(claim.relation())
    relation_by_id = {relation.relation_id: relation for relation in relations}
    relation_ledger: USCodificationRelationLedger = build_us_codification_relation_ledger(
        tuple(relation_by_id.values())
    )
    selected = tuple(
        selected_operations[operation_id]
        for operation_id in sorted(selected_operations)
    )
    underlying_replay = build_us_underlying_act_replay(
        selected,
        {operation_id: coordinate for operation_id, coordinate in coordinates.items()},
    )
    join = USCodificationSourceJoin(
        claims=tuple(claims),
        underlying_replay=underlying_replay,
        relation_ledger=relation_ledger,
        operation_coordinates=tuple(
            sorted(coordinates.items(), key=lambda item: item[0])
        ),
    )
    return join, tuple(sorted(set(unresolved)))


@dataclass(frozen=True, slots=True)
class USDryRunDuplicateSectionWitness:
    """Typed source-shape witness for one duplicate annual-edition label.

    Duplicate labels are retained as evidence rather than collapsed into one
    dictionary entry.  ``edition_year`` identifies the source document carrying
    the ambiguity and ``candidate_text_lengths`` preserves a bounded, re-runnable
    witness without copying the full oracle bodies into every report row.
    """

    section_key: str
    edition_year: str
    candidate_text_lengths: tuple[int, ...]
    rule_id: str = US_DRY_RUN_RESIDUAL_ORACLE_DUPLICATE_SECTION_LABEL_RULE_ID

    @property
    def candidate_count(self) -> int:
        return len(self.candidate_text_lengths)

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "section_key": self.section_key,
            "edition_year": self.edition_year,
            "candidate_count": self.candidate_count,
            "candidate_text_lengths": list(self.candidate_text_lengths),
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class USDryRunSectionPartition:
    """Disjoint ownership of oracle-changed sections for one dry-run report.

    Several dry-run evidence lanes intentionally overlap: a section can have a
    deferred op refusal while another op composes it, and a section can have a
    row-level oracle-suspect residual while the temporal lane also mentions it.
    Those lanes are evidence, not competing counts.  This carrier applies the
    explicit reporting precedence documented in :meth:`section_partition` and
    keeps every changed section owned by one disposition (or by the typed
    ``unclassified`` residual).
    """

    changed: frozenset[str]
    agreement: frozenset[str]
    lawvm_wrong: frozenset[str]
    oracle_suspect: frozenset[str]
    missing_source: frozenset[str]
    sunset_reversion: frozenset[str]
    deferred_op: frozenset[str]
    unclassified: frozenset[str]
    # Evidence lanes that mentioned a section already owned by a stronger lane.
    # These are observations, not additional population counts.
    shadowed_deferred: frozenset[str] = frozenset()
    shadowed_sunset: frozenset[str] = frozenset()
    overlapping_row_dispositions: frozenset[str] = frozenset()

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "changed": sorted(self.changed),
            "agreement": sorted(self.agreement),
            "lawvm_wrong": sorted(self.lawvm_wrong),
            "oracle_suspect": sorted(self.oracle_suspect),
            "missing_source": sorted(self.missing_source),
            "sunset_reversion": sorted(self.sunset_reversion),
            "deferred_op": sorted(self.deferred_op),
            "unclassified": sorted(self.unclassified),
            "shadowed_deferred": sorted(self.shadowed_deferred),
            "shadowed_sunset": sorted(self.shadowed_sunset),
            "overlapping_row_dispositions": sorted(self.overlapping_row_dispositions),
            "rule_id": US_DRY_RUN_SECTION_PARTITION_OVERLAP_RULE_ID,
        }


@dataclass(frozen=True)
class USDryRunRefusal:
    """A typed refusal for one op (no materialization performed)."""

    op_id: str
    rule_id: str
    message: str
    target_address: str = ""
    detail: Mapping[str, Any] = field(default_factory=dict)

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "op_id": self.op_id,
            "rule_id": self.rule_id,
            "message": self.message,
            "target_address": self.target_address,
            "detail": dict(self.detail),
        }


@dataclass(frozen=True)
class USDryRunTargetRecovery:
    """One target-resolution recovery observation (AGENTS.md §0 typed emission).

    Witness-anchored audit row for a target-resolution recovery in
    :func:`_locate_subsection_text_resolved`: either a bare-leaf target resolved
    by a unique suffix, or a unique source path matched after label identity
    normalization (for example source ``(J)`` vs typed ``subparagraph:j``).
    The recovery is non-blocking (materialization proceeds) and non-authoritative
    (the dry-run is ``effect_execution_authorization=False`` always); this row
    only makes the heuristic visible so a reviewer can audit any agreement that
    depended on a recovery.

    ``target_segments`` is what the lowerer emitted. ``resolved_node_segments``
    is the source-tree node the materializer resolved to (including any recovered
    ancestor or source marker spelling).
    """

    op_id: str
    target_address: str
    target_segments: tuple[tuple[str, str], ...]
    resolved_node_segments: tuple[tuple[str, str], ...]
    rule_id: str = US_DRY_RUN_RECOVERED_BARE_LEAF_TARGET_VIA_UNIQUE_SUFFIX_RULE_ID
    family: str = "target_resolution_recovery"

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "op_id": self.op_id,
            "rule_id": self.rule_id,
            "target_address": self.target_address,
            "target_segments": [[k, v] for k, v in self.target_segments],
            "resolved_node_segments": [[k, v] for k, v in self.resolved_node_segments],
            "family": self.family,
        }


def _deduplicate_target_recovery_observations(
    recoveries: Sequence[USDryRunTargetRecovery],
) -> tuple[USDryRunTargetRecovery, ...]:
    """Keep one row per exact typed recovery witness, preserving source order.

    The materializer may visit the same resolved node through both its running
    node and running subtree lookup.  Those visits carry the same operation,
    target, resolved path, and rule, so treating them as separate source
    occurrences would violate evidence-row identity.  This is an observation
    projection only; legal state and replay authority are untouched.
    """

    return tuple(dict.fromkeys(recoveries))


@dataclass(frozen=True, slots=True)
class USDryRunMigrationObservation:
    """One typed same-wave renumber crosswalk observation.

    The section-text materializer has no duplicate-address slot. When a
    redesignation temporarily lands on an occupied destination, the source
    identity is carried as a pending crosswalk until the incumbent destination
    moves. This row makes that carrier visible; it never authorizes replay or
    resolves an ambiguous target by itself.
    """

    op_id: str
    from_address: str
    to_address: str
    state: str
    rule_id: str
    family: str = "migration"

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "op_id": self.op_id,
            "from_address": self.from_address,
            "to_address": self.to_address,
            "state": self.state,
            "rule_id": self.rule_id,
            "family": self.family,
        }


@dataclass(frozen=True)
class USDryRunTextAnchorRecovery:
    """One text-anchor recovery observation (AGENTS.md §0 typed emission)."""

    op_id: str
    target_address: str
    original_match_text: str
    recovered_match_text: str
    reason_code: str
    family: str = "text_anchor_recovery"
    rule_id: str = US_DRY_RUN_RECOVERED_TEXT_ANCHOR_ARTICLE_VARIANT_RULE_ID

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "op_id": self.op_id,
            "rule_id": self.rule_id,
            "target_address": self.target_address,
            "original_match_text": self.original_match_text,
            "recovered_match_text": self.recovered_match_text,
            "reason_code": self.reason_code,
            "family": self.family,
        }


@dataclass(frozen=True, slots=True)
class USDryRunIdempotentTextInsertObservation:
    """One typed no-op observation for an already-present text insertion.

    This carrier is emitted only when the lowerer has already classified the op as
    one of the bounded insert-after/before families and the resolved target node
    contains the exact inserted suffix/prefix at the unique anchor.  It does not
    broaden target scope or repair arbitrary text; it keeps a source-faithful
    duplicate instruction visible while preventing a second copy from being
    composed.
    """

    op_id: str
    target_address: str
    anchor_text: str
    inserted_text: str
    direction: str
    family: str = "idempotent_text_insert"
    rule_id: str = US_DRY_RUN_IDEMPOTENT_TEXT_INSERT_ALREADY_PRESENT_RULE_ID

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "op_id": self.op_id,
            "rule_id": self.rule_id,
            "target_address": self.target_address,
            "anchor_text": self.anchor_text,
            "inserted_text": self.inserted_text,
            "direction": self.direction,
            "family": self.family,
        }


@dataclass(frozen=True, slots=True)
class USDryRunInsertAfterUnlabeledTailObservation:
    """One typed structural splice before a source-tree flush node.

    The boundary is derived from the typed before-edition split: the anchor's
    structural span ends before one or more unlabeled flush descendants, whose
    exact live text is carried as a witness.  This is an evidence lane only; it
    never grants replay authority or broadens the named anchor.
    """

    op_id: str
    target_address: str
    anchor_address: str
    inserted_text: str
    preserved_tail: str
    family: str = "structural_insert_after_unlabeled_tail"
    rule_id: str = US_DRY_RUN_INSERT_AFTER_NODE_BEFORE_UNLABELED_TAIL_RULE_ID

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "op_id": self.op_id,
            "rule_id": self.rule_id,
            "target_address": self.target_address,
            "anchor_address": self.anchor_address,
            "inserted_text": self.inserted_text,
            "preserved_tail": self.preserved_tail,
            "family": self.family,
        }


@dataclass(frozen=True, slots=True)
class USDryRunStructuralProjection:
    """One source-owned structural projection observation.

    The section-text surface preserves a run-in ancestor marker that is present
    in the before-edition node span but omitted from a child replacement payload.
    This is a projection observation only; it never changes the typed operation
    or authorizes legal-state replay.
    """

    op_id: str
    target_address: str
    preserved_prefix: str
    payload_marker: str
    mode: str = "run_in_parent_marker"
    source_parent_path: tuple[tuple[str, str], ...] = ()
    family: str = "structural_projection"
    rule_id: str = US_DRY_RUN_PRESERVED_RUN_IN_PARENT_MARKER_RULE_ID

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "op_id": self.op_id,
            "rule_id": self.rule_id,
            "target_address": self.target_address,
            "preserved_prefix": self.preserved_prefix,
            "payload_marker": self.payload_marker,
            "mode": self.mode,
            "source_parent_path": [[k, v] for k, v in self.source_parent_path],
            "family": self.family,
        }


@dataclass(frozen=True, slots=True)
class USDryRunSectionCatchlineProjection:
    """One typed body-surface projection for a flattened section payload.

    The operation remains source-faithful; this observation records that the
    materializer removed only the matching section catchline after a structural
    body marker was proven.  It is evidence on the projection plane, never
    replay authorization.
    """

    op_id: str
    target_address: str
    section_number: str
    catchline_text: str
    body_marker: str
    mode: str = "flattened_marker"
    family: str = "section_catchline_body_projection"
    rule_id: str = US_DRY_RUN_SECTION_CATCHLINE_BODY_PROJECTION_RULE_ID

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "op_id": self.op_id,
            "target_address": self.target_address,
            "section_number": self.section_number,
            "catchline_text": self.catchline_text,
            "body_marker": self.body_marker,
            "mode": self.mode,
            "family": self.family,
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class USDryRunHeadingProjection:
    """One typed heading-only finding carried to the comparison surface.

    The lowerer deliberately withholds heading-only surgery from the body-text
    operation waist.  This witness keeps the source finding and its exact quoted
    operands visible, and lets the row classifier distinguish that capability gap
    from a wrong materialization of the body operations that did land.
    """

    section_key: str
    source_instruction_id: str
    source_rule_id: str
    old_text: str
    new_text: str
    raw_text: str
    family: str = "heading_projection"

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "section_key": self.section_key,
            "source_instruction_id": self.source_instruction_id,
            "source_rule_id": self.source_rule_id,
            "old_text": self.old_text,
            "new_text": self.new_text,
            "raw_text": self.raw_text,
            "family": self.family,
        }


@dataclass(frozen=True, slots=True)
class USDryRunOracleEditorialFinding:
    """One source-note witness for an oracle-side probable-intent projection.

    The finding carries the bounded note snippet and the typed source operation
    ids that the note matches.  It is comparison evidence only: the dry-run gate
    remains closed and no additional text replacement is admitted.
    """

    section_key: str
    operation_ids: tuple[str, ...]
    note_head: str
    note_text: str
    rule_id: str = US_DRY_RUN_RESIDUAL_ORACLE_PROBABLE_INTENT_SUBSTITUTION_RULE_ID
    family: str = "oracle_editorial_projection"

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "section_key": self.section_key,
            "operation_ids": list(self.operation_ids),
            "note_head": self.note_head,
            "note_text": self.note_text,
            "rule_id": self.rule_id,
            "family": self.family,
        }


@dataclass(frozen=True)
class USDryRunReport:
    """Section-level dry-run report for one (before-edition, PL window) pair.

    ``effect_execution_authorization`` is ``False`` always; this is the dry-run gate. The report
    carries the per-section rows, typed refusals, the changed-section mutation
    boundary, and the witness-anchored coverage north-star.
    """

    title: int
    before_year: str
    after_year: str
    statute_ids: tuple[str, ...]
    rows: tuple[USDryRunSectionRow, ...]
    refusals: tuple[USDryRunRefusal, ...]
    oracle_changed_sections: tuple[str, ...]
    claimed_sections: tuple[str, ...]
    boundary_proof: MutationBoundaryProof
    # Operation-level source footing copied from the typed lowerer operations.
    # This is evidence only; it never grants replay authority and it lets the
    # measurement/evidence planes account for source spans without re-scanning
    # raw Public Law text after lowering.
    source_occurrences: tuple[USDryRunSourceOccurrence, ...] = ()
    # Every lowering-stage amendatory finding remains visible even when it does
    # not belong to one of the dry-run's specialized comparison lanes below.
    # This is evidence only; an ordinary finding never grants replay authority.
    lowering_findings: tuple[USAmendatoryFinding, ...] = ()
    # Typed source chapeau mappings used by the Act-relative codification
    # projection lane. Keep them at the dry-run waist so the row rule remains
    # auditable without re-running lowering or consulting leaf raw text.
    act_section_reference_mappings: tuple[USActSectionReferenceMapping, ...] = ()
    # Stage 8 source-to-state join. Only mappings carrying an explicit
    # operation association enter the underlying-Act replay account; all other
    # mappings remain projection relations and are named in the unresolved list.
    # This carrier is evidence-only and never grants replay authority.
    codification_source_join: USCodificationSourceJoin | None = None
    codification_unresolved_mapping_ids: tuple[str, ...] = ()
    # F2: temporal sunset reclassification of otherwise-missing_source sections
    # and source-proven claimed temporary overlays.
    # ``sunset_reversions`` maps a section_key ("11:109") to its temporal witness;
    # ``sunset_findings`` carries ambiguous temporal residuals (no reversion claim).
    sunset_reversions: tuple[SunsetClassification, ...] = ()
    sunset_findings: tuple[SunsetFinding, ...] = ()
    # Stage 7 overlay fold: one point-in-time selection for each proven sunset
    # classification.  ``WITHHELD`` is an explicit residual when the detector
    # lacks a source-proven permanent background or expiry coordinate; it never
    # synthesizes legal state from the after edition.
    sunset_overlay_materializations: tuple[USOverlayMaterialization, ...] = ()
    # Conserved temporal disposition for every lowered source operation.  This
    # is an evidence/account plane carrier; the existing dry-run temporal guard
    # and ordering admission remain the replay boundary.
    temporal_account: USTemporalAccount | None = None
    # Minimal adapters can repeat one typed operation identity while expanding
    # several source rows.  Preserve that source-shape pathology explicitly;
    # the temporal account itself is keyed by stable operation identity.
    temporal_duplicate_operation_ids: tuple[str, ...] = ()
    # Owned target-resolution recoveries (AGENTS.md §0 typed emission, family
    # ``target_resolution_recovery``): one row per op whose bare-leaf sub-section
    # target was resolved via the suffix-match fallback in
    # :func:`_locate_subsection_text`. Carries the witness (target + resolved
    # segments). Non-blocking and non-authoritative (the dry-run surface stays
    # ``effect_execution_authorization=False``); surfaced for audit only.
    target_recoveries: tuple[USDryRunTargetRecovery, ...] = ()
    # Exact duplicate recovery visits are collapsed at the production report
    # boundary, but their count remains visible so the accounting normalization
    # cannot become a silent drop.
    target_recovery_duplicate_count: int = 0
    # Typed same-wave RENUMBER crosswalk observations. A pending destination is
    # activated only after its incumbent address is moved; this lane is evidence
    # and remains non-authoritative while the dry-run gate is closed.
    migration_observations: tuple[USDryRunMigrationObservation, ...] = ()
    # Owned text-anchor recoveries (AGENTS.md §0 typed emission): one row per op
    # whose quoted anchor was absent exactly but had a unique, witnessed
    # source-text variant in the located target node. Non-authoritative; surfaced
    # for audit only.
    text_anchor_recoveries: tuple[USDryRunTextAnchorRecovery, ...] = ()
    # Typed source-witnessed no-op observations for insert-family operations whose
    # exact inserted operand is already present at the unique anchor.  This is an
    # evidence lane only; the dry-run gate remains closed.
    idempotent_text_insertions: tuple[USDryRunIdempotentTextInsertObservation, ...] = ()
    # Typed source-tree boundary observations for structural INSERT_NODE_AFTER ops
    # whose anchor is followed by an unlabeled flush node.  Evidence only; the
    # dry-run gate remains closed.
    insert_after_tail_observations: tuple[USDryRunInsertAfterUnlabeledTailObservation, ...] = ()
    # Source-owned run-in marker projections used by child structural replaces.
    structural_projections: tuple[USDryRunStructuralProjection, ...] = ()
    # Source-owned body-surface projections for flattened whole-section
    # catchlines.  These observations are evidence only; they never authorize
    # replay or mutate the typed operation payload.
    section_catchline_projections: tuple[USDryRunSectionCatchlineProjection, ...] = ()
    # Typed heading-only findings held out by the body-text waist.  These are
    # comparison witnesses only; they never authorize heading mutation.
    heading_projections: tuple[USDryRunHeadingProjection, ...] = ()
    # Typed OLRC note witnesses for probable-intent substitutions.  These are
    # comparison-only oracle projections; they never authorize source mutation.
    oracle_editorial_findings: tuple[USDryRunOracleEditorialFinding, ...] = ()
    # Source-shape witnesses for duplicate annual-edition section labels.  The
    # section-text maps retain their historical comparison projection, but every
    # duplicate candidate is surfaced here so no label disappears silently.
    duplicate_section_witnesses: tuple[USDryRunDuplicateSectionWitness, ...] = ()
    # Observation-only hierarchical ClauseAST shadows built from the incumbent
    # typed amendatory reports.  This carrier never authorizes replay and is
    # intentionally absent for minimal report doubles used by adapter tests.
    clause_ast_shadows: tuple[ClauseASTShadowResult, ...] = ()
    # task #105: same-moment cross-act conflict findings from the unified ordering
    # kernel. A blocking ``CompileAdjudication`` (kind
    # ``us_same_moment_cross_act_incompatible_payload_ambiguous``) is emitted
    # whenever two affecting acts change the SAME section at the SAME applied
    # moment (``effective or enacted``) with incompatible whole-target payloads —
    # a collision the prior ``(enacted_date, statute_id)`` application order
    # silently resolved by iteration with zero finding. The finding is retained
    # as evidence, while unresolved participants are also conserved as blocking
    # refusals before they reach the section materializer.
    same_moment_findings: tuple[CompileAdjudication, ...] = ()
    # F3 (lowering-time deferral): section keys ("35:103") whose future-effective
    # whole-section/whole-chapter "amended to read as follows" rewrite was WITHHELD
    # at LOWERING time as a ``deferred_amend_to_read`` finding (never a lowered op the
    # dry-run temporal guard could refuse). The OLRC pre-incorporates that future body
    # into the after edition, so a composed-vs-oracle mismatch on such a section is F3
    # OLRC pre-dating (``deferred_op``), not ``lawvm_wrong``. Folded into
    # :meth:`deferred_op_section_keys` so the ROW typing and the north-star count use
    # ONE deferred set (they must reconcile, else the residue leaks to unclassified).
    lowering_deferred_sections: tuple[str, ...] = ()
    # Sections whose lowerer emitted a typed sentence-position surgery finding.
    # The section-text dry-run surface cannot locate "the third sentence" /
    # "between the third and fourth sentences" without a sentence-ordinal legal
    # op, so a same-section oracle-changed mismatch is a source/lowering
    # capability gap, not a wrong landed text op.
    lowering_sentence_strike_sections: tuple[str, ...] = ()
    effect_execution_authorization: bool = False

    def clause_ast_shadow_census(self) -> ClauseASTShadowCensus:
        """Return the closed source-tree/parity census for this report.

        The census is recomputed from the typed shadow carriers.  It does not
        inspect raw Public Law bytes or alter the incumbent dry-run result.
        """

        return ClauseASTShadowCensus.from_shadows(self.clause_ast_shadows)

    def clause_ast_shadow_gate(
        self,
        *,
        minimum_unique_occurrences: int = 100,
        required_resolution_percent: int = 95,
    ) -> ClauseASTShadowGate:
        """Evaluate the held-out ClauseAST gate over this production report.

        The caller supplies the held-out sample policy explicitly.  The report
        method only projects its already-owned shadow census into the typed gate;
        it never re-scans Public Law bytes or promotes the shadow into replay.
        """

        return evaluate_clause_ast_shadow_gate(
            self.clause_ast_shadow_census(),
            minimum_unique_occurrences=minimum_unique_occurrences,
            required_resolution_percent=required_resolution_percent,
        )

    def sunset_reversion_section_keys(self) -> frozenset[str]:
        return frozenset(f"{self.title}:{c.section}" for c in self.sunset_reversions)

    def deferred_op_section_keys(self) -> frozenset[str]:
        """Sections whose on-target ops were deferred (future-effective).

        These are NOT missing_source: LawVM lowered/recognized the right amendment
        but the after-edition cutoff precedes its statutory effective date. If the
        OLRC's after-edition text already reflects the deferred amendment, the gap is
        OLRC editorial pre-dating, not a missing amendment. Two channels feed this:
        an op REFUSED on temporal grounds in the dry-run (the classic path), and an
        amend-to-read rewrite deferred at LOWERING time (``lowering_deferred_sections``,
        which never became a refusable op).
        """
        title_prefix = f"{self.title}:"
        # A report is title-scoped.  Refusals are still retained verbatim in the
        # report, but a malformed/foreign target must not inflate this title's
        # section population (the old projection admitted every ``title:N`` it
        # saw).  Lowering-time keys are already canonical ``title:section`` keys;
        # retain only this report's title for the same reason.
        keys: set[str] = {
            key
            for key in self.lowering_deferred_sections
            if key.startswith(title_prefix)
        }
        for ref in self.refusals:
            if ref.rule_id != US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID:
                continue
            ta = ref.target_address
            if "/section:" not in ta:
                continue
            parts = ta.split("/", 2)
            # "title:N/section:S[/sub]" -> title=N, section=S
            title_val = ""
            sec_val = ""
            for p in parts[:3]:
                if p.startswith("title:"):
                    title_val = p[6:]
                elif p.startswith("section:"):
                    sec_val = p[8:].split("/", 1)[0]
                    break
            if title_val == str(self.title) and sec_val:
                keys.add(f"{title_val}:{sec_val}")
        return frozenset(keys)

    # --- agreement / residual partitions -------------------------------------

    def agreeing_rows(self) -> tuple[USDryRunSectionRow, ...]:
        return tuple(r for r in self.rows if r.row_status is USDryRunRowStatus.AGREE)

    def residual_rows(self) -> tuple[USDryRunSectionRow, ...]:
        return tuple(r for r in self.rows if r.row_status is not USDryRunRowStatus.AGREE)

    def agreeing_sections(self) -> tuple[str, ...]:
        # Distinct sections materialized in agreement with the oracle after-text.
        return tuple(sorted({r.section_key for r in self.agreeing_rows()}))

    def section_partition(self) -> USDryRunSectionPartition:
        """Assign each oracle-changed section to one disjoint disposition.

        The raw report deliberately carries independent evidence lanes.  This
        method is the single accounting boundary that turns those lanes into a
        population partition.  Precedence is explicit and deterministic:

        ``agreement`` > row ``lawvm_wrong`` > ``sunset_reversion`` >
        ``deferred_op`` (row or temporal refusal) > row ``oracle_suspect`` >
        row ``missing_source`` > row ``unclassified`` > unclaimed
        ``missing_source``.  Shadowed temporal lanes remain on the carrier as
        observations; they never add a second population count.  The specific
        temporal proof therefore remains visible even when a generic row
        residual also mentions the same section.
        """
        changed = frozenset(self.oracle_changed_sections)
        agreement = frozenset(
            section for section in self.agreeing_sections() if section in changed
        )

        row_dispositions: dict[str, set[str]] = {}
        for row in self.residual_rows():
            if row.section_key not in changed:
                continue
            row_dispositions.setdefault(row.section_key, set()).add(row.disposition)

        overlapping_row_dispositions = frozenset(
            section
            for section, dispositions in row_dispositions.items()
            if len({d for d in dispositions if d}) > 1
        )

        row_lawvm_wrong = {
            section
            for section, dispositions in row_dispositions.items()
            if dispositions & {DISPOSITION_LAWVM_WRONG, DISPOSITION_OVER_MATERIALIZED}
        }
        row_oracle_suspect = {
            section
            for section, dispositions in row_dispositions.items()
            if DISPOSITION_ORACLE_SUSPECT in dispositions
        }
        row_missing_source = {
            section
            for section, dispositions in row_dispositions.items()
            if DISPOSITION_MISSING_SOURCE in dispositions
        }
        row_deferred = {
            section
            for section, dispositions in row_dispositions.items()
            if DISPOSITION_DEFERRED_OP in dispositions
        }
        known_dispositions = {
            DISPOSITION_LAWVM_WRONG,
            DISPOSITION_OVER_MATERIALIZED,
            DISPOSITION_ORACLE_SUSPECT,
            DISPOSITION_MISSING_SOURCE,
            DISPOSITION_DEFERRED_OP,
        }
        row_unclassified = {
            section
            for section, dispositions in row_dispositions.items()
            if not dispositions or any(d not in known_dispositions for d in dispositions)
        }

        sunset_candidates = set(self.sunset_reversion_section_keys()) & set(changed)
        deferred_candidates = set(self.deferred_op_section_keys()) & set(changed)

        # A section with several residual rows is still one section.  Apply the
        # strongest typed witness first: a concrete replay defect remains
        # billable, a direct sunset/deferred temporal proof beats a generic
        # oracle-suspect row, and only then do the ordinary row dispositions win.
        occupied = set(agreement)
        lawvm_wrong = frozenset(row_lawvm_wrong - occupied)
        occupied |= set(lawvm_wrong)
        sunset_reversion = frozenset(sunset_candidates - occupied)
        occupied |= set(sunset_reversion)
        deferred_op = frozenset(
            (row_deferred | deferred_candidates) - occupied
        )
        occupied |= set(deferred_op)
        oracle_suspect = frozenset(row_oracle_suspect - occupied)
        occupied |= set(oracle_suspect)
        missing_source = frozenset(row_missing_source - occupied)
        occupied |= set(missing_source)
        unclassified = frozenset(row_unclassified - occupied)
        occupied |= set(unclassified)

        claimed = set(self.claimed_sections)
        remaining = set(changed) - occupied
        # An unclaimed oracle change is the source-footing gap.  A claimed
        # section with no typed disposition is a different, explicit residual;
        # never silently classify it as a missing source.
        missing_source = frozenset(set(missing_source) | (remaining - claimed))
        unclassified = frozenset(set(unclassified) | (remaining & claimed))

        shadowed_sunset = frozenset(sunset_candidates - set(sunset_reversion))
        shadowed_deferred = frozenset(deferred_candidates - set(deferred_op))
        return USDryRunSectionPartition(
            changed=changed,
            agreement=agreement,
            lawvm_wrong=lawvm_wrong,
            oracle_suspect=oracle_suspect,
            missing_source=missing_source,
            sunset_reversion=sunset_reversion,
            deferred_op=deferred_op,
            unclassified=unclassified,
            shadowed_deferred=shadowed_deferred,
            shadowed_sunset=shadowed_sunset,
            overlapping_row_dispositions=overlapping_row_dispositions,
        )

    # --- witness-anchored north-star -----------------------------------------

    def north_star(self) -> dict[str, Any]:
        """Denominator = oracle changed-section count (a fact of the source);
        numerator = sections we materialized in agreement. Monotone coverage."""
        partition = self.section_partition()
        denom = len(partition.changed)
        numer = len(partition.agreement)
        return {
            "oracle_changed_section_count": denom,
            "sections_materialized_in_agreement": numer,
            "coverage_fraction": (numer / denom) if denom else None,
            "claimed_section_count": len(self.claimed_sections),
            "missing_source_sections": sorted(partition.missing_source),
            "missing_source_section_count": len(partition.missing_source),
            "sunset_reversion_sections": sorted(partition.sunset_reversion),
            "sunset_reversion_section_count": len(partition.sunset_reversion),
            "deferred_op_sections": sorted(partition.deferred_op),
            "deferred_op_section_count": len(partition.deferred_op),
            "unclassified_sections": sorted(partition.unclassified),
            "unclassified_section_count": len(partition.unclassified),
        }

    def agreement_surface(self) -> dict[str, Any]:
        """Project per-section rows into a typed agreement surface (core reuse)."""
        residuals: list[AgreementResidual] = []
        for row in self.rows:
            match row.row_status:
                case USDryRunRowStatus.AGREE:
                    is_agreement = True
                case USDryRunRowStatus.RESIDUAL:
                    is_agreement = False
                case _ as unreachable:
                    assert_never(unreachable)
            if is_agreement:
                residuals.append(
                    AgreementResidual(
                        residual_id=f"us:{self.title}:{row.section_key}:{row.op_id}:agrees",
                        jurisdiction="us",
                        agreement_surface=_AGREEMENT_SURFACE,
                        family="agreement",
                        agreement_residual_status="agrees",
                        owner_phase=_OWNER_PHASE,
                        rule_id=row.rule_id,
                        source_artifact_id=row.op_id,
                        replay_count=1,
                        oracle_count=1,
                        safe_default="classify_dry_run_agreement_without_authorizing_replay",
                        forbidden_shortcuts=(
                            "dry_run_agreement_as_replay_authorization",
                            "oracle_after_text_as_source_truth",
                        ),
                        detail={"target_address": row.target_address, "section_key": row.section_key},
                    )
                )
            else:
                residuals.append(
                    AgreementResidual(
                        residual_id=f"us:{self.title}:{row.section_key}:{row.op_id}:residual",
                        jurisdiction="us",
                        agreement_surface=_AGREEMENT_SURFACE,
                        family=_residual_family(row.disposition),
                        agreement_residual_status="residual",
                        owner_phase=_OWNER_PHASE,
                        rule_id=row.rule_id,
                        source_artifact_id=row.op_id,
                        replay_count=1,
                        oracle_count=1 if row.oracle_changed else 0,
                        safe_default="keep_dry_run_residual_visible_without_repairing_to_oracle",
                        forbidden_shortcuts=(
                            "dry_run_residual_repaired_to_oracle",
                            "oracle_after_text_as_source_truth",
                        ),
                        detail={
                            "target_address": row.target_address,
                            "section_key": row.section_key,
                            "disposition": row.disposition,
                        },
                    )
                )
        # The honest lowering gap: oracle changed a section we never claimed —
        # UNLESS the temporal layer reclassifies it as a sunset reversion (F2),
        # or a deferred-op refusal proves the amendment was lowered but refused on
        # temporal grounds (the OLRC editorially pre-dated a future-effective
        # amendment's text into the consolidation before its effective date).
        claimed = set(self.claimed_sections)
        sunset_keys = self.sunset_reversion_section_keys()
        sunset_by_key = {
            f"{self.title}:{c.section}": c for c in self.sunset_reversions
        }
        # Sections whose only on-target ops were deferred (the OLRC editorially
        # pre-dated their future-effective text into the consolidation before
        # the effective date). Not missing_source: reclassify to oracle_suspect.
        deferred_sections = self.deferred_op_section_keys()
        for section_key in self.oracle_changed_sections:
            if section_key in claimed:
                continue
            if section_key in sunset_keys:
                # F2: the change is the expiry of a temporary provision reverting
                # to the prior permanent form, not a missing amendment. Carry the
                # temporal witness; never repair to the oracle, replay stays off.
                witness = sunset_by_key[section_key].witness
                residuals.append(
                    AgreementResidual(
                        residual_id=f"us:{self.title}:{section_key}:sunset_reversion",
                        jurisdiction="us",
                        agreement_surface=_AGREEMENT_SURFACE,
                        family="temporal_mismatch",
                        agreement_residual_status="residual",
                        owner_phase=_OWNER_PHASE,
                        rule_id=US_SUNSET_REVERSION_RULE_ID,
                        source_artifact_id=f"{self.title}:{section_key}",
                        replay_count=0,
                        oracle_count=1,
                        safe_default="classify_sunset_reversion_without_authorizing_temporal_replay",
                        forbidden_shortcuts=(
                            "sunset_reversion_as_replay_authorization",
                            "oracle_after_text_as_source_truth",
                        ),
                        detail={
                            "section_key": section_key,
                            "disposition": DISPOSITION_SUNSET_REVERSION,
                            "sunset_date": witness.sunset_date,
                            "reverts_to_edition_year": witness.reverts_to_edition_year,
                            "note_head": witness.note_head,
                        },
                    )
                )
                continue
            if section_key in deferred_sections:
                # The amendment was lowered but the after-edition cutoff preceded
                # its statutory effective date; the OLRC editorially pre-dated the
                # amendment's text into the consolidation anyway. Not a missing
                # amendment — an editorial-on-the-oracle misclassification.
                residuals.append(
                    AgreementResidual(
                        residual_id=f"us:{self.title}:{section_key}:deferred_inflated",
                        jurisdiction="us",
                        agreement_surface=_AGREEMENT_SURFACE,
                        family="oracle_editorial_pathology",
                        agreement_residual_status="residual",
                        owner_phase=_OWNER_PHASE,
                        rule_id=US_DRY_RUN_DEFERRED_OP_INFLATED_AS_MISSING_SOURCE_RULE_ID,
                        source_artifact_id=f"{self.title}:{section_key}",
                        replay_count=0,
                        oracle_count=1,
                        safe_default="classify_deferred_op_as_oracle_suspect_without_authorizing_replay",
                        forbidden_shortcuts=(
                            "deferred_op_as_missing_source_gap",
                            "oracle_after_text_as_source_truth",
                        ),
                        detail={"section_key": section_key, "disposition": DISPOSITION_ORACLE_SUSPECT},
                    )
                )
                continue
            residuals.append(
                AgreementResidual(
                    residual_id=f"us:{self.title}:{section_key}:missing_source",
                    jurisdiction="us",
                    agreement_surface=_AGREEMENT_SURFACE,
                    family="source_footing_gap",
                    agreement_residual_status="residual",
                    owner_phase=_OWNER_PHASE,
                    rule_id=US_DRY_RUN_RESIDUAL_ORACLE_CHANGED_NOT_CLAIMED_RULE_ID,
                    source_artifact_id=f"{self.title}:{section_key}",
                    replay_count=0,
                    oracle_count=1,
                    safe_default="keep_missing_source_gap_visible_without_inventing_an_op",
                    forbidden_shortcuts=(
                        "missing_source_gap_as_replay_bug",
                        "oracle_after_text_as_source_truth",
                    ),
                    detail={"section_key": section_key, "disposition": DISPOSITION_MISSING_SOURCE},
                )
            )
        denom = len(self.oracle_changed_sections)
        numer = len(
            {s for s in self.agreeing_sections() if s in set(self.oracle_changed_sections)}
        )
        surface = agreement_surface_from_residuals(
            tuple(residuals),
            jurisdiction="us",
            agreement_surface=_AGREEMENT_SURFACE,
            materialization_id=f"us_dry_run:title{self.title}:{self.before_year}->{self.after_year}",
            comparison_target_id=f"us_usc_after_edition:title{self.title}:{self.after_year}",
            comparison_kind="dry_run_after_section_text_vs_usc_annual_edition",
            materialization_kind="proposed_future_branch",
            comparison_materialization_kind="official_consolidation_view",
            exact_ratio=(numer / denom) if denom else None,
        )
        return surface.to_dict()

    def summary(self) -> dict[str, Any]:
        agreeing = self.agreeing_rows()
        residual = self.residual_rows()
        partition = self.section_partition()
        return {
            "title": self.title,
            "before_year": self.before_year,
            "after_year": self.after_year,
            "statute_ids": list(self.statute_ids),
            "oracle_changed_section_count": len(self.oracle_changed_sections),
            "oracle_changed_sections": list(self.oracle_changed_sections),
            "claimed_section_count": len(self.claimed_sections),
            "claimed_sections": list(self.claimed_sections),
            "sections_dry_run": len(self.rows),
            "sections_refused": len(self.refusals),
            "section_agreements": len(agreeing),
            "section_residuals": len(residual),
            "source_occurrence_count": len(self.source_occurrences),
            "source_occurrence_proved_count": sum(
                occurrence.status is USDryRunSourceOccurrenceStatus.PROVED
                for occurrence in self.source_occurrences
            ),
            "source_occurrence_incomplete_count": sum(
                occurrence.status is USDryRunSourceOccurrenceStatus.INCOMPLETE
                for occurrence in self.source_occurrences
            ),
            # This is the DISJOINT section projection used by the bench.  The raw
            # row counts remain available separately because one section may have
            # several residual rows or several evidence lanes.
            "residual_disposition_counts": {
                DISPOSITION_LAWVM_WRONG: len(partition.lawvm_wrong),
                DISPOSITION_ORACLE_SUSPECT: len(partition.oracle_suspect),
                DISPOSITION_MISSING_SOURCE: len(partition.missing_source),
                DISPOSITION_SUNSET_REVERSION: len(partition.sunset_reversion),
                DISPOSITION_DEFERRED_OP: len(partition.deferred_op),
            },
            "residual_row_disposition_counts": _counts(r.disposition for r in residual),
            "section_partition": partition.to_jsonable(),
            "refusal_rule_counts": _counts(r.rule_id for r in self.refusals),
            "lowering_finding_count": len(self.lowering_findings),
            "lowering_finding_rule_counts": _counts(
                finding.rule_id for finding in self.lowering_findings
            ),
            "act_section_reference_mapping_count": len(
                self.act_section_reference_mappings
            ),
            "act_section_reference_mappings": [
                mapping.to_jsonable()
                for mapping in self.act_section_reference_mappings
            ],
            "codification_source_join_status": (
                "present" if self.codification_source_join is not None else "missing"
            ),
            "codification_unresolved_mapping_count": len(
                self.codification_unresolved_mapping_ids
            ),
            "codification_underlying_effect_count": (
                self.codification_source_join.underlying_replay.input_count
                if self.codification_source_join is not None
                else 0
            ),
            "codification_underlying_unresolved_count": (
                self.codification_source_join.unresolved_effect_count
                if self.codification_source_join is not None
                else 0
            ),
            "codification_relation_count": (
                len(self.codification_source_join.relation_ledger.relations)
                if self.codification_source_join is not None
                else 0
            ),
            "sunset_reversion_count": len(self.sunset_reversions),
            "sunset_reversion_sections": [
                f"{self.title}:{c.section}" for c in self.sunset_reversions
            ],
            "sunset_finding_count": len(self.sunset_findings),
            "sunset_finding_rule_counts": _counts(
                finding.rule_id for finding in self.sunset_findings
            ),
            "sunset_overlay_materialization_count": len(
                self.sunset_overlay_materializations
            ),
            "sunset_overlay_selection_counts": _counts(
                materialization.selection.value
                for materialization in self.sunset_overlay_materializations
            ),
            "sunset_overlay_reverted_count": sum(
                materialization.reverted
                for materialization in self.sunset_overlay_materializations
            ),
            "temporal_account_status": (
                self.temporal_account.status.value
                if self.temporal_account is not None
                else "missing"
            ),
            "temporal_operation_count": (
                self.temporal_account.operation_count
                if self.temporal_account is not None
                else 0
            ),
            "temporal_blocked_count": (
                self.temporal_account.blocked_count
                if self.temporal_account is not None
                else 0
            ),
            "temporal_duplicate_operation_ids": list(
                self.temporal_duplicate_operation_ids
            ),
            "same_moment_finding_count": len(self.same_moment_findings),
            "same_moment_finding_kind_counts": _counts(
                finding.kind for finding in self.same_moment_findings
            ),
            "target_recovery_count": len(self.target_recoveries),
            "target_recovery_duplicate_count": self.target_recovery_duplicate_count,
            "target_recovery_duplicate_rule_id": (
                US_DRY_RUN_TARGET_RECOVERY_DUPLICATE_OBSERVATION_RULE_ID
            ),
            "migration_observation_count": len(self.migration_observations),
            "text_anchor_recovery_count": len(self.text_anchor_recoveries),
            "idempotent_text_insert_count": len(self.idempotent_text_insertions),
            "insert_after_tail_observation_count": len(self.insert_after_tail_observations),
            "structural_projection_count": len(self.structural_projections),
            "heading_projection_count": len(self.heading_projections),
            "oracle_editorial_finding_count": len(self.oracle_editorial_findings),
            "duplicate_section_witness_count": len(self.duplicate_section_witnesses),
            "duplicate_section_witnesses": [
                witness.to_jsonable() for witness in self.duplicate_section_witnesses
            ],
            "clause_ast_shadow_count": len(self.clause_ast_shadows),
            "clause_ast_shadow_exact_count": sum(
                shadow.exact_count for shadow in self.clause_ast_shadows
            ),
            "clause_ast_shadow_residual_count": sum(
                shadow.residual_count for shadow in self.clause_ast_shadows
            ),
            "clause_ast_shadow_divergent_count": sum(
                shadow.divergent_count for shadow in self.clause_ast_shadows
            ),
            "clause_ast_shadow_census": self.clause_ast_shadow_census().to_jsonable(),
            "clause_ast_shadow_gate": self.clause_ast_shadow_gate().to_jsonable(),
            "clause_ast_shadow_replay_authorized": False,
            "lowering_sentence_strike_sections": list(
                self.lowering_sentence_strike_sections
            ),
            "north_star": self.north_star(),
            "boundary_status": self.boundary_proof.boundary_proof_status,
            # Dry-run gate: replay stays blocked here.
            "effect_execution_authorization": self.effect_execution_authorization,
            "replay_claims": False,
            "dry_run_claims": True,
        }

    def to_jsonable(self, *, summary_only: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "jurisdiction": "us_federal",
            "report_kind": "dry_run_section_replay",
            "truth_claim": "dry_run_after_section_text_vs_usc_annual_edition_not_actual_replay",
            "effect_execution_authorization": self.effect_execution_authorization,
            "replay_claims": False,
            "dry_run_claims": True,
            "actual_replay_blocking_rule_id": US_DRY_RUN_NOT_EFFECT_EXECUTION_AUTHORIZATION_RULE_ID,
            "summary": self.summary(),
        }
        if summary_only:
            return payload
        payload["rows"] = [row.to_jsonable() for row in self.rows]
        payload["refusals"] = [refusal.to_jsonable() for refusal in self.refusals]
        payload["source_occurrences"] = [
            occurrence.to_jsonable() for occurrence in self.source_occurrences
        ]
        payload["lowering_findings"] = [
            finding.to_jsonable() for finding in self.lowering_findings
        ]
        payload["act_section_reference_mappings"] = [
            mapping.to_jsonable()
            for mapping in self.act_section_reference_mappings
        ]
        payload["codification_source_join"] = (
            self.codification_source_join.to_jsonable()
            if self.codification_source_join is not None
            else None
        )
        payload["codification_unresolved_mapping_ids"] = list(
            self.codification_unresolved_mapping_ids
        )
        payload["mutation_boundary_proof"] = self.boundary_proof.to_dict()
        payload["agreement_surface"] = self.agreement_surface()
        payload["sunset_reversions"] = [c.to_jsonable() for c in self.sunset_reversions]
        payload["sunset_findings"] = [f.to_jsonable() for f in self.sunset_findings]
        payload["sunset_overlay_materializations"] = [
            materialization.to_jsonable()
            for materialization in self.sunset_overlay_materializations
        ]
        payload["temporal_account"] = (
            self.temporal_account.to_jsonable()
            if self.temporal_account is not None
            else None
        )
        payload["temporal_duplicate_operation_ids"] = list(
            self.temporal_duplicate_operation_ids
        )
        payload["target_recoveries"] = [r.to_jsonable() for r in self.target_recoveries]
        payload["migration_observations"] = [
            observation.to_jsonable() for observation in self.migration_observations
        ]
        payload["text_anchor_recoveries"] = [
            r.to_jsonable() for r in self.text_anchor_recoveries
        ]
        payload["idempotent_text_insertions"] = [
            observation.to_jsonable()
            for observation in self.idempotent_text_insertions
        ]
        payload["insert_after_tail_observations"] = [
            observation.to_jsonable()
            for observation in self.insert_after_tail_observations
        ]
        payload["structural_projections"] = [
            projection.to_jsonable() for projection in self.structural_projections
        ]
        payload["section_catchline_projections"] = [
            projection.to_jsonable()
            for projection in self.section_catchline_projections
        ]
        payload["heading_projections"] = [
            projection.to_jsonable() for projection in self.heading_projections
        ]
        payload["oracle_editorial_findings"] = [
            finding.to_jsonable() for finding in self.oracle_editorial_findings
        ]
        payload["duplicate_section_witnesses"] = [
            witness.to_jsonable() for witness in self.duplicate_section_witnesses
        ]
        payload["clause_ast_shadows"] = [
            shadow.to_jsonable() for shadow in self.clause_ast_shadows
        ]
        payload["clause_ast_shadow_census"] = self.clause_ast_shadow_census().to_jsonable()
        payload["same_moment_findings"] = [
            {
                "kind": f.kind,
                "message": f.message,
                "blocking": f.blocking,
                "phase": f.phase,
                "op_id": f.op_id,
                "detail": dict(f.detail),
            }
            for f in self.same_moment_findings
        ]
        return payload


@dataclass(frozen=True, slots=True)
class USDryRunConservedAccount:
    """Typed accounting carrier for the US dry-run section surface.

    US is a char-span section materializer, not an IR/tree grafter. Its conserved
    unit is therefore the dry-run account: claimed section rows, refused ops, and
    the agreement-surface residuals that also account for oracle-changed but
    unclaimed sections. This is evidence only; ``effect_execution_authorization`` remains
    false.
    """

    section_rows: tuple[USDryRunSectionRow, ...]
    refused_ops: tuple[USDryRunRefusal, ...]
    agreement_surface_residuals: tuple[Mapping[str, Any], ...]
    effect_execution_authorization: bool
    lowering_findings: tuple[USAmendatoryFinding, ...] = ()
    act_section_reference_mappings: tuple[USActSectionReferenceMapping, ...] = ()
    codification_source_join: USCodificationSourceJoin | None = None
    codification_unresolved_mapping_ids: tuple[str, ...] = ()
    sunset_findings: tuple[SunsetFinding, ...] = ()
    sunset_overlay_materializations: tuple[USOverlayMaterialization, ...] = ()
    temporal_account: USTemporalAccount | None = None
    temporal_duplicate_operation_ids: tuple[str, ...] = ()
    same_moment_findings: tuple[CompileAdjudication, ...] = ()

    @property
    def row_count(self) -> int:
        return len(self.section_rows)

    @property
    def refused_count(self) -> int:
        return len(self.refused_ops)

    @property
    def residual_count(self) -> int:
        return len(self.agreement_surface_residuals)

    @property
    def lowering_finding_count(self) -> int:
        return len(self.lowering_findings)

    @property
    def sunset_finding_count(self) -> int:
        return len(self.sunset_findings)

    @property
    def sunset_overlay_materialization_count(self) -> int:
        return len(self.sunset_overlay_materializations)

    @property
    def temporal_operation_count(self) -> int:
        return self.temporal_account.operation_count if self.temporal_account else 0

    @property
    def temporal_duplicate_operation_count(self) -> int:
        return len(self.temporal_duplicate_operation_ids)

    @property
    def codification_underlying_effect_count(self) -> int:
        return (
            self.codification_source_join.underlying_replay.input_count
            if self.codification_source_join is not None
            else 0
        )

    @property
    def codification_underlying_unresolved_count(self) -> int:
        return (
            self.codification_source_join.unresolved_effect_count
            if self.codification_source_join is not None
            else 0
        )

    @property
    def codification_relation_count(self) -> int:
        return (
            len(self.codification_source_join.relation_ledger.relations)
            if self.codification_source_join is not None
            else 0
        )

    @property
    def same_moment_finding_count(self) -> int:
        return len(self.same_moment_findings)

    @property
    def has_accounting_surface(self) -> bool:
        return self.residual_count >= self.row_count


def build_us_dry_run_conserved_account(report: USDryRunReport) -> USDryRunConservedAccount:
    """Project a :class:`USDryRunReport` into its explicit accounting carrier."""
    surface = report.agreement_surface()
    residuals = tuple(
        r for r in surface.get("residuals", ()) if isinstance(r, MappingABC)
    )
    return USDryRunConservedAccount(
        section_rows=report.rows,
        refused_ops=report.refusals,
        agreement_surface_residuals=residuals,
        effect_execution_authorization=report.effect_execution_authorization,
        lowering_findings=report.lowering_findings,
        act_section_reference_mappings=report.act_section_reference_mappings,
        codification_source_join=report.codification_source_join,
        codification_unresolved_mapping_ids=report.codification_unresolved_mapping_ids,
        sunset_findings=report.sunset_findings,
        sunset_overlay_materializations=report.sunset_overlay_materializations,
        temporal_account=report.temporal_account,
        temporal_duplicate_operation_ids=report.temporal_duplicate_operation_ids,
        same_moment_findings=report.same_moment_findings,
    )


def _residual_family(disposition: str) -> AgreementResidualFamily:
    if disposition == DISPOSITION_LAWVM_WRONG:
        return "replay_bug"
    if disposition == DISPOSITION_OVER_MATERIALIZED:
        # Gate-billable: an over-materialized mis-route is a landed replay defect,
        # not an oracle editorial pathology. Charged as ``replay_bug`` (distinct
        # rule id keeps it identifiable), never absorbed into a benign family.
        return "replay_bug"
    if disposition == DISPOSITION_ORACLE_SUSPECT:
        return "oracle_editorial_pathology"
    if disposition == DISPOSITION_MISSING_SOURCE:
        return "source_footing_gap"
    if disposition == DISPOSITION_SUNSET_REVERSION:
        return "temporal_mismatch"
    if disposition == DISPOSITION_DEFERRED_OP:
        return "temporal_mismatch"
    return "unknown"


def _counts(values: Iterable[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        key = str(value or "__blank__")
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


# ---------------------------------------------------------------------------
# Materialization kernel (section-level surface)
# ---------------------------------------------------------------------------


def _refuse_absent_text_target(
    operation: LegalOperation,
    *,
    absent_kind: str,
    absent_text: str,
) -> USDryRunRefusal:
    """Refuse a text-patch / RENUMBER op whose target node (or anchor) is absent.

    Mirrors the REPEAL absent-node refusal: striking/relabelling a node — or
    striking a match anchor — that is not present in the before/running edition of
    this window is a NO-OP against the before text, not a wrong materialization.
    Refusing (rather than emitting a section-tanking ``lawvm_wrong`` residual) keeps
    the absent-target gap visible AND prevents this op from corrupting a sibling
    op's correct materialization of the same section. The offending absent text is
    embedded so the refusal is self-evidencing.
    """
    return USDryRunRefusal(
        op_id=operation.op_id,
        rule_id=US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID,
        message=(
            f"{operation.action.value} op target {str(operation.target)}: "
            f"{absent_kind} {absent_text!r} not present in the before/running edition "
            "(introduced by an un-lowered sibling op, removed by an earlier op, or "
            "absent from this window); refused, not composed"
        ),
        target_address=str(operation.target),
    )


def _source_target_contains_text_anchor(
    before_section: UscSection | None,
    target: LegalAddress,
    before_text: str,
    match_text: str,
) -> bool:
    """Check an absent-target refusal against the typed source scope.

    A refused anchor may still occur in a different sibling (the §1965
    ``for Reserves`` witness).  Testing the whole section would therefore
    mistake a source-target gap for a landed replay bug.  Use the owning parsed
    source tree: a section target owns the whole body; a sub-section target owns
    its resolved node and typed descendants.  This is comparison accounting,
    not a new target resolver or a raw-text replay fallback.
    """
    if target.leaf_kind() == "section":
        return _token_in_text(before_text, match_text)
    if before_section is None:
        return False
    resolved = _locate_subsection_text_resolved(before_section, target)
    if resolved is None:
        return False
    scope = resolved.resolved_segments
    nodes, _findings = split_statutory_subsections(before_section)
    if any(
        _subsection_segments_prefix(_subsection_segments(node.address), scope)
        and _token_in_text(node.text, match_text)
        for node in nodes
    ):
        return True
    return _token_in_text(resolved.text, match_text)


_LEADING_STRUCTURAL_MARKER_RE = compile_classifier_regex(
    r"^\s*\((?P<label>[0-9A-Za-z]+)\)",
    classifier_id="us_federal.dry_run.module.6385",
    enable_prefilter=True,
)
_LEADING_STRUCTURAL_MARKER_RUN_RE = re.compile(
    r"^\s*(?P<run>(?:\([0-9A-Za-z]+\)\s*)+)"
)
_STRUCTURAL_MARKER_TOKEN_RE = compile_classifier_regex(r"\((?P<label>[0-9A-Za-z]+)\)", classifier_id="us_federal.dry_run.module.6391", enable_prefilter=True)


def _leading_structural_marker_label(text: str) -> str | None:
    """Return the source-spelled leading marker of one typed node."""
    match = _LEADING_STRUCTURAL_MARKER_RE.match(text)
    return match.group("label") if match is not None else None


@dataclass(frozen=True, slots=True)
class _SourceParentPayloadProjection:
    """Typed root-marker projection for an unmarked source-parent span."""

    text: str
    payload_marker: str
    source_parent_path: tuple[tuple[str, str], ...]


def _project_source_parent_payload_marker(
    payload: IRNode,
    payload_text: str,
    *,
    source_section: UscSection | None,
    target_segments: tuple[tuple[str, str], ...],
) -> _SourceParentPayloadProjection | None:
    """Strip one typed parent marker absent from a publisher-owned body span.

    The target path and payload root kind/label are typed witnesses.  The marker
    regex only identifies the payload's already-owned leading transport token; it
    never chooses a target or infers a legal action from prose.  A visible source
    marker, an unmatched payload root, an empty body, or an ambiguous source span
    leaves the payload unchanged.
    """

    if not target_segments or payload is None:
        return None
    source_parent = _source_parent_path_resolution(source_section, target_segments)
    if source_parent is None or source_parent.marker_visible:
        return None
    expected_kind = next(
        (
            candidate
            for candidate in _TYPED_PAYLOAD_INDEX_KINDS
            if candidate.value == target_segments[-1][0]
        ),
        None,
    )
    # USLM ``quotedContent`` is sometimes lowered as a typed ``content`` carrier
    # with no root label; the operation's typed target supplies the missing root
    # identity, while the marker below remains a bounded payload witness.  Do not
    # admit any other unlabelled/dynamic carrier.
    content_wrapper = payload.kind is IRNodeKind.CONTENT and not payload.label
    if expected_kind is None or (payload.kind is not expected_kind and not content_wrapper):
        return None
    target_label = target_segments[-1][1]
    if payload.label and _normalized_label_key(payload.label) != _normalized_label_key(
        target_label
    ):
        return None
    leading = payload_text.lstrip()
    marker_match = _LEADING_STRUCTURAL_MARKER_RE.match(leading)
    if marker_match is None:
        return None
    if _normalized_label_key(marker_match.group("label")) != _normalized_label_key(
        target_label
    ):
        return None
    # A typed subsection child may carry an enacted catchline before its first
    # paragraph marker (``(a) Notification.—(1) ...``).  That prefix is legal
    # payload, not a publisher transport wrapper.  Preserve it in replay; the
    # comparison-only subsection-heading projection can account for an oracle
    # that starts at ``(1)``.  Markerless payloads without a typed descendant
    # retain the narrower source-parent projection above.
    typed_root = next(
        (
            child
            for child in payload.children
            if child.kind is expected_kind
            and child.label
            and _normalized_label_key(child.label)
            == _normalized_label_key(target_label)
        ),
        None,
    )
    if typed_root is not None and typed_root.children:
        root_text = typed_root.text.lstrip()
        root_match = _LEADING_STRUCTURAL_MARKER_RE.match(root_text)
        if root_match is not None:
            remainder = root_text[root_match.end() :].lstrip(' \"“”')
            if remainder and _LEADING_STRUCTURAL_MARKER_RE.match(remainder) is None:
                return None
    projected = leading[marker_match.end() :].lstrip()
    if not projected:
        return None
    return _SourceParentPayloadProjection(
        text=projected,
        payload_marker=marker_match.group(0).strip(),
        source_parent_path=source_parent.source_parent_path,
    )


def _preserve_run_in_parent_marker(
    node_text: str,
    payload_text: str,
    target: LegalAddress,
) -> tuple[str, str, str] | None:
    """Prefix a child replacement with its source-owned run-in ancestors.

    Annual USC editions may flatten a subsection and its first paragraph into
    one statutory-body span, so the paragraph node text starts ``(b)(1)`` even
    though a typed paragraph replacement payload starts ``(1)``.  The payload
    owns the child; the existing node span owns the ancestor marker.  Preserve
    only the exact leading marker prefix proven by the target path and return a
    witness for the projection ledger.  If either side does not expose the
    expected marker chain, leave the payload untouched.
    """
    target_segments = _subsection_segments(target)
    if not target_segments or not node_text or not payload_text:
        return None
    node_match = _LEADING_STRUCTURAL_MARKER_RUN_RE.match(node_text)
    payload_leading = payload_text.lstrip()
    payload_match = _LEADING_STRUCTURAL_MARKER_RUN_RE.match(payload_leading)
    if node_match is None or payload_match is None:
        return None

    node_markers = tuple(
        _STRUCTURAL_MARKER_TOKEN_RE.finditer(node_match.group("run"))
    )
    payload_markers = tuple(
        _STRUCTURAL_MARKER_TOKEN_RE.finditer(payload_match.group("run"))
    )
    target_depth = len(target_segments)
    if len(node_markers) < target_depth or not payload_markers:
        return None
    # The source node's marker at the typed leaf depth and the payload's first
    # marker must identify the same child.  A same-label marker at another level
    # is not enough evidence to manufacture a parent prefix.
    node_leaf = node_markers[target_depth - 1].group("label")
    payload_root = payload_markers[0].group("label")
    target_leaf = target_segments[-1][1]
    if (
        node_leaf.casefold() != target_leaf.casefold()
        or payload_root.casefold() != target_leaf.casefold()
    ):
        return None
    # A payload that already carries the complete run-in chain needs no prefix.
    if len(payload_markers) >= target_depth and all(
        payload_markers[index].group("label").casefold()
        == node_markers[index].group("label").casefold()
        for index in range(target_depth)
    ):
        return None
    if target_depth == 1:
        return None

    prefix_end = node_match.start("run") + node_markers[target_depth - 1].start()
    prefix = node_text[:prefix_end]
    if not prefix.strip():
        return None
    return (
        prefix + payload_leading,
        prefix.strip(),
        f"({payload_root})",
    )


def _preserve_marker_label_case(source_label: str, destination_label: str) -> str:
    """Render a destination label in the source marker's alpha-case style."""
    source_alpha = "".join(char for char in source_label if char.isalpha())
    if source_alpha and source_alpha.isupper():
        return destination_label.upper()
    if source_alpha and source_alpha.islower():
        return destination_label.lower()
    return destination_label


def _project_renumbered_node_markers(
    node_text: str,
    target_segments: tuple[tuple[str, str], ...],
    destination_segments: tuple[tuple[str, str], ...],
    from_label: str,
    to_label: str,
) -> tuple[str, bool] | None:
    """Project a typed RENUMBER over the node's owned leading marker span.

    Source-tree splits preserve run-in ancestors in a node span when the
    publisher flattened the XML (``(b)(1) ...``), while a child node exposed
    from that span may carry only its own marker (``(A) ...``).  A RENUMBER must
    therefore rewrite the complete marker run only when the span proves the
    complete source path; otherwise it rewrites the leaf marker exactly as the
    historical single-node lane did.  Returning ``True`` identifies the
    cross-level/full-run projection so the caller can emit its typed audit
    observation.
    """
    if not node_text or not target_segments or not destination_segments:
        return None
    run_match = _LEADING_STRUCTURAL_MARKER_RUN_RE.match(node_text)
    if run_match is None:
        return None
    run_text = run_match.group("run")
    markers = tuple(_STRUCTURAL_MARKER_TOKEN_RE.finditer(run_text))
    if not markers:
        return None

    target_depth = len(target_segments)
    # A full run-in span is admissible only when every source marker agrees with
    # the typed path.  The path check keeps a prose parenthetical from becoming
    # a structural marker by coincidence.
    owns_full_source_path = len(markers) >= target_depth and all(
        markers[index].group("label").casefold()
        == target_segments[index][1].casefold()
        for index in range(target_depth)
    )
    if owns_full_source_path:
        rendered_destination: list[str] = []
        for index, (_kind, label) in enumerate(destination_segments):
            style_source = markers[min(index, len(markers) - 1)].group("label")
            rendered_destination.append(
                f"({_preserve_marker_label_case(style_source, label)})"
            )
        # A source span may carry an immediately nested child marker as part of
        # the same run (``(b)(1)(A)``).  The child remains inside the moved node;
        # only the source path itself is replaced.
        rendered_destination.extend(
            f"({marker.group('label')})" for marker in markers[target_depth:]
        )
        trailing_ws = run_text[len(run_text.rstrip()) :]
        destination_run = "".join(rendered_destination) + trailing_ws
        projected = (
            node_text[: run_match.start("run")]
            + destination_run
            + node_text[run_match.end("run") :]
        )
        return projected, True

    # Child spans commonly carry only their own leading marker even though the
    # typed address has an explicit parent.  Preserve the parent outside this
    # span and replace the one proved leaf marker.
    leaf_match = markers[0]
    if leaf_match.group("label").casefold() != from_label.casefold():
        return None
    source_label = leaf_match.group("label")
    replacement = f"({_preserve_marker_label_case(source_label, to_label)})"
    projected = (
        node_text[: run_match.start("run")]
        + replacement
        + node_text[run_match.start("run") + leaf_match.end() :]
    )
    return projected, False


def _index_node_text(
    node_text: str,
    base_segments: tuple[tuple[str, str], ...],
    node_overrides: NodeOverrides,
    *,
    as_root: bool = False,
) -> tuple[tuple[str, str], ...] | None:
    """Index ``node_text`` and its descendants into ``node_overrides``.

    Used after a sub-section node is created or mutated.  The first emitted marker
    in ``node_text`` is taken as the root.  When ``as_root=True``, ``base_segments``
    IS the address of that root node; descendants are stored relative to it.  When
    ``as_root=False``, ``base_segments`` is the PARENT prefix and the root node is
    appended to it (used for an inserted sibling whose kind is known only from the
    payload).

    Structural markers that are at the same level as the root (e.g. cross-reference
    ``paragraph (1)`` inside a replaced paragraph) are treated as prose, not as
    sibling units, so the root text and its true children are indexed correctly.

    Returns the full address segments of the indexed root node, or ``None`` when no
    structural markers are found.
    """
    if not node_text:
        return None

    text = _normalize_text(node_text)
    # Quote-stripped scan surface: inserted structural units are often wrapped in
    # curly or straight quotes (``except that—“(A) ...; “(B) ...``).  Replacing quotes
    # with spaces lets the boundary marker scanner see them while keeping the match
    # positions valid in the original ``text``.
    scan_surface = (
        text.replace('"', " ")
        .replace("“", " ")
        .replace("”", " ")
        .replace("‘", " ")
        .replace("’", " ")
    )
    root_match = _BOUNDARY_MARKER_RE.search(scan_surface)
    if root_match is None:
        # No structural marker: store as a leaf at the intended root address.
        intended_root = base_segments
        node_overrides[intended_root] = text
        return intended_root

    root_token = root_match.group("token")

    def _level_for_kind(kind: str) -> int:
        for i, ladder_kind in enumerate(_USC_LADDER):
            if ladder_kind == kind:
                return i
        return -1

    def _pick_level(token: str, stack: list[tuple[int, int]], expected: int | None, *, run_in_child: bool) -> tuple[int, int] | None:
        interps = _marker_interpretations(token)
        if not interps:
            return None
        if expected is not None:
            for lvl, ord_ in interps:
                if lvl == expected:
                    return lvl, ord_
            return None
        if len(interps) == 1:
            return interps[0]
        resolved = _resolve_marker_level(token, stack, run_in_child=run_in_child)
        return resolved

    if as_root:
        # The caller has named the root's address. Its level is the ladder position of
        # the last segment's kind; its label is the last segment's label. A payload that
        # opens with a different token is a child-first virtual-root payload.
        root_level = _level_for_kind(base_segments[-1][0]) if base_segments else -1
        root_level_expected = root_level
        root_token_expected = base_segments[-1][1] if base_segments else ""
        root_level_ord = _pick_level(root_token, [], root_level, run_in_child=False)
        use_virtual_root = (
            root_level < 0
            or root_token != root_token_expected
            or root_level_ord is None
            or root_level_ord[0] != root_level
        )
    else:
        # The caller has named the parent prefix. The first marker is the first child
        # of that parent, i.e. one level deeper than the parent's level.
        parent_level = _level_for_kind(base_segments[-1][0]) if base_segments else -1
        root_level_expected = parent_level + 1
        root_level_ord = _pick_level(root_token, [], root_level_expected, run_in_child=False)
        use_virtual_root = root_level_ord is None
    if use_virtual_root:
        root_level = root_level_expected
        root_ordinal = 0
        intended_root = base_segments
        stack: list[tuple[int, int]] = [(root_level, root_ordinal)]
        starts: list[int] = [0]
        spans: dict[tuple[tuple[str, str], ...], tuple[int, int]] = {(): (0, len(text))}
        prev_end = 0
        label_stack: list[str] = [""]
    else:
        if root_level_ord is None:
            # Cannot place the root marker; index the whole text as a leaf.
            intended_root = base_segments
            node_overrides[intended_root] = text
            return intended_root
        root_level, root_ordinal = root_level_ord

        if as_root:
            intended_root = base_segments
        else:
            kind = _USC_LADDER[root_level] if root_level < len(_USC_LADDER) else f"level{root_level}"
            intended_root = base_segments + ((kind, root_token),)

        # Stack of (level, ordinal) for the open chain of structural markers starting
        # from the root.  Only markers deeper than the root are structural children.
        stack = [(root_level, root_ordinal)]
        # Start of the text span for each stack entry.
        starts = [root_match.start()]
        # Spans indexed by path tuple relative to intended_root.
        spans: dict[tuple[tuple[str, str], ...], tuple[int, int]] = {(): (root_match.start(), len(text))}

        prev_end = root_match.end()

        label_stack = [root_token]

    def _path() -> tuple[tuple[str, str], ...]:
        return tuple(
            (_USC_LADDER[lvl] if lvl < len(_USC_LADDER) else f"level{lvl}", label)
            for (lvl, _), label in zip(stack[1:], label_stack[1:], strict=True)
        )

    for m in _BOUNDARY_MARKER_RE.finditer(scan_surface, 0 if use_virtual_root else root_match.end()):
        token = m.group("token")
        run_in_child = prev_end == m.start()
        resolved = _pick_level(token, stack, None, run_in_child=run_in_child)
        prev_end = m.end()
        if resolved is None:
            continue
        lvl, _ord = resolved
        if lvl <= root_level:
            # Same level as root or shallower: a cross-reference (e.g. ``(1)`` inside
            # a paragraph), not a structural child.
            continue
        # Pop structural ancestors at or deeper than this level.
        while stack and stack[-1][0] >= lvl:
            closed_path = _path() if len(stack) > 1 else ()
            if closed_path in spans:
                spans[closed_path] = (spans[closed_path][0], m.start())
            stack.pop()
            label_stack.pop()
            starts.pop()
        stack.append((lvl, _ord))
        label_stack.append(token)
        starts.append(m.start())
        opened_path = _path()
        spans[opened_path] = (m.start(), len(text))

    # Finalize any still-open structural markers to the end of the text.
    while len(stack) > 1:
        closed_path = _path()
        spans[closed_path] = (spans[closed_path][0], len(text))
        stack.pop()
        label_stack.pop()
        starts.pop()

    # Store the root node with the FULL text (not truncated by cross-references).
    node_overrides[intended_root] = text
    for rel_path, (start, end) in spans.items():
        key = intended_root + rel_path
        node_overrides[key] = _normalize_text(text[start:end])

    return intended_root


_TYPED_PAYLOAD_INDEX_KINDS = frozenset(
    {
        IRNodeKind.SECTION,
        IRNodeKind.SUBSECTION,
        IRNodeKind.PARAGRAPH,
        IRNodeKind.SUBPARAGRAPH,
        IRNodeKind.BLOCK,
        IRNodeKind.ITEM,
    }
)


def _index_typed_payload_nodes(
    payload: IRNode,
    target_segments: tuple[tuple[str, str], ...],
    node_overrides: NodeOverrides,
) -> tuple[tuple[str, str], ...] | None:
    """Index source-owned structural descendants carried by an IR payload.

    A quoted amendment payload is already a typed source tree.  Prefer that tree
    when admitting a replacement into the running section index; reparsing its
    flattened text would let prose cross-references such as ``paragraph (1)``
    masquerade as structural children (AGENTS.md §1.12).  The payload root must
    have the same typed kind/label as the named target, otherwise this helper
    declines and the caller keeps the existing, witnessed text-index path.
    """
    if not target_segments:
        return None

    if payload.kind in _TYPED_PAYLOAD_INDEX_KINDS and payload.label:
        roots = (payload,)
    else:
        roots = tuple(
            child
            for child in payload.children
            if child.kind in _TYPED_PAYLOAD_INDEX_KINDS and child.label
        )
    if not roots:
        return None

    def address_kind(node: IRNode) -> str:
        source_kind = node.attrs.get("source_kind")
        return source_kind if isinstance(source_kind, str) else node.kind.value

    target_kind, target_label = target_segments[-1]
    matching_roots = tuple(
        root
        for root in roots
        if address_kind(root) == target_kind
        and _normalized_label_key(root.label or "")
        == _normalized_label_key(target_label)
    )
    if len(matching_roots) != 1:
        return None

    def walk(node: IRNode, path: tuple[tuple[str, str], ...]) -> None:
        node_overrides[path] = _normalize_text(node.text)
        for child in node.children:
            if child.kind not in _TYPED_PAYLOAD_INDEX_KINDS or not child.label:
                continue
            walk(child, path + ((address_kind(child), child.label),))

    walk(matching_roots[0], target_segments)
    return target_segments


def _index_typed_section_payload_nodes(
    payload: IRNode,
    target: LegalAddress,
    node_overrides: NodeOverrides,
) -> bool:
    """Index a typed whole-section payload below the section-text waist.

    ``node_overrides`` keys intentionally begin *below* ``section`` (the section
    itself is represented by the running text).  The generic typed indexer cannot
    be used with a full ``title/section`` target without introducing an incompatible
    key shape, so this adapter consumes the one typed section child and indexes its
    direct structural descendants at the existing subsection-key waist.
    """
    if not target.path or target.path[-1][0] != "section":
        return False
    section_label = target.path[-1][1]
    sections = tuple(
        child
        for child in payload.children
        if child.kind is IRNodeKind.SECTION
        and child.label
        and _normalized_label_key(child.label)
        == _normalized_label_key(section_label)
    )
    if len(sections) != 1:
        return False

    def address_kind(node: IRNode) -> str:
        source_kind = node.attrs.get("source_kind")
        return source_kind if isinstance(source_kind, str) else node.kind.value

    def walk(node: IRNode, path: tuple[tuple[str, str], ...]) -> None:
        node_overrides[path] = _normalize_text(node.text)
        for child in node.children:
            if child.kind not in _TYPED_PAYLOAD_INDEX_KINDS or not child.label:
                continue
            walk(child, path + ((address_kind(child), child.label),))

    indexed = False
    section_children = sections[0].children
    for child_index, child in enumerate(section_children):
        if child.kind not in _TYPED_PAYLOAD_INDEX_KINDS or not child.label:
            continue
        indexed = True
        # The USLM quotedContent wrapper contributes one leading/trailing quote
        # to the section body's first/last typed child.  Whole-section
        # materialization removes those transport markers before the running
        # text is indexed.  Mirror that bounded projection at the typed index
        # waist; do not mutate or reparse the source payload, and leave internal
        # quote markers (which are part of the enacted witness) untouched.
        child_text = child.text
        if child_index == 0 and child_text[:1] in {'"', "“"}:
            child_text = child_text[1:].lstrip()
        if child_index == len(section_children) - 1 and child_text[-1:] in {
            '"',
            "”",
        }:
            child_text = child_text[:-1].rstrip()
        if child_text == child.text:
            walk(child, ((address_kind(child), child.label),))
            continue
        projected_child = _dc_replace(child, text=child_text)
        walk(projected_child, ((address_kind(child), child.label),))
    # An empty typed section does not prove any descendant span.  Let the caller
    # retain the witnessed flat path for that malformed/partial carrier instead of
    # silently suppressing indexing and making later child edits disappear.
    return indexed


def _index_section_payload_nodes(
    payload_text: str,
    *,
    title: int,
    section_number: str,
    node_overrides: NodeOverrides,
) -> None:
    """Index each top-level child carried by a whole-section INSERT payload.

    A section INSERT payload may contain several sibling subsections.  Indexing
    the flattened block as one node would give the first subsection the entire
    section span; a later child REPLACE would then replace every sibling while
    appearing to target only that first node.  Build the same typed synthetic
    source tree used by Phase 1a, then admit each top-level node independently.
    This keeps the mutation boundary at the named subsection and leaves the
    payload's raw text as a witness rather than a second semantic parser.

    If the payload does not expose a top-level structural marker, retain the
    existing leaf indexing behavior so plain body inserts remain unchanged.
    """
    if not payload_text:
        return
    synthetic = synthetic_usc_section(
        title=title,
        section=section_number,
        text=payload_text,
    )
    nodes, _findings = split_statutory_subsections(synthetic)
    top_level = tuple(
        node
        for node in nodes
        if len(_subsection_segments(node.address)) == 1
    )
    if not top_level:
        _index_node_text(payload_text, (), node_overrides, as_root=False)
        return
    seen: set[tuple[tuple[str, str], ...]] = set()
    for node in top_level:
        key = _subsection_segments(node.address)
        if key in seen:
            continue
        seen.add(key)
        _index_node_text(node.text, (), node_overrides, as_root=False)


def _refresh_structural_text_patch_index(
    operation: LegalOperation,
    materialized: str,
    node_overrides: NodeOverrides | None,
    *,
    before_section: UscSection | None = None,
) -> None:
    """Expose typed structural markers introduced by a section text patch.

    Some USLM amendments encode a new subsection heading as a phrase insertion
    before the section's first unlabelled sentence.  The resulting TEXT_PATCH is
    authoritative; this helper only updates the running node index so a following
    typed operation such as ``insert after subsection (a)`` can resolve the node
    that the preceding patch just introduced.  It never creates an operation or
    chooses a target from raw prose.
    """
    if node_overrides is None or not materialized:
        return
    if operation.target.leaf_kind() != "section":
        return
    patch = operation.text_patch
    if patch is None or patch.kind is not TextPatchKindEnum.REPLACE:
        return
    replacement = (patch.replacement or "").lstrip()
    if not replacement:
        return
    # A section-level each-place phrase patch can change the lengths of every
    # descendant span without introducing a new marker (the §949m ``members`` →
    # ``primary members`` patch is the witness).  Re-apply that typed patch to
    # each source-tree node so a later child append sees live spans; do not infer
    # structure from the flattened text, and do not run this lane when a protected
    # exception list makes occurrence ownership non-local.
    if (
        before_section is not None
        and patch.selector.occurrence == -1
        and _each_place_exception_entries(operation) is None
    ):
        for node in split_statutory_subsections(before_section)[0]:
            key = _subsection_segments(node.address)
            if not key:
                continue
            current = node_overrides.get(key, node.text)
            if not _token_in_text(current, patch.selector.match_text):
                continue
            updated = _apply_text_patch_with_tail_dispatch(
                operation,
                current,
                match_text=patch.selector.match_text,
                replacement=replacement,
                count=-1,
            )
            if updated is not None:
                node_overrides[key] = updated

    # A structural replacement may introduce a new marker.  Index the composed
    # surface only for that source-owned shape; ordinary phrase patches use the
    # typed node refresh above and must not be re-parsed as a second compiler.
    scan_surface = (
        replacement.replace('"', " ")
        .replace("“", " ")
        .replace("”", " ")
        .replace("‘", " ")
        .replace("’", " ")
    )
    if _BOUNDARY_MARKER_RE.match(scan_surface) is None:
        return
    # ``materialized`` is the typed patch result.  Indexing it is bookkeeping for
    # later typed target resolution, not semantic re-derivation from a lossy
    # representation (§1.12).  Use the typed USC section splitter when the
    # address supplies a title/section so same-level labels such as ``(a)`` and
    # ``(c)`` remain siblings; the generic marker index deliberately treats an
    # ambiguous ``(c)`` as unresolved without that section context.
    title_labels = tuple(
        label for kind, label in operation.target.path if kind == "title"
    )
    section_number = _section_target_number(operation.target)
    # Index the composed section so a newly introduced marker gets its full live
    # span (a heading-prefix patch must make a later ``insert after subsection
    # (a)`` land after the complete subsection body). Existing overrides are
    # execution state, however: preserve any path already rewritten by an earlier
    # typed operation instead of letting a structural scan of a later payload
    # clobber it with a stale/cross-reference-derived sibling span.
    additions: NodeOverrides = {}
    if (
        len(title_labels) == 1
        and title_labels[0].isdigit()
        and section_number is not None
    ):
        _index_section_payload_nodes(
            materialized,
            title=int(title_labels[0]),
            section_number=section_number,
            node_overrides=additions,
        )
    else:
        _index_node_text(materialized, (), additions, as_root=False)
    for key, value in additions.items():
        # A prior section-level patch may have indexed a provisional span before
        # a later sibling patch split that span (the §846 ``(a)`` prefix is the
        # witness).  Replace only an override that is no longer an exact live
        # substring; an override still present in the composed text is the typed
        # result of an earlier node-local operation and must remain authoritative.
        if key not in node_overrides or node_overrides[key] not in materialized:
            node_overrides[key] = value


NodeOverrides = dict[tuple[tuple[str, str], ...], str]


@dataclass(frozen=True, slots=True)
class _PendingNodeRekey:
    """A typed same-wave rekey waiting for an occupied destination to clear."""

    op_id: str
    from_address: str
    to_address: str
    destination_segments: tuple[tuple[str, str], ...]
    node_text: str


@dataclass(frozen=True, slots=True)
class _SectionRenumberReinsertPlan:
    """A source-witnessed section rekey followed by a new section at the old label."""

    operation: LegalOperation
    source_section: str
    destination_section: str
    source_text: str
    source_heading: str


@dataclass(frozen=True, slots=True)
class _SectionRenumberCreatedPlan:
    """A typed section INSERT followed by an exact same-wave section RENUMBER.

    The source section is absent from the before edition and is present only
    because the earlier typed INSERT in this window created it. Admission is
    deliberately narrower than a general migration resolver: one INSERT, one
    exact section RENUMBER, a vacant destination, and no competing operation
    may touch either section. ``source_text`` is obtained by the canonical
    section INSERT materializer, not by re-scanning source prose.
    """

    operation: LegalOperation
    insert_operation: LegalOperation
    source_section: str
    destination_section: str
    source_text: str


def _activate_pending_node_rekeys(
    node_overrides: NodeOverrides,
    pending_rekeys: list[_PendingNodeRekey],
    *,
    running: str,
    observations: list[USDryRunMigrationObservation] | None,
) -> None:
    """Index pending same-wave renames whose destination is now unoccupied.

    A pending node is activated only when no live override owns the exact
    destination path (including descendants). A duplicate normalized destination
    remains pending; dictionary iteration never selects an occupant by accident.
    """
    remaining: list[_PendingNodeRekey] = []
    for pending in pending_rekeys:
        occupied = any(
            _subsection_segments_prefix(key, pending.destination_segments)
            for key in node_overrides
        )
        if occupied:
            remaining.append(pending)
            continue
        if pending.node_text not in running:
            # The text was not retained by the running composition. Keep the
            # migration witness unresolved rather than indexing a stale copy.
            remaining.append(pending)
            continue
        _index_node_text(
            pending.node_text,
            pending.destination_segments,
            node_overrides,
            as_root=True,
        )
        _refresh_sibling_overrides(
            node_overrides,
            pending.destination_segments,
            running=running,
        )
        if observations is not None:
            observations.append(
                USDryRunMigrationObservation(
                    op_id=pending.op_id,
                    from_address=pending.from_address,
                    to_address=pending.to_address,
                    state="activated",
                    rule_id=US_DRY_RUN_RENUMBER_PENDING_DESTINATION_ACTIVATED_RULE_ID,
                )
            )
    pending_rekeys[:] = remaining


def _refresh_ancestor_overrides(
    node_overrides: NodeOverrides,
    changed_key: tuple[tuple[str, str], ...],
    old_text: str,
    new_text: str,
    running: str,
) -> None:
    """Propagate a node-text change to every strict ancestor stored in ``node_overrides``.

    When a descendant is patched, its parent/grandparent entries become stale because
    they still contain the old descendant text.  This helper walks up the address path
    and substitutes the old child text for the new text inside each ancestor entry, as
    long as the resulting text is still present in ``running`` (the safety check guards
    against replacing the wrong occurrence when a substring is repeated).  If an ancestor
    cannot be refreshed safely, propagation stops there: higher ancestors are not
    updated, so they remain stale but no false fresh state is introduced.
    """
    if old_text == new_text:
        return
    current_old = old_text
    current_new = new_text
    for ancestor_len in range(len(changed_key) - 1, 0, -1):
        ancestor_prefix = changed_key[:ancestor_len]
        ancestor_key = _node_override_key(node_overrides, ancestor_prefix)
        if ancestor_key is None:
            continue
        ancestor_text = node_overrides[ancestor_key]
        if ancestor_text is None:
            continue
        if current_old not in ancestor_text:
            break
        refreshed = ancestor_text.replace(current_old, current_new, 1)
        if refreshed == ancestor_text:
            break
        if refreshed not in running:
            # A terminal-word strike can leave a transport separator at the child
            # boundary while the next source operation composes against the live
            # parent span with the adjacent whitespace collapsed.  The typed path
            # still owns the ancestor; relocate it only when the proposed text has
            # exactly one whitespace-equivalent live span.  A duplicate or
            # non-whitespace mismatch remains unresolved and stops propagation,
            # preserving the no-sibling-hijack rule.
            pattern = _compile_whitespace_equivalent_pattern(refreshed)
            live_matches = tuple(pattern.finditer(running))
            if len(live_matches) != 1:
                break
            live_text = live_matches[0].group(0)
            node_overrides[ancestor_key] = live_text
            current_old = ancestor_text
            current_new = live_text
            continue
        node_overrides[ancestor_key] = refreshed
        current_old = ancestor_text
        current_new = refreshed


@lru_cache(maxsize=128)
def _compile_whitespace_equivalent_pattern(text: str) -> re.Pattern[str]:
    """Compile a bounded whitespace-only locator for one typed live span."""
    words = tuple(re.findall(r"\S+", text))
    if not words:
        return compile_classifier_regex(
            r"(?!)",
            classifier_id="us.dry_run.whitespace_equivalent_empty",
            enable_prefilter=False,
        )
    return compile_classifier_regex(
        r"\s+".join(re.escape(word) for word in words),
        classifier_id="us.dry_run.whitespace_equivalent_locator",
        enable_prefilter=False,
    )


def _refresh_sibling_overrides(
    node_overrides: NodeOverrides,
    changed_key: tuple[tuple[str, str], ...],
    running: str,
) -> None:
    """Re-locate sibling node text in the post-patch running text.

    After a patch, ``_index_node_text`` re-indexes the patched node's subtree and
    ``_refresh_ancestor_overrides`` propagates up to strict ancestors. But SIBLING
    entries (same parent prefix, different leaf) are NOT refreshed — their stored
    text remains a substring of the pre-patch ``before_text``, and subsequent ops
    targeting those siblings fail at ``before_text.find(node_text)`` because the
    sibling's position shifted in the post-patch materialized text.

    This function walks every key in ``node_overrides`` that shares the same parent
    prefix as ``changed_key`` (same length, same prefix[:-1], different last segment)
    AND is not an ancestor or descendant of ``changed_key``. For each such sibling,
    it tries to find the sibling's CURRENT stored text in ``running`` (the post-patch
    materialized text). If the text is found at EXACTLY ONE position, the override is
    left as-is (it's already correct — the text didn't shift or the find confirms it).
    If the text is NOT found in ``running``, the sibling's stored text is stale and
    cannot be safely relocated — leave it stale and let the existing refusal fire
    (§1.1: no silent target hijacking; §0: preserve uncertainty rather than guess).

    The refresh is deliberately conservative: it only confirms that sibling text IS
    still present in the running text, which lets ``_running_node_text``'s
    ``current in running`` check pass. The actual position used by
    ``_apply_text_patch_to_target_subtree``'s ``before_text.find(node_text)`` is
    resolved at apply time against the live ``running`` text, so we don't need to
    store positional offsets — only the correct text.
    """
    if not changed_key:
        return
    changed_override_key = _node_override_key(node_overrides, changed_key)
    if changed_override_key is None:
        return
    parent_prefix = changed_override_key[:-1]
    parent_len = len(parent_prefix)
    for key in list(node_overrides):
        # Skip ancestors (shorter keys), descendants (longer keys with changed_key
        # as prefix), and the patched node itself.
        if len(key) <= parent_len:
            continue
        if not _subsection_segments_prefix(key, parent_prefix):
            continue
        if _subsection_segments_equal(key, changed_override_key):
            continue
        # Same parent prefix, different leaf → SIBLING or COUSIN.
        # Only refresh direct siblings (same key length as changed_key).
        if len(key) != len(changed_key):
            continue
        sibling_text = node_overrides[key]
        if not sibling_text:
            continue
        # Check whether the sibling's stored text is still present in the
        # post-patch running text. If it is, the override is valid — the later
        # ``before_text.find(node_text)`` will succeed. If not, it's stale.
        # Per §1.1: do NOT try to re-locate by guessing; just leave it stale.
        count = running.count(sibling_text)
        if count == 0:
            # Stale: the sibling's text is no longer in the running text.
            # This can happen when the sibling's text was a substring of the
            # patched node's text (run-in heads / overlapping spans). Remove
            # the stale entry so the next op falls through to the pristine
            # re-split via _running_node_text, rather than using stale text.
            # Only remove if the sibling's text is short enough that it could
            # plausibly have been displaced by the patch (heuristic: < 200 chars).
            # Longer texts are unlikely to be fully displaced; leaving them
            # stale and letting the find() return -1 is the same refusal.
            if len(sibling_text) < 200:
                del node_overrides[key]


def _refresh_subsection_text_patch_index(
    node_overrides: NodeOverrides,
    target_segments: tuple[tuple[str, str], ...],
    *,
    old_text: str,
    new_text: str,
    running: str,
) -> None:
    """Record one live subsection patch without reparsing its surface text.

    ``node_overrides`` is seeded from the typed USC source split.  A normal
    subsection ``TEXT_PATCH`` changes the text of an already-owned node; it does
    not introduce a new structural payload.  Re-running the generic marker
    scanner over the patched prose would therefore make parenthetical
    cross-references such as ``(b)(2)`` or ``(d)(6)`` look like newly-created
    paragraph children.  That representation regression can hijack a later
    child target (the Title 38 §320 witness).

    Keep the typed descendants exactly as they were, update only the named node,
    and propagate the witnessed text change through existing typed ancestors and
    siblings.  Source-owned structural payloads have dedicated typed indexers
    (``_index_typed_payload_nodes`` / ``_index_node_text`` at their INSERT and
    whole-node REPLACE seams); this helper is deliberately not a second parser.
    """
    target_key = _node_override_key(node_overrides, target_segments) or target_segments
    node_overrides[target_key] = new_text
    _refresh_ancestor_overrides(
        node_overrides,
        target_key,
        old_text=old_text,
        new_text=new_text,
        running=running,
    )
    _refresh_sibling_overrides(node_overrides, target_key, running=running)


def _running_structural_boundary(
    before_section: UscSection | None,
    target_segments: tuple[tuple[str, str], ...],
    running: str,
    node_overrides: NodeOverrides | None,
    *,
    start: int,
    include_descendants: bool,
    own_text: str,
) -> int | None:
    """Find a typed node boundary after a stale live-node prefix.

    A section-level text patch can grow or shrink a child node while its
    ``node_overrides`` entry still carries the pre-patch text.  Slicing the live
    text by that stale length silently truncates a replacement (the PL 117-81
    §556(a)(2) ``10:2168`` witness).  Use the canonical before-edition source
    tree to name the next structural node and locate that node's *current* text
    in the running surface.  This is span bookkeeping only; it does not infer a
    target or authorize a new operation from rendered prose.

    ``include_descendants`` controls whether descendants belong to the span:
    ``False`` ends at the next source node (for a node-local text patch), while
    ``True`` skips all descendants and ends at the next sibling/ancestor node
    (for a subtree replacement).  If no typed next node is available, the
    target is the final live node and the running surface itself is the proven
    boundary.  Without a source section there is no safe length-free fallback.
    """
    if before_section is None:
        return None
    source_nodes, _findings = split_statutory_subsections(before_section)
    normalized_target = _normalized_subsection_segments(target_segments)
    target_index: int | None = None
    for index, node in enumerate(source_nodes):
        node_segments = _subsection_segments(node.address)
        if _normalized_subsection_segments(node_segments) == normalized_target:
            target_index = index
            break
    if target_index is None:
        return None

    minimum_start = start + min(60, len(own_text))
    for node in source_nodes[target_index + 1 :]:
        candidate_segments = _subsection_segments(node.address)
        if include_descendants and _subsection_segments_prefix(
            candidate_segments, target_segments
        ):
            continue
        candidate_key = (
            _node_override_key(node_overrides, candidate_segments)
            if node_overrides is not None
            else None
        )
        candidate_text = (
            node_overrides[candidate_key]
            if node_overrides is not None and candidate_key is not None
            else node.text
        )
        candidate_start = running.find(candidate_text, minimum_start)
        if candidate_start >= 0:
            return candidate_start
        # A prior operation may have changed the candidate's text too.  Its
        # typed leading marker remains a structural witness, so use a bounded
        # prefix to locate the live node, never the stale full length.
        candidate_prefix = candidate_text[: min(60, len(candidate_text))]
        if candidate_prefix:
            candidate_start = running.find(candidate_prefix, minimum_start)
            if candidate_start >= 0:
                return candidate_start
    # A prior typed INSERT/RENUMBER may have added a live sibling that is not
    # present in the pristine source-node list.  Its override is still a typed
    # structural boundary; prefer the earliest exact live span over extending a
    # stale target through that newly introduced node.
    live_starts: list[int] = []
    if node_overrides is not None:
        for candidate_segments, candidate_text in node_overrides.items():
            if _subsection_segments_equal(candidate_segments, target_segments):
                continue
            if include_descendants and _subsection_segments_prefix(
                candidate_segments, target_segments
            ):
                continue
            candidate_start = running.find(candidate_text, minimum_start)
            if candidate_start >= 0:
                live_starts.append(candidate_start)
    if live_starts:
        return min(live_starts)
    return len(running)


def _running_node_text(
    before_section: UscSection | None,
    address: LegalAddress,
    running: str,
    node_overrides: NodeOverrides | None,
    *,
    op_id: str = "",
    recoveries: list[USDryRunTargetRecovery] | None = None,
    include_descendants: bool = False,
    full_subtree_overrides: set[tuple[tuple[str, str], ...]] | None = None,
) -> str | None:
    """Return the targeted node's text AS IT CURRENTLY STANDS in ``running``.

    A single section is often amended by SEVERAL ops against ONE sub-section node —
    a multi-patch instruction ("in clause (ix), by striking 'X' and inserting 'Y',
    and by striking 'Z'") lowered to one op per patch, applied in source order. Each
    op must act on the node text the PRIOR op produced, not on the pristine before-
    edition node :func:`_locate_subsection_text` re-splits every call: once an earlier
    patch rewrote the node, its pristine located span is no longer present in
    ``running`` and a later patch would (wrongly) fail to locate.

    ``node_overrides`` records, per located node (keyed by its sub-section segments),
    the CURRENT text of that node inside ``running``. We consult it first: if a prior
    op already rewrote this node, the override IS the live node span; otherwise we
    locate the pristine node via the split. Either way we only return a span that is
    actually present in ``running`` (``None`` when the node is unexposed/absent, or a
    sibling mutation desynchronized the tracked span from the running text — the
    caller then takes its absent/residual path, never a guess).

    When the resolved source-tree node was located via the suffix-match recovery
    (``resolved_segments != target_segments``), an earlier op against the SAME
    resolved node from a DIFFERENT address path may have seeded the override under
    the resolved (full) segments key; consult that key for the live node text before
    falling back to the pristine before-edition span (which may already be stale).
    The recovery observation is emitted via ``recoveries`` (AGENTS.md §0 typed
    emission, family ``target_resolution_recovery``).
    ``include_descendants`` is used by append-at-end operations.  A prior
    structural INSERT-after may retain an anchor-plus-sibling span as a live
    composition aid; the typed boundary trims that span to the target subtree
    before a later node-local operation, so an append to ``(a)`` cannot land
    after a newly inserted sibling ``(b)``.
    """
    segments = _subsection_segments(address)

    def _typed_live_span(current: str) -> str:
        if before_section is None or not segments or running.count(current) != 1:
            return current
        start = running.find(current)
        if start < 0:
            return current
        boundary = _running_structural_boundary(
            before_section,
            segments,
            running,
            node_overrides,
            start=start,
            include_descendants=include_descendants,
            own_text=current,
        )
        if boundary is None or boundary <= start:
            return current
        live = running[start:boundary].rstrip()
        return live or current

    implicit_resolution = _source_parent_path_implicit_paragraph_resolution(
        before_section, segments
    )
    case_recovery_emitted = False
    if node_overrides is not None:
        # A publisher's omitted paragraph body may have a stale exact-key
        # override for only its numbered child marker. Prefer the typed
        # source-parent span before consulting that partial key.
        override_key = (
            None
            if implicit_resolution is not None
            else _node_override_key(node_overrides, segments)
        )
    else:
        override_key = None
    if node_overrides is not None and override_key is not None:
        current = node_overrides[override_key]
        if override_key != segments and recoveries is not None:
            recoveries.append(
                USDryRunTargetRecovery(
                    op_id=op_id,
                    target_address=str(address),
                    target_segments=segments,
                    resolved_node_segments=override_key,
                    rule_id=(
                        US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_CASE_NORMALIZED_LABEL_RULE_ID
                    ),
                )
            )
            case_recovery_emitted = True
        if current in running:
            # A structural-end replacement can intentionally keep its complete
            # parent span authoritative while duplicate child labels coexist.  In
            # that transient state the replacement branch retires every typed
            # descendant override so a path-keyed map cannot overwrite one of the
            # duplicate children.  Do not trim that parent back to the stale first
            # source child: doing so would hide the preserved tail from a later
            # typed patch (PL 116-31 §2(1)(B)'s ``(2) Whoever`` witness).  The
            # The explicit full-subtree carrier is the typed source-tree witness;
            # no raw prose is consulted.
            full_parent_override = full_subtree_overrides is not None and any(
                _subsection_segments_equal(key, segments)
                for key in full_subtree_overrides
            )
            if full_parent_override:
                source_node = (
                    _locate_subsection_text_resolved(before_section, address)
                    if before_section is not None
                    else None
                )
                if recoveries is not None:
                    recoveries.append(
                        USDryRunTargetRecovery(
                            op_id=op_id,
                            target_address=str(address),
                            target_segments=segments,
                            resolved_node_segments=(
                                source_node.resolved_segments
                                if source_node is not None
                                else segments
                            ),
                            rule_id=(
                                US_DRY_RUN_STRUCTURAL_PARENT_OVERRIDE_FULL_SUBTREE_RULE_ID
                            ),
                        )
                    )
                return current
            return _typed_live_span(current)
        # Stale override: the stored text isn't an exact substring of the
        # running text (a sibling op's ancestor refresh shifted the descendant
        # text). Try a prefix-match fallback: the first 60 chars include the
        # leading enumerator marker and are unique enough to locate the node.
        # §0-safe: re-derive the text from the ACTUAL running text, not the
        # stale stored copy — the patch composes on the live span.
        prefix_len = min(60, len(current))
        prefix = current[:prefix_len]
        start = running.find(prefix)
        if start != -1:
            end = _running_structural_boundary(
                before_section,
                override_key or segments,
                running,
                node_overrides,
                start=start,
                include_descendants=include_descendants,
                own_text=current,
            )
            if end is not None:
                return running[start:end].rstrip()
        # Prefix also not found → fall through to pristine re-split
    resolved = _locate_subsection_text_resolved(before_section, address)
    if resolved is None:
        return None
    if resolved.recovery_rule_id and not case_recovery_emitted:
        if recoveries is not None:
            recoveries.append(
                USDryRunTargetRecovery(
                    op_id=op_id,
                    target_address=str(address),
                    target_segments=segments,
                    resolved_node_segments=resolved.resolved_segments,
                    rule_id=resolved.recovery_rule_id,
                )
            )
        # An earlier op against the same resolved node from a different address
        # path may have seeded the override under the resolved (full) segments
        # key. Use that live text when present (the pristine before-edition span
        # would be stale in the running composition).
        if node_overrides is not None:
            resolved_key = (
                None
                if implicit_resolution is not None
                else _node_override_key(node_overrides, resolved.resolved_segments)
            )
            candidate = (
                node_overrides[resolved_key] if resolved_key is not None else None
            )
            if candidate is not None and candidate in running:
                return _typed_live_span(candidate)
    return resolved.text if resolved.text in running else None


def _running_subtree_text(
    before_section: UscSection | None,
    address: LegalAddress,
    running: str,
    node_overrides: NodeOverrides | None,
    *,
    op_id: str = "",
    recoveries: list[USDryRunTargetRecovery] | None = None,
    include_unlabeled_tail_descendants: bool = False,
) -> str | None:
    """Return the target node and its current descendants as one contiguous span.

    Some USC paragraphs (e.g., ``(10) ... but—``) are split into a parent intro
    plus separate child nodes for ``(A), (B), (C)``.  An ``insert after paragraph
    (10)`` amendment must splice *after* the whole paragraph, not after the parent
    intro.  This helper unions the node's own span with every descendant span
    currently indexed under it.
    """
    segments = _subsection_segments(address)
    implicit_resolution = _source_parent_path_implicit_paragraph_resolution(
        before_section, segments
    )
    if not segments:
        return _running_node_text(
            before_section,
            address,
            running,
            node_overrides,
            op_id=op_id,
            recoveries=recoveries,
        )
    own: str | None = None
    own_segments = segments
    case_recovery_emitted = False
    if node_overrides is not None:
        # Do not let a partial exact-key child override hide the broader,
        # typed source-parent span recovered for an omitted paragraph body.
        own_key = (
            None
            if implicit_resolution is not None
            else _node_override_key(node_overrides, segments)
        )
        if own_key is not None:
            own = node_overrides[own_key]
            own_segments = own_key
            if own_key != segments and recoveries is not None:
                recoveries.append(
                    USDryRunTargetRecovery(
                        op_id=op_id,
                        target_address=str(address),
                        target_segments=segments,
                        resolved_node_segments=own_key,
                        rule_id=(
                            US_DRY_RUN_RECOVERED_SUBSECTION_TARGET_VIA_CASE_NORMALIZED_LABEL_RULE_ID
                        ),
                    )
                )
                case_recovery_emitted = True
    if own is None:
        resolved = _locate_subsection_text_resolved(before_section, address)
        if resolved is not None:
            own = resolved.text
            if resolved.recovery_rule_id and not case_recovery_emitted:
                # Suffix-match recovery fired for the anchor. An earlier op may have
                # seeded the override under the resolved (full) segments key; use
                # that live text when present, and emit the recovery observation.
                if recoveries is not None:
                    recoveries.append(
                        USDryRunTargetRecovery(
                            op_id=op_id,
                            target_address=str(address),
                            target_segments=segments,
                            resolved_node_segments=resolved.resolved_segments,
                            rule_id=resolved.recovery_rule_id,
                        )
                    )
                if (
                    node_overrides is not None
                ):
                    resolved_key = (
                        None
                        if implicit_resolution is not None
                        else _node_override_key(
                            node_overrides, resolved.resolved_segments
                        )
                    )
                    candidate = (
                        node_overrides[resolved_key]
                        if resolved_key is not None
                        else None
                    )
                    if candidate is not None and candidate in running:
                        own = candidate
    if own is None or own not in running:
        # Prefix-match fallback for stale parent text (composition drift):
        # when a sibling op's ancestor refresh shifted the parent's text in
        # the running text, re-locate by the leading 60 chars (which include
        # the enumerator marker). §0-safe: use the ACTUAL running text.
        if own is not None:
            prefix_len = min(60, len(own))
            prefix = own[:prefix_len]
            start = running.find(prefix)
            if start != -1:
                end = _running_structural_boundary(
                    before_section,
                    own_segments,
                    running,
                    node_overrides,
                    start=start,
                    include_descendants=True,
                    own_text=own,
                )
                if end is None:
                    return None
                own = running[start:end].rstrip()
            else:
                return None
        else:
            return None
    own_start = running.find(own)
    if own_start < 0:
        return None
    own_end = own_start + len(own)
    spans: list[tuple[int, int]] = [(own_start, own_end)]
    descendant_texts: set[str] = set()
    if node_overrides is not None:
        for key, text in node_overrides.items():
            if _subsection_segments_equal(key, segments) or not _subsection_segments_prefix(
                key, segments
            ):
                continue
            # Synthetic flush-block nodes have an empty label; they are structural
            # siblings, not descendants of the anchor node, so they must not be
            # included in the anchor's subtree span.
            if any(label == "" for _kind, label in key[len(segments) :]) and not (
                include_unlabeled_tail_descendants and not text.lstrip().startswith("(")
            ):
                continue
            descendant_texts.add(text)
    # When the node overrides are empty or stale (e.g. a direct unit test calling
    # ``_materialize_one`` without pre-seeding ``node_overrides``), fall back to
    # the before-edition split to discover the anchor's current descendants.
    # A live override is authoritative for its typed path, however.  Do not
    # re-admit the pristine source span when that path already has a live entry:
    # a prior patch may have changed the text so the old witness survives only in
    # an identically worded sibling (the PL 114-22 / 18 U.S.C. §3014 ``(B)`` and
    # ``(C)`` list is the regression).  Searching that stale representation would
    # widen the anchor across the mutation boundary and append a child in the
    # wrong subsection (AGENTS.md §1.12: no semantic reach-back).
    if before_section is not None:
        for node in split_statutory_subsections(before_section)[0]:
            node_segments = _subsection_segments(node.address)
            if (
                len(node_segments) > len(segments)
                and _subsection_segments_prefix(node_segments, segments)
                and (
                    not any(
                        label == "" for _kind, label in node_segments[len(segments):]
                    )
                    or (
                        include_unlabeled_tail_descendants
                        and not node.text.lstrip().startswith("(")
                    )
                )
            ):
                if node_overrides is not None and any(
                    _subsection_segments_equal(node_segments, live_key)
                    for live_key in node_overrides
                ):
                    continue
                descendant_texts.add(node.text)
    for text in descendant_texts:
        if text not in running:
            # Prefix-match fallback for stale descendant text (composition
            # drift): same approach as the parent-node fallback above.
            prefix_len = min(60, len(text))
            prefix = text[:prefix_len]
            # Search after the typed parent span.  A repeated flush-tail phrase
            # in an earlier sibling is not the descendant of this anchor; using
            # the first raw-text occurrence would widen the replacement across
            # that sibling (the §2243 ``or attempts to do so`` witness).
            start = running.find(prefix, own_end)
            if start == -1:
                continue
            end = min(start + len(text), len(running))
            spans.append((start, end))
            continue
        # A typed parent override normally carries its descendants inline.  In
        # that case the child is already inside the parent's owned span; searching
        # only after ``own_end`` would skip the real child and select an identical
        # phrase from a later sibling (PL 114-22 §3014's duplicated ``(B)/(C)``
        # list is the witness).  The typed path, not the next raw-text occurrence,
        # owns the child location (AGENTS.md §1.12).
        if text in own:
            continue
        # Descendant identity comes from the typed source tree, while this
        # lookup only locates its current live span.  Bound it to the region
        # after the typed parent occurrence so identical text in a preceding
        # sibling cannot be selected by ``str.find``'s first-match behavior.
        start = running.find(text, own_end)
        if start < 0:
            # A prior operation may have folded the descendant into the parent
            # override.  The parent span already owns that text; do not search
            # backwards and accidentally capture a sibling's equal tail.
            continue
        spans.append((start, start + len(text)))
    if not spans:
        return None
    start = min(s[0] for s in spans)
    end = max(s[1] for s in spans)
    return running[start:end]


@dataclass(frozen=True, slots=True)
class _USDryRunInsertAfterTailBoundary:
    """Typed live span split for an INSERT_NODE_AFTER anchor.

    ``structural_text`` is the anchor plus its labeled descendants; the
    ``preserved_tail`` is the contiguous suffix contributed by one or more
    unlabeled source-tree flush nodes.  Keeping this carrier private prevents a
    raw string pair from becoming a semantic operation outside the materializer.
    """

    full_text: str
    structural_text: str
    preserved_tail: str


def _insert_after_unlabeled_tail_boundary(
    operation: LegalOperation,
    anchor_text: str,
    running: str,
    *,
    before_section: UscSection | None,
    node_overrides: NodeOverrides | None,
) -> _USDryRunInsertAfterTailBoundary | None:
    """Return a witnessed anchor/flush split for a lowered node insert.

    The split is deliberately narrower than the ordinary full-subtree anchor
    behavior.  It requires the amendatory lowerer's explicit
    ``RULE_INSERT_NODE_AFTER`` witness, a typed source-tree node with an empty
    label under the anchor, and a unique live span whose structural-only prefix
    is contiguous.  Any ambiguity leaves the established full-subtree path in
    place rather than guessing a new boundary.
    """
    if operation.witness_rule_id != RULE_INSERT_NODE_AFTER:
        return None
    anchor = operation.anchor
    if anchor is None or before_section is None:
        return None
    anchor_segments = _subsection_segments(anchor)
    if not anchor_segments:
        return None
    # The source witness is the paragraph-level construction at issue here.
    # Subsection-level inserts intentionally retain the established full-subtree
    # boundary: their unlabeled tail is part of the subsection's legal body (the
    # Title 23 §313 regression is the negative witness).
    if anchor_segments[-1][0] != "paragraph":
        return None

    # The source split is the authority for whether an unlabeled flush child
    # exists.  Include live override keys as well because an earlier typed patch
    # may have changed that child's text while retaining its identity.
    empty_tail_present = any(
        _subsection_segments_prefix(_subsection_segments(node.address), anchor_segments)
        and any(
            label == ""
            for _kind, label in _subsection_segments(node.address)[len(anchor_segments) :]
        )
        for node in split_statutory_subsections(before_section)[0]
    )
    if not empty_tail_present and node_overrides is not None:
        empty_tail_present = any(
            _subsection_segments_prefix(key, anchor_segments)
            and any(label == "" for _kind, label in key[len(anchor_segments) :])
            for key in node_overrides
        )
    if not empty_tail_present:
        return None

    structural_text = _running_subtree_text(
        before_section,
        anchor,
        running,
        node_overrides,
        include_unlabeled_tail_descendants=False,
    )
    if structural_text is None or structural_text == anchor_text:
        return None
    if not anchor_text.startswith(structural_text):
        return None

    # Require one exact live occurrence and the same start offset for both
    # spans.  This keeps repeated prose from becoming an implicit target
    # resolver and makes the preserved suffix a source-owned witness.
    if running.count(anchor_text) != 1 or running.count(structural_text) != 1:
        return None
    full_start = running.find(anchor_text)
    structural_start = running.find(structural_text)
    if full_start < 0 or structural_start != full_start:
        return None
    preserved_tail = anchor_text[len(structural_text) :]
    if not preserved_tail.strip():
        return None
    return _USDryRunInsertAfterTailBoundary(
        full_text=anchor_text,
        structural_text=structural_text,
        preserved_tail=preserved_tail,
    )


def _renumber_destination_used_later(
    operation: LegalOperation,
    later_operations: Sequence[LegalOperation],
    before_section: UscSection | None,
    prior_operations: Sequence[LegalOperation] = (),
) -> bool:
    """Whether a RENUMBER destination is needed by a later operation.

    Rekeying an entire live subtree is only needed when a later source instruction
    explicitly addresses a newly named node (or one of its descendants) that is
    absent from the before-edition source tree. A later source-owned REPLACE/REPEAL
    of an ancestor also needs the rekeyed destination: the ancestor operation owns
    the complete live subtree, and omitting a renamed child from the typed index
    would leave that child outside the replacement span. A prior typed repeal that
    frees an otherwise occupied destination is an equivalent witness: the later
    target must see the live destination created by this operation. The look-ahead
    is local to one ordered section composition and carries no semantic authority
    beyond those explicit source operations.
    """
    if operation.destination is None:
        return False
    destination_path = operation.destination.path
    for later in later_operations:
        for address in (later.target, later.anchor):
            if address is None:
                continue
            if not _address_path_prefix(address.path, destination_path):
                # A later ancestor replacement/repeal owns the complete subtree.
                # Preserve the renamed destination in the live typed index so the
                # ancestor's source-owned span includes it; otherwise a same-wave
                # ``(8) -> (10)`` followed by ``replace subsection (a)`` leaves
                # paragraph (10) stranded after the replacement.
                if (
                    address is later.target
                    and later.action in (StructuralAction.REPLACE, StructuralAction.REPEAL)
                    and _address_path_prefix(destination_path, address.path)
                ):
                    return True
                # A later ancestor-scoped each-place patch also owns the complete
                # live subtree.  Retain every typed descendant rekeyed by this
                # redesignation so the patch can visit moved paragraphs without
                # reaching back to their stale pre-renumber labels.  The
                # occurrence/mode witness is deliberately narrow: terminal
                # ``occurrence=-1, mode=Last`` edits remain node-local and do not
                # need a subtree-wide identity rekey.
                if (
                    address is later.target
                    and later.action is StructuralAction.TEXT_PATCH
                    and later.text_patch is not None
                    and later.text_patch.selector.occurrence == -1
                    and later.text_patch.selector.occurrence_mode == "Auto"
                    and _address_path_prefix(destination_path, address.path)
                ):
                    return True
                # A later source-owned append/insert anchored at that ancestor
                # also needs the rekeyed destination in its live subtree.  Without
                # this witness, a compound ``strike ... and redesignate ...``
                # followed by ``insert at the end of subsection (a)`` computes the
                # append boundary from only the still-indexed siblings and inserts
                # before the newly renamed node (silent sibling reordering).
                if (
                    later.action is StructuralAction.INSERT
                    and later.anchor is not None
                    and address == later.anchor
                    and _address_path_prefix(destination_path, address.path)
                ):
                    return True
                continue
            if _locate_subsection_text_resolved(before_section, address) is None:
                return True
            # The destination can be present in the pristine tree but be freed by
            # an earlier source operation in this same composition.  Keep the
            # rekeyed node addressable for the later typed target; the live
            # pending-crosswalk carrier still prevents an occupied overwrite.
            for prior in prior_operations:
                if prior.action is StructuralAction.REPEAL and _address_path_prefix(
                    prior.target.path, destination_path
                ):
                    return True
    return False


@lru_cache(maxsize=128)
def _label_followed_by_space_pattern(label: str) -> re.Pattern[str]:
    """Compile the ``<label>`` plus trailing-space matcher once per source label."""
    return compile_classifier_regex(
        rf"(?<!\w){re.escape(label)}\s+",
        classifier_id="us.dry_run.label_followed_by_space",
        enable_prefilter=False,
    )


@lru_cache(maxsize=512)
def _word_boundary_pattern(match_text: str) -> re.Pattern[str]:
    """Compile and cache a word-boundary pattern for an alphabetic amendatory token.

    Per AGENTS.md §2.7: per-provision ``re.compile(rf\"(?<!\\w){re.escape(match_text)}(?!\\w)\")``
    calls dominated compile cost. The set of distinct quoted amendatory tokens is
    small and repeats heavily across ops (``'or'``, ``'and'``, ``'shall'`` ...),
    so a bounded LRU cache is sound.
    """
    return compile_classifier_regex(
        rf"(?<!\w){re.escape(match_text)}(?!\w)",
        classifier_id="us.dry_run.word_boundary_token",
        enable_prefilter=False,
    )


def _token_in_text(text: str, match_text: str) -> bool:
    """True when ``text`` contains ``match_text`` as a standalone token.

    Alphabetic tokens use word-boundary matching (see
    :func:`_replace_token_in_text`).  Non-alphabetic tokens use literal
    substring presence.
    """
    if match_text.isalpha():
        return _word_boundary_pattern(match_text).search(text) is not None
    return match_text in text


def _token_count_in_text(text: str, match_text: str) -> int:
    """Count occurrences of ``match_text`` as a standalone token."""
    if match_text.isalpha():
        return len(_word_boundary_pattern(match_text).findall(text))
    return text.count(match_text)


_IDEMPOTENT_TEXT_INSERT_RULES = frozenset(
    {
        RULE_INSERT_AFTER,
        RULE_INSERT_BEFORE,
        RULE_INSERT_AFTER_QUOTED_CONTENT,
        RULE_INSERT_AFTER_UNQUOTED_ANCHOR,
        RULE_INSERT_BEFORE_QUOTED_CONTENT,
        RULE_INSERT_PUNCT_WORD_ANCHOR,
    }
)
_IDEMPOTENT_TEXT_INSERT_AFTER_RULES = frozenset(
    {
        RULE_INSERT_AFTER,
        RULE_INSERT_AFTER_QUOTED_CONTENT,
        RULE_INSERT_AFTER_UNQUOTED_ANCHOR,
        RULE_INSERT_PUNCT_WORD_ANCHOR,
    }
)
_IDEMPOTENT_TEXT_INSERT_BEFORE_RULES = frozenset(
    {
        RULE_INSERT_BEFORE,
        RULE_INSERT_BEFORE_QUOTED_CONTENT,
        RULE_INSERT_PUNCT_WORD_ANCHOR,
    }
)


def _idempotent_text_insert_observation(
    operation: LegalOperation,
    target_text: str,
) -> USDryRunIdempotentTextInsertObservation | None:
    """Witness an already-present typed insert without composing it twice.

    The lowerer has already joined the typed anchor and inserted operand into the
    replacement.  At this seam we only inspect that typed replacement: a unique
    anchor plus an exact adjacent suffix/prefix is enough to prove that this
    particular insert has already been applied.  Each-place and terminal selectors
    stay out of this lane because one adjacent match cannot prove all targeted
    occurrences are present.
    """
    if operation.witness_rule_id not in _IDEMPOTENT_TEXT_INSERT_RULES:
        return None
    patch = operation.text_patch
    if patch is None:
        return None
    selector = patch.selector
    if selector.selection in {
        TextOccurrenceSelection.EACH,
        TextOccurrenceSelection.LAST,
    }:
        return None
    if selector.occurrence == -1 or selector.occurrence_mode == "Last":
        return None
    anchor = selector.match_text
    if _token_count_in_text(target_text, anchor) != 1:
        return None
    replacement = patch.replacement if patch.kind is TextPatchKindEnum.REPLACE else ""
    if not replacement:
        return None

    if anchor.isalpha():
        match = _word_boundary_pattern(anchor).search(target_text)
        if match is None:
            return None
        start, end = match.start(), match.end()
    else:
        start = target_text.find(anchor)
        if start < 0:
            return None
        end = start + len(anchor)

    witness_rule_id = operation.witness_rule_id
    if (
        witness_rule_id in _IDEMPOTENT_TEXT_INSERT_AFTER_RULES
        and replacement.startswith(anchor)
    ):
        inserted = replacement[len(anchor) :]
        if inserted and target_text.startswith(inserted, end):
            return USDryRunIdempotentTextInsertObservation(
                op_id=operation.op_id,
                target_address=str(operation.target),
                anchor_text=anchor,
                inserted_text=inserted,
                direction="after",
            )
    if (
        witness_rule_id in _IDEMPOTENT_TEXT_INSERT_BEFORE_RULES
        and replacement.endswith(anchor)
    ):
        inserted = replacement[: -len(anchor)]
        if inserted and target_text.endswith(inserted, 0, start):
            return USDryRunIdempotentTextInsertObservation(
                op_id=operation.op_id,
                target_address=str(operation.target),
                anchor_text=anchor,
                inserted_text=inserted,
                direction="before",
            )
    return None


def _article_variant_match_anchor(
    *, node_text: str, match_text: str, replacement: str
) -> str | None:
    """Return a unique ``a State``/``the State`` anchor variant, if witnessed."""
    variants: list[str] = []
    if " a State " in match_text and " a State " in replacement:
        variants.append(match_text.replace(" a State ", " the State "))
    if " the State " in match_text and " the State " in replacement:
        variants.append(match_text.replace(" the State ", " a State "))
    for candidate in variants:
        if candidate == match_text:
            continue
        if _token_in_text(node_text, candidate) and _token_count_in_text(
            node_text, candidate
        ) == 1:
            return candidate
    return None


def _apostrophe_variant_match_anchor(
    *, node_text: str, match_text: str
) -> str | None:
    """Return a unique straight/curly-apostrophe spelling of ``match_text``.

    USLM amendment operands preserve typographic apostrophes while some annual
    USC source releases carry the same token with an ASCII apostrophe (and the
    reverse occasionally occurs).  This is a deliberately narrow representation
    recovery: it only considers apostrophe substitutions, requires exactly one
    candidate in the already-resolved target node, and never searches siblings or
    the whole section.  Ambiguous variants remain a typed absent-anchor refusal.
    """
    if not any(char in match_text for char in ("'", "‘", "’")):
        return None
    candidates: set[str] = set()
    if "'" in match_text:
        candidates.update((match_text.replace("'", "‘"), match_text.replace("'", "’")))
    else:
        candidates.add(match_text.translate({ord("‘"): "'", ord("’"): "'"}))
    present = tuple(
        candidate
        for candidate in sorted(candidates)
        if candidate != match_text
        and _token_in_text(node_text, candidate)
        and _token_count_in_text(node_text, candidate) == 1
    )
    return present[0] if len(present) == 1 else None


def _us_dry_run_replace_count(
    selector: TextSelector,
) -> tuple[int, bool, int | None]:
    """Return ``(count, last_once, zero_based_nth)`` for one US selector.

    An explicit selection wins. Otherwise :func:`us_occurrence_selection`
    reads the legacy integer. A legacy positive integer stays first-only in
    this materializer; the structured apply path owns that 0-based index.
    """

    if selector.selection is None:
        choice = us_occurrence_selection(selector.occurrence, selector.occurrence_mode)
        if choice is TextOccurrenceSelection.NTH:
            return (1, False, None)
    else:
        choice = selector.selection
    if choice is TextOccurrenceSelection.EACH:
        return (-1, False, None)
    if choice is TextOccurrenceSelection.LAST:
        return (1, True, None)
    if choice is TextOccurrenceSelection.FIRST:
        return (1, False, None)
    if choice is TextOccurrenceSelection.NTH:
        if selector.occurrence < 1:
            raise ValueError("US Nth selection requires occurrence >= 1")
        return (1, False, selector.occurrence - 1)
    raise ValueError(f"US text apply cannot apply {choice!r}")


def _replace_token_in_text(
    text: str,
    match_text: str,
    replacement: str,
    count: int,
    *,
    last_occurrence: bool = False,
) -> str:
    """Apply a text patch with word-boundary safety for alphabetic tokens.

    When a quoted amendatory token is a single alphabetic word (``'or'``,
    ``'and'``), a literal string replacement can maim unrelated words that happen
    to contain it (``order`` -> ``der``).  A word-boundary match is what the
    enacted quotation means: replace the standalone word, not a substring inside
    another word.

    Non-alphabetic tokens (``120``, ``15-year``, ``; or``) keep the existing
    literal semantics so phrase-shape patches continue to work unchanged.

    ``last_occurrence=True`` overrides the legacy ``count=-1`` ALL semantics
    (``str.replace(count=-1)`` and ``re.sub(count=0)`` both mean EVERY match —
    silently multiplying the op's effect across every period in a multi-sentence
    section). Set by ``_apply_text_patch_with_tail_dispatch`` when the op's
    ``TextSelector.occurrence_mode == "Last"`` (terminal-punct edits that name a
    single "the period at the end" anchor, not every period — AGENTS.md §0: no
    silent mutation beyond the target region).
    """
    if last_occurrence:
        if match_text.isalpha():
            pattern = _word_boundary_pattern(match_text)
            matches = list(pattern.finditer(text))
        else:
            matches = [
                (m.start(), m.end())
                for m in re.finditer(re.escape(match_text), text)
            ]
        if not matches:
            return text
        last_start, last_end = (
            (matches[-1].start(), matches[-1].end())
            if not isinstance(matches[-1], tuple)
            else matches[-1]
        )
        insert = replacement or ""
        # OLRC terminal-period-strike courtesy space (F3, §50:3919
        # ``componentor`` -> ``component or``). "Strike the period at the end and
        # insert 'or as a member of the Space Force.'" removes a sentence-terminal
        # period that directly abutted the preceding word (``reserve component.``);
        # mechanically concatenating the inserted continuation yields ``reserve
        # componentor``. When the STRUCK token is exactly a bare period, it directly
        # follows a word character, and the inserted continuation is a WORD-INITIAL
        # multi-word CLAUSE (contains an internal space), the enacted continuation is a
        # new clause of the same sentence and the OLRC renders a single separating
        # space. Insert it. NARROW by construction: only a bare-``.`` last-occurrence
        # strike whose removed period joined a word to a multi-word continuation clause
        # — never a phrase strike, a punctuation-led insert (``; and``, ``, or``), or a
        # single-token replacement (§0: no mutation beyond the struck terminal period).
        if (
            match_text == "."
            and last_start > 0
            and text[last_start - 1].isalnum()
            and insert[:1].isalnum()
            and " " in insert.strip()
        ):
            insert = " " + insert
        return text[:last_start] + insert + text[last_end:]
    if match_text.isalpha():
        pattern = _word_boundary_pattern(match_text)
        new_text = pattern.sub(replacement or "", text, count=count if count != -1 else 0)
        return new_text
    return text.replace(match_text, replacement or "", count)


def _replace_nth_token_in_text(
    text: str, *, match_text: str, replacement: str, occurrence: int
) -> str:
    """Replace one zero-based occurrence using the normal token boundaries."""
    if occurrence < 0:
        return text
    if match_text.isalpha():
        matches = list(_word_boundary_pattern(match_text).finditer(text))
    else:
        matches = list(re.finditer(re.escape(match_text), text))
    if occurrence >= len(matches):
        return text
    match = matches[occurrence]
    return text[: match.start()] + replacement + text[match.end() :]


def _token_match_spans(text: str, match_text: str) -> tuple[tuple[int, int], ...]:
    """Return typed token spans using the same boundary rules as replacement."""
    if match_text.isalpha():
        return tuple(
            (match.start(), match.end())
            for match in _word_boundary_pattern(match_text).finditer(text)
        )
    return tuple(
        (match.start(), match.end())
        for match in re.finditer(re.escape(match_text), text)
    )


def _sentence_parent_original_occurrence(
    operation: LegalOperation,
    *,
    before_section: UscSection | None,
    target_text: str,
    match_text: str,
) -> tuple[int | None, bool]:
    """Map one original sentence-parent anchor onto the running node.

    A sentence-parent scope is structural evidence, but a preceding sibling
    patch may introduce the same quoted token before the original occurrence
    (PL 114-92 §512(2)(A)/(B) is the witness).  When the before-edition target
    contains exactly one match and the running node contains several, use the
    unchanged typed context immediately around the original match to identify
    its live ordinal.  ``(None, True)`` means the mapping was ambiguous and the
    caller must refuse; ordinary first-occurrence replacement is never used as
    an implicit fallback for this scoped family.
    """
    if RULE_SENTENCE_PARENT_SCOPE not in operation.provenance_tags:
        return None, False
    if before_section is None or operation.text_patch is None:
        return None, False
    original_text = _running_node_text(
        before_section,
        operation.target,
        before_section.statutory_text,
        None,
    )
    if original_text is None:
        return None, False
    original_spans = _token_match_spans(original_text, match_text)
    running_spans = _token_match_spans(target_text, match_text)
    if len(original_spans) != 1 or len(running_spans) <= 1:
        return None, False
    original_start, original_end = original_spans[0]
    # Keep the context bounded.  It is a source-node witness, not a second
    # semantic parser, and exact uniqueness is required on both sides.
    prefix = original_text[max(0, original_start - 96) : original_start]
    suffix = original_text[original_end : original_end + 128]
    candidates: list[int] = []
    for index, (start, end) in enumerate(running_spans):
        if prefix and not target_text[max(0, start - len(prefix)) : start].endswith(
            prefix
        ):
            continue
        if suffix and not target_text[end : end + len(suffix)].startswith(suffix):
            continue
        candidates.append(index)
    if len(candidates) == 1:
        return candidates[0], False
    return None, True


def _replace_token_tail_in_text(text: str, match_text: str, replacement: str, count: int) -> str:
    """Open-ended tail strike: replace from the anchor to the node end.

    A "striking 'X' and all that follows and inserting 'Y'" instruction deletes
    everything from the anchor to the end of the target node and inserts Y. We
    locate the anchor the same way :func:`_replace_token_in_text` does (word
    boundary for alphabetic tokens, literal otherwise) and drop the tail after it.

    The deletion always runs to the end of the node, so the LEFTMOST anchor's
    cut subsumes every later (rightward) anchor: there is exactly one meaningful
    cut point regardless of ``count``. An "each place" tail strike (``count ==
    -1``) is therefore identical to a first-occurrence tail strike — both cut at
    the leftmost anchor and append the replacement once. (Earlier code looped
    right-to-left rebuilding ``text`` from each anchor; that happened to land on
    the same leftmost result but read as a multi-occurrence rewrite, which a
    tail-to-end strike can never be.)
    """
    if not match_text:
        return text
    if match_text.isalpha():
        pattern = _word_boundary_pattern(match_text)
        starts = [m.start() for m in pattern.finditer(text)]
    else:
        starts = [m.start() for m in re.finditer(re.escape(match_text), text)]
    if not starts:
        return text
    return text[: starts[0]] + (replacement or "")


def _replace_token_through_in_text(
    text: str,
    start_text: str,
    end_text: str,
    replacement: str,
    count: int,
    *,
    terminal_end: bool = False,
) -> str | None:
    """Bounded tail strike: delete from ``start_text`` THROUGH ``end_text``.

    Mirrors the open-ended tail strike, but stops the deletion at the END
    anchor (inclusive) instead of running to the end of the target node.
    Used for the "striking 'OLD' and all that follows through 'END' [and inserting
    'NEW']" family: the right-side text after END survives the op.  When
    ``terminal_end`` is true, the typed endpoint is a source-named terminal mark
    (for example ``the period at the end``); the rightmost mark is selected and
    any non-whitespace text after it causes a refusal.

    The first (leftmost) ``start_text`` locates the deletion start; the
    first ``end_text`` occurrence strictly AFTER that start locates the
    inclusive right bound. Returns the patched text, or ``None`` when either
    anchor is absent or out of order (in which case the caller should refuse
    the op as an absent-target condition, not produce a wrong materialization).
    """
    if not start_text or not end_text:
        return text
    # Mirror _replace_token_tail_in_text's leftmost-start heuristic: use a
    # word-boundary pattern for alphabetic anchors (so "Definitions" doesn't
    # match inside "Definitions/foo"); use a literal find otherwise.
    if start_text.isalpha():
        start_pattern = _word_boundary_pattern(start_text)
        sm = start_pattern.search(text)
        if sm is None:
            return None
        start_pos = sm.start()
        after_start = sm.end()
    else:
        start_pos = text.find(start_text)
        if start_pos == -1:
            return None
        after_start = start_pos + len(start_text)
    end_start = text.rfind(end_text, after_start) if terminal_end else text.find(
        end_text, after_start
    )
    if end_start == -1:
        return None
    end_pos = end_start + len(end_text)
    if terminal_end and text[end_pos:].strip():
        return None
    # Delete [start_text..end_text] inclusive, insert the replacement at the
    # START anchor's position, and PRESERVE the right-side text after END. The
    # earlier form dropped ``text[end_pos:]`` — silently destroying every byte
    # after the END anchor (forbidden by AGENTS.md §0 over-repeal). The
    # bounded deletion's whole point is that the inventoried text after END
    # survives the op.
    return text[:start_pos] + (replacement or "") + text[end_pos:]


def _apply_text_patch_with_tail_dispatch(
    operation: LegalOperation,
    text: str,
    *,
    match_text: str,
    replacement: str,
    count: int,
) -> str | None:
    """Dispatch a text patch by the operation's tail-provenance tag and selector.

    Routes the patch through one of three sibling functions:
      * THROUGH_TAIL — bounded [start..end] deletion + replacement
      * TAIL — open-ended deletion from start through end of node + replacement
      * regular — first/each occurrence replace

    Returns ``None`` when the THROUGH family cannot find its end anchor in the
    running text (the materializer should refuse, mirroring an absent-anchor
    refusal, rather than produce a wrong cut). For the TAIL/regular paths the
    existing helpers return the input text unchanged when anchors are missing
    (preserving their current behavior at section-level fallback sites).
    """
    if (
        RULE_STRIKE_INSERT_THROUGH_TAIL in operation.provenance_tags
        or RULE_STRIKE_INSERT_THROUGH_TAIL_PAYLOAD in operation.provenance_tags
        or RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT in operation.provenance_tags
    ):
        end_match = (
            operation.text_patch.selector.end_match_text
            if operation.text_patch is not None
            else None
        ) or ""
        return _replace_token_through_in_text(
            text,
            match_text,
            end_match,
            replacement,
            count,
            terminal_end=(
                RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT
                in operation.provenance_tags
            ),
        )
    if (
        RULE_STRIKE_INSERT_TAIL in operation.provenance_tags
        or RULE_STRIKE_INSERT_TAIL_PUNCT_WORD in operation.provenance_tags
    ):
        return _replace_token_tail_in_text(text, match_text, replacement, count)
    if EXPLICIT_TEXT_OCCURRENCE_PROVENANCE in operation.provenance_tags:
        selector = operation.text_patch.selector if operation.text_patch is not None else None
        if selector is not None and selector.occurrence >= 0:
            if _token_count_in_text(text, match_text) <= selector.occurrence:
                return None
            return _replace_nth_token_in_text(
                text,
                match_text=match_text,
                replacement=replacement or "",
                occurrence=selector.occurrence,
            )
    selector = operation.text_patch.selector if operation.text_patch is not None else None
    nth_index: int | None = None
    if selector is not None and selector.selection is not None:
        count, last_occurrence, nth_index = _us_dry_run_replace_count(selector)
        if nth_index is not None:
            return _replace_nth_token_in_text(
                text,
                match_text=match_text,
                replacement=replacement or "",
                occurrence=nth_index,
            )
    else:
        last_occurrence = selector is not None and selector.occurrence_mode == "Last"
    return _replace_token_in_text(
        text, match_text, replacement, count, last_occurrence=last_occurrence
    )


def _undesignated_paragraph_segments(index: int) -> tuple[tuple[str, str], ...]:
    return (("undesignated_paragraph", str(index)),)


def _apply_text_patch_to_undesignated_paragraph(
    operation: LegalOperation,
    before_text: str,
    *,
    before_section: UscSection | None,
    node_overrides: NodeOverrides | None,
    match_text: str,
    replacement: str,
) -> tuple[str, str, str] | USDryRunRefusal:
    """Apply a provenance-tagged patch inside the named undesignated paragraph.

    The selector occurrence carries the statutory paragraph ordinal emitted from
    source prose such as "in the second undesignated paragraph"; it is not a
    global occurrence of ``match_text``. Patching is confined to that paragraph's
    current text and remains visible through ``node_overrides`` for subsequent
    sibling ops in the same paragraph.
    """
    patch = operation.text_patch
    if patch is None:
        return USDryRunRefusal(
            op_id=operation.op_id,
            rule_id=US_DRY_RUN_REFUSED_NO_TEXT_PATCH_RULE_ID,
            message="text op carries no text_patch; cannot materialize",
            target_address=str(operation.target),
        )
    if before_section is None:
        return USDryRunRefusal(
            op_id=operation.op_id,
            rule_id=US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID,
            message=(
                "undesignated-paragraph scoped text patch has no parsed before "
                "section; refusing rather than applying a section-wide string patch"
            ),
            target_address=str(operation.target),
        )
    paragraphs = before_section.paragraphs
    if not paragraphs:
        return USDryRunRefusal(
            op_id=operation.op_id,
            rule_id=US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID,
            message=(
                "undesignated-paragraph scoped text patch found no parsed "
                "statutory paragraphs in the before section"
            ),
            target_address=str(operation.target),
        )
    if patch.selector.occurrence_mode == "Last":
        paragraph_index = len(paragraphs) - 1
    else:
        paragraph_index = patch.selector.occurrence
    if paragraph_index < 0 or paragraph_index >= len(paragraphs):
        return USDryRunRefusal(
            op_id=operation.op_id,
            rule_id=US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID,
            message=(
                f"undesignated paragraph ordinal {paragraph_index} outside "
                f"parsed before-section paragraph count {len(paragraphs)}"
            ),
            target_address=str(operation.target),
        )
    segments = _undesignated_paragraph_segments(paragraph_index)
    paragraph_text = (
        node_overrides.get(segments)
        if node_overrides is not None
        else None
    ) or paragraphs[paragraph_index].text
    if not _token_in_text(paragraph_text, match_text):
        return _refuse_absent_text_target(
            operation,
            absent_kind="match anchor in undesignated paragraph",
            absent_text=match_text,
        )
    new_paragraph_text = _apply_text_patch_with_tail_dispatch(
        operation,
        paragraph_text,
        match_text=match_text,
        replacement=replacement or "",
        count=1,
    )
    if new_paragraph_text is None:
        end_match = patch.selector.end_match_text or match_text
        return _refuse_absent_text_target(
            operation,
            absent_kind="through end anchor in undesignated paragraph",
            absent_text=end_match,
        )
    if paragraph_text not in before_text:
        return USDryRunRefusal(
            op_id=operation.op_id,
            rule_id=US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID,
            message=(
                "current undesignated paragraph text is not locatable in the "
                "running section composition"
            ),
            target_address=str(operation.target),
        )
    materialized = before_text.replace(paragraph_text, new_paragraph_text, 1)
    if node_overrides is not None:
        node_overrides[segments] = new_paragraph_text
    return (materialized, "", "")


def _subtree_overrides(
    node_overrides: NodeOverrides,
    target_segments: tuple[tuple[str, str], ...],
) -> dict[tuple[tuple[str, str], ...], str]:
    """Return descendant node-override entries strictly under ``target_segments``."""
    return {
        key: text
        for key, text in node_overrides.items()
        if len(key) > len(target_segments)
        and _subsection_segments_prefix(key, target_segments)
    }


def _apply_text_patch_to_target_subtree(
    before_text: str,
    *,
    target_segments: tuple[tuple[str, str], ...],
    match_text: str,
    replacement: str,
    count: int,
    last_occurrence: bool = False,
    node_overrides: NodeOverrides,
) -> str | None:
    """Apply a token-level text patch across the target node's subtree.

    The source may direct an edit at a container (e.g. ``paragraph (4)``) while
    the marked token (``120``) actually lives in deeper descendants (clause i of
    subparagraph (A), clause i of subparagraph (B)).  ``split_statutory_subsections``
    stores each descendant as its own node, so a single-container patch may not
    find the anchor in the immediate node text.

    When the immediate container does not carry the anchor, this helper locates
    every descendant node under the target that *does* contain the anchor, maps
    those nodes to their current spans in the running section text, and applies
    the patch within those spans only.  It never widens the edit outside the
    target subtree.

    Returns the materialized section text, or ``None`` when no descendant span
    contains the anchor (in which case the caller should treat the op as an
    absent anchor, not a wrong materialization).
    """
    subtree = _subtree_overrides(node_overrides, target_segments)
    if not subtree:
        return None

    # Locate every descendant node that currently carries the anchor and map it
    # to a concrete span in the running section text.
    hits: list[tuple[tuple[tuple[str, str], ...], int, int, str]] = []
    used: list[tuple[int, int]] = []
    candidates: list[
        tuple[tuple[tuple[str, str], ...], str]
    ] = sorted(
        ((key, text) for key, text in subtree.items() if _token_in_text(text, match_text)),
        key=lambda item: (len(item[0]), item[0]),
    )
    # Prefer the deepest (longest key) node at a given text position; run-in
    # heads appear as multiple ancestor/descendant keys sharing the same line,
    # and the deepest key is the most precise addressable unit.
    for key, node_text in reversed(candidates):
        start = before_text.find(node_text)
        if start == -1:
            # The stored node text may be stale after a sibling op patched the
            # parent (the ancestor refresh in _refresh_ancestor_overrides may
            # have introduced minor text shifts that make the full stored span
            # no longer an exact substring of the running text). Try a PREFIX
            # match: the first 60 chars of the node text (which include the
            # leading enumerator marker like "(A)" or "(1)") are unique enough
            # to locate the node. §0-safe: we only extend the span to the stored
            # text's length, never beyond — we're locating the same node, not
            # hijacking a sibling.
            prefix_len = min(60, len(node_text))
            prefix = node_text[:prefix_len]
            start = before_text.find(prefix)
            if start == -1:
                continue
            # Extend to the stored text's length (or to the next section
            # boundary if the running text is shorter — the node may have been
            # truncated by a sibling op's ancestor refresh).
            end = min(start + len(node_text), len(before_text))
        else:
            end = start + len(node_text)
        if any(start < u_end and end > u_start for u_start, u_end in used):
            continue
        used.append((start, end))
        # Use the ACTUAL running text at the located span, not the stored text —
        # this ensures the patch composes on the live text, not the stale copy.
        actual_node_text = before_text[start:end]
        hits.append((key, start, end, actual_node_text))
    if not hits:
        return None

    # Sort spans left-to-right so first-occurrence semantics follow reading order.
    hits.sort(key=lambda h: h[1])

    materialized = before_text
    if last_occurrence:
        # ``occurrence_mode="Last"`` is not an each-place instruction. It names
        # the terminal/rightmost occurrence inside the proven target subtree, so
        # only the rightmost descendant span may be edited.
        for key, start, end, node_text in sorted(hits, key=lambda h: h[1], reverse=True):
            new_node_text = _replace_token_in_text(
                node_text,
                match_text,
                replacement or "",
                -1,
                last_occurrence=True,
            )
            if new_node_text == node_text:
                continue
            materialized = materialized[:start] + new_node_text + materialized[end:]
            node_overrides[key] = new_node_text
            for k in list(node_overrides):
                if (
                    len(k) > len(target_segments)
                    and _subsection_segments_prefix(k, target_segments)
                    and node_overrides[k] == node_text
                ):
                    node_overrides[k] = new_node_text
            _refresh_ancestor_overrides(
                node_overrides, key, node_text, new_node_text, materialized
            )
            return materialized
        return None

    if count == -1:
        # Process right-to-left so earlier span indices stay valid after edits.
        for key, start, end, node_text in sorted(hits, key=lambda h: h[1], reverse=True):
            new_node_text = _replace_token_in_text(node_text, match_text, replacement or "", -1)
            materialized = materialized[:start] + new_node_text + materialized[end:]
            node_overrides[key] = new_node_text
            # Keep run-in-duplicate ancestor/descendant keys consistent.
            for k in list(node_overrides):
                if (
                    len(k) > len(target_segments)
                    and _subsection_segments_prefix(k, target_segments)
                    and node_overrides[k] == node_text
                ):
                    node_overrides[k] = new_node_text
        # Ancestor entries still contain the old descendant text; refresh them so a
        # later op that needs the parent span (e.g. add-at-end of the parent) can
        # locate it in the running text.
        for key, _start, _end, node_text in hits:
            _refresh_ancestor_overrides(
                node_overrides, key, node_text, node_overrides[key], materialized
            )
        return materialized

    # First-occurrence mode: replace the leftmost match that falls inside a
    # descendant span.  This mirrors the single-node behaviour where ``count==1``
    # consumes the first remaining match in reading order.
    for key, start, end, node_text in hits:
        # The leftmost standalone match inside this descendant node is what a
        # first-occurrence token-strike means.
        new_node_text = _replace_token_in_text(node_text, match_text, replacement or "", 1)
        if new_node_text == node_text:
            continue
        materialized = materialized[:start] + new_node_text + materialized[end:]
        node_overrides[key] = new_node_text
        for k in list(node_overrides):
            if (
                len(k) > len(target_segments)
                and _subsection_segments_prefix(k, target_segments)
                and node_overrides[k] == node_text
            ):
                node_overrides[k] = new_node_text
        _refresh_ancestor_overrides(
            node_overrides, key, node_text, new_node_text, materialized
        )
        return materialized

    return None


def _entry_partial_for_section(entry: str, section: str) -> bool:
    """True when a typed exception entry names a SUB-UNIT of ``section``.

    Whole-section entries (``s:<sec>``) never reach the materializer for their
    own section (the fan-out drops the section entirely); a sub-unit entry
    (``s:<sec>:<lbl>...``) or a first-instance entry (``first:s:<sec>...``)
    must be honored span-precisely here.
    """
    body = entry.removeprefix("first:")
    parts = body.split(":")
    if len(parts) < 2 or parts[0] != "s" or parts[1] != section:
        return False
    return len(parts) > 2 or entry.startswith("first:")


def _apply_each_place_patch_protected(
    running: str,
    before_section: UscSection | None,
    node_overrides: NodeOverrides | None,
    operation: LegalOperation,
    *,
    match_text: str,
    replacement: str,
    partial_entries: tuple[str, ...],
    op_id: str,
) -> str | None:
    """Each-place replace over ``running``, protecting excepted sub-unit spans.

    Applies the patch to every occurrence of ``match_text`` EXCEPT occurrences
    inside a protected sub-unit span (``s:<sec>:<lbl>...`` — the whole named
    unit is exempt) and, for ``first:``-prefixed entries, the FIRST occurrence
    inside the named unit's span (AIA §20(j)(2)(D)/(M): "The first instance of
    the use of such term in section 111(b)(8)"). Spans are located in the
    RUNNING text via the same node-location machinery every sub-section patch
    uses. Returns ``None`` when a protected unit cannot be located — the caller
    refuses the op rather than striking text an enacted exception protects.
    """
    protected_full: list[tuple[int, int]] = []
    protected_first: list[tuple[int, int]] = []
    for entry in partial_entries:
        is_first = entry.startswith("first:")
        parts = entry.removeprefix("first:").split(":")
        labels = parts[2:]
        if not is_first and not labels:
            # A whole-section entry for THIS section should have been dropped at
            # fan-out; reaching here means the footing is inconsistent — refuse.
            return None
        if len(labels) > len(_USC_LADDER):
            return None
        addr = LegalAddress(
            path=tuple(operation.target.path[:2])
            + tuple((_USC_LADDER[i], label) for i, label in enumerate(labels))
        )
        if labels:
            node_text = _running_node_text(
                before_section, addr, running, node_overrides, op_id=op_id
            )
            if node_text is None:
                return None
            start = running.find(node_text)
            if start < 0:
                return None
            span = (start, start + len(node_text))
        else:
            # ``first:s:<sec>`` with no sub-unit: the whole section is the span.
            span = (0, len(running))
        (protected_first if is_first else protected_full).append(span)

    if match_text.isalpha():
        # lawvm-regex: owning_parser each-place occurrence enumeration over the section-text apply surface
        occurrences = [
            m.span() for m in _word_boundary_pattern(match_text).finditer(running)
        ]
    else:
        occurrences = [
            # lawvm-regex: owning_parser each-place occurrence enumeration over the section-text apply surface
            m.span() for m in re.finditer(re.escape(match_text), running)
        ]

    protected_indices: set[int] = set()
    for span_start, span_end in protected_full:
        for i, (o_start, o_end) in enumerate(occurrences):
            if o_start >= span_start and o_end <= span_end:
                protected_indices.add(i)
    for span_start, span_end in protected_first:
        for i, (o_start, o_end) in enumerate(occurrences):
            if o_start >= span_start and o_end <= span_end:
                protected_indices.add(i)
                break

    out: list[str] = []
    cursor = 0
    for i, (o_start, o_end) in enumerate(occurrences):
        if i in protected_indices:
            continue
        out.append(running[cursor:o_start])
        out.append(replacement)
        cursor = o_end
    out.append(running[cursor:])
    return "".join(out)


def _materialize_structural_end_tail_replace(
    operation: LegalOperation,
    before_text: str,
    *,
    before_section: UscSection | None,
    node_overrides: NodeOverrides | None,
    recoveries: list[USDryRunTargetRecovery] | None,
    full_subtree_overrides: set[tuple[tuple[str, str], ...]] | None,
) -> tuple[str, str, str] | USDryRunRefusal:
    """Replace a typed parent prefix through one typed child, preserving siblings.

    The source instruction says ``... all that follows through the end of
    paragraph (1)`` while its payload carries the *new subsection* (heading plus
    paragraph (1)).  A generic subsection REPLACE would delete paragraph (2) and
    violate the mutation boundary.  This seam therefore uses the typed payload's
    first direct paragraph as the endpoint, replaces the existing parent prefix
    through that child, and leaves every later sibling span untouched.  A narrow
    contiguous multi-paragraph payload is also admitted when the source supplies
    a new paragraph immediately after the endpoint; during that transient
    duplicate-label state the parent text remains authoritative and child-level
    indexing is deferred until a later typed operation restores unique labels.
    """
    payload = operation.payload
    target = operation.target
    if (
        operation.action is not StructuralAction.REPLACE
        or target.leaf_kind() != "subsection"
        or payload is None
        or payload.kind is not IRNodeKind.SUBSECTION
        or not payload.label
        or _normalized_label_key(payload.label)
        != _normalized_label_key(target.leaf_label())
    ):
        return USDryRunRefusal(
            op_id=operation.op_id,
            rule_id=US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID,
            message=(
                "structural-end tail replacement lacks a typed subsection payload "
                "matching its subsection target; refusing rather than replacing a "
                "broader node"
            ),
            target_address=str(target),
            detail={"payload_preview": payload.text[:400] if payload is not None else ""},
        )

    direct_paragraphs = tuple(
        child
        for child in payload.children
        if child.kind is IRNodeKind.PARAGRAPH and child.label
    )
    multi_child_payload = (
        RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END_MULTI_CHILD
        in operation.provenance_tags
    )
    if (not multi_child_payload and len(direct_paragraphs) != 1) or (
        multi_child_payload and len(direct_paragraphs) < 2
    ):
        return USDryRunRefusal(
            op_id=operation.op_id,
            rule_id=US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID,
            message=(
                "structural-end tail replacement payload must carry one typed "
                "direct paragraph endpoint (or a proven contiguous multi-child "
                "prefix)"
            ),
            target_address=str(target),
            detail={"payload_preview": payload.text[:400]},
        )
    child = direct_paragraphs[0]
    parent_segments = _subsection_segments(target)
    child_target = LegalAddress(
        path=(*target.path, ("paragraph", child.label or ""))
    )
    parent_text = _running_subtree_text(
        before_section,
        target,
        before_text,
        node_overrides,
        op_id=operation.op_id,
        recoveries=recoveries,
        include_unlabeled_tail_descendants=True,
    )
    parent_own_text = _running_node_text(
        before_section,
        target,
        before_text,
        node_overrides,
        op_id=operation.op_id,
        recoveries=recoveries,
    )
    child_text = _running_subtree_text(
        before_section,
        child_target,
        before_text,
        node_overrides,
        op_id=operation.op_id,
        recoveries=recoveries,
        include_unlabeled_tail_descendants=True,
    )
    if parent_text is None or parent_own_text is None or child_text is None:
        return (
            "",
            US_DRY_RUN_RESIDUAL_SUBSECTION_NODE_NOT_LOCATED_RULE_ID,
            DISPOSITION_LAWVM_WRONG,
        )
    if before_text.count(parent_text) != 1 or parent_text.count(child_text) != 1:
        return (
            "",
            US_DRY_RUN_RESIDUAL_SUBSECTION_NODE_NOT_LOCATED_RULE_ID,
            DISPOSITION_LAWVM_WRONG,
        )
    child_start = parent_text.find(child_text)
    child_end = child_start + len(child_text)
    if child_start < 0 or (
        child_start > 0 and parent_text[:child_start].strip() != parent_own_text.strip()
    ):
        return USDryRunRefusal(
            op_id=operation.op_id,
            rule_id=US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID,
            message=(
                "typed structural-end endpoint is not the first direct child of "
                "the named subsection; refusing rather than deleting an unproved "
                "sibling"
            ),
            target_address=str(target),
            detail={"parent_preview": parent_text[:400], "child_preview": child_text[:400]},
        )

    new_parent_text = payload.text + parent_text[child_end:]
    parent_start = before_text.find(parent_text)
    parent_end = parent_start + len(parent_text)
    materialized = before_text[:parent_start] + new_parent_text + before_text[parent_end:]

    if node_overrides is not None:
        if multi_child_payload:
            # The payload and preserved tail can temporarily carry the same
            # paragraph label (PL 116-31: new (2) plus old (2), before the next
            # source-owned patch renumbers the old paragraph).  A path-keyed map
            # cannot represent both identities without overwriting one.  Keep the
            # complete parent span authoritative and defer descendants; the next
            # typed renumber operation re-indexes the now-unique live labels.
            parent_key = _node_override_key(node_overrides, parent_segments) or parent_segments
            for key in list(node_overrides):
                if key != parent_key and _subsection_segments_prefix(key, parent_segments):
                    del node_overrides[key]
            node_overrides[parent_key] = _normalize_text(new_parent_text)
            if full_subtree_overrides is not None:
                full_subtree_overrides.add(parent_segments)
            _refresh_ancestor_overrides(
                node_overrides,
                parent_key,
                old_text=parent_text,
                new_text=new_parent_text,
                running=materialized,
            )
            _refresh_sibling_overrides(node_overrides, parent_key, running=materialized)
            return (materialized, "", "")
        payload_overrides: NodeOverrides = {}
        indexed_root = _index_typed_payload_nodes(
            payload,
            parent_segments,
            payload_overrides,
        )
        if indexed_root is None:
            return USDryRunRefusal(
                op_id=operation.op_id,
                rule_id=US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID,
                message=(
                    "structural-end tail payload could not be indexed at its "
                    "typed subsection target"
                ),
                target_address=str(target),
                detail={"payload_preview": payload.text[:400]},
            )
        child_segments = parent_segments + (("paragraph", child.label or ""),)
        for key in list(node_overrides):
            if _subsection_segments_prefix(key, child_segments):
                del node_overrides[key]
        parent_key = _node_override_key(node_overrides, parent_segments) or parent_segments
        for key, value in payload_overrides.items():
            if _subsection_segments_equal(key, parent_segments):
                continue
            node_overrides[key] = value
        node_overrides[parent_key] = _normalize_text(new_parent_text)
        _refresh_ancestor_overrides(
            node_overrides,
            parent_key,
            old_text=parent_text,
            new_text=new_parent_text,
            running=materialized,
        )
        _refresh_sibling_overrides(node_overrides, parent_key, running=materialized)
    return (materialized, "", "")


def _resolved_equal_node_span_start(
    before_text: str,
    before_section: UscSection | None,
    address: LegalAddress,
    node_text: str,
) -> int | None:
    """Start of the resolved node's own text, counting equal strings in order.

    ``str.replace(..., 1)`` would retarget the first identical subsection.
    This walks the split nodes and returns the matching occurrence, or None
    when that span is not proved.
    """

    if before_section is None or not node_text:
        return None
    resolved = _locate_subsection_text_resolved(before_section, address)
    if resolved is None:
        return None
    target_segments = resolved.resolved_segments
    nodes, _findings = split_statutory_subsections(before_section)
    ordinal = 0
    matched = False
    for node in nodes:
        if node.text != node_text:
            continue
        if _subsection_segments(node.address) == target_segments:
            matched = True
            break
        ordinal += 1
    if not matched:
        return None
    start = -1
    cursor = 0
    for _index in range(ordinal + 1):
        start = before_text.find(node_text, cursor)
        if start < 0:
            return None
        cursor = start + len(node_text)
    return start


def _splice_resolved_subsection(
    before_text: str,
    before_section: UscSection | None,
    address: LegalAddress,
    node_text: str,
    new_node_text: str,
) -> str | None:
    """Splice ``node_text`` at its resolved span.

    A unique string may still use the single literal hit. A repeated string
    with no proved span is refused so a different identical subsection is
    not the target.
    """

    if not node_text:
        return None
    start = _resolved_equal_node_span_start(
        before_text, before_section, address, node_text
    )
    if start is None and before_text.count(node_text) == 1:
        start = before_text.find(node_text)
    if start is None or start < 0:
        return None
    end = start + len(node_text)
    if before_text[start:end] != node_text:
        return None
    return before_text[:start] + new_node_text + before_text[end:]


def _refuse_unproved_subsection_splice(operation: LegalOperation) -> USDryRunRefusal:
    return USDryRunRefusal(
        op_id=operation.op_id,
        rule_id=US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID,
        message=(
            "resolved subsection span is not proved in the running section "
            "text; refusing rather than splicing a different identical subsection"
        ),
        target_address=str(operation.target),
    )


def _materialize_one(
    operation: LegalOperation,
    before_text: str,
    *,
    before_section: UscSection | None = None,
    node_overrides: NodeOverrides | None = None,
    recoveries: list[USDryRunTargetRecovery] | None = None,
    text_anchor_recoveries: list[USDryRunTextAnchorRecovery] | None = None,
    idempotent_text_insertions: list[USDryRunIdempotentTextInsertObservation]
    | None = None,
    insert_after_tail_observations: list[USDryRunInsertAfterUnlabeledTailObservation]
    | None = None,
    structural_projections: list[USDryRunStructuralProjection] | None = None,
    section_catchline_projections: list[USDryRunSectionCatchlineProjection]
    | None = None,
    pending_rekeys: list[_PendingNodeRekey] | None = None,
    migration_observations: list[USDryRunMigrationObservation] | None = None,
    full_subtree_overrides: set[tuple[tuple[str, str], ...]] | None = None,
    rekey_destination: bool = True,
) -> tuple[str, str, str] | USDryRunRefusal:
    """Apply one op to a section's before-text -> (materialized, rule_id, disposition).

    Returns a typed refusal when the op cannot be faithfully represented at the
    section-text surface, or a residual row signal (via rule_id) when the
    match_text is not found. Never fuzzy-matches, never repairs to the oracle.

    ``before_section`` is the parsed before-edition :class:`UscSection`. When an op
    targets a sub-section node (paragraph/clause/...), it is used to materialize the
    op at SUB-SECTION granularity: the targeted node's text is located by the pinned
    USC address convention (:func:`split_statutory_subsections`) and the edit is
    confined to that node's span inside the running section text, then recomposed.
    This applies a sub-section payload to the right node instead of refusing it or
    string-replacing in the wrong place.

    ``node_overrides`` (mutated in place) carries the CURRENT text of each sub-section
    node a PRIOR op in this section's composition already rewrote, so several ops
    against the SAME node act on the running node text instead of re-locating the
    pristine (now-stale) before-edition node. Two SAME-anchor patches on one node
    each consume their OWN occurrence in source (left-to-right) order: patch 0 rewrites
    the leftmost match and records the result; patch 1 then operates on the post-patch
    node and rewrites the NEXT match. When the running node no longer carries the
    anchor (the prior identical patch already consumed the only/last occurrence, or a
    sibling op mutated it away), the op is REFUSED as an absent anchor — never composed
    as a wrong materialization, never collapsed into the prior patch's edit. See
    :func:`_running_node_text`.

    ``recoveries`` (mutated in place, optional) collects typed
    :class:`USDryRunTargetRecovery` observations when the suffix-match fallback in
    :func:`_locate_subsection_text` resolved a bare-leaf sub-section target to a
    unique source-tree node (AGENTS.md §0 typed emission, family
    ``target_resolution_recovery``). Non-blocking and non-authoritative — the
    dry-run surface stays ``effect_execution_authorization=False`` always. ``None`` skips
    observation tracking (used by direct unit tests).

    ``rekey_destination`` is supplied by the section composition loop after a
    bounded look-ahead over later operations. It keeps a live redesignation
    crosswalk only when a later operation explicitly names that destination;
    direct unit callers retain the eager behavior by default.

    ``pending_rekeys`` carries a same-wave source identity when a redesignation
    lands on an occupied destination. The composition loop supplies this typed
    carrier across operations; direct callers may omit it when no later operation
    needs the newly named node.

    ``structural_projections`` (mutated in place, optional) collects source-owned
    run-in ancestor-marker observations when a child REPLACE payload is projected
    onto a flattened annual-edition span.

    ``section_catchline_projections`` (mutated in place, optional) collects the
    source-owned body-surface projection used when a flat whole-section payload
    has no typed child carrier but its first body marker is proven by the
    structural splitter.

    ``idempotent_text_insertions`` (mutated in place, optional) collects typed
    no-op observations when a bounded insert-family operation's exact operand is
    already present at its unique target anchor.  This is evidence only; the dry-run
    remains non-authoritative.

    ``insert_after_tail_observations`` (mutated in place, optional) collects typed
    source-tree boundary observations when a lowered structural INSERT_NODE_AFTER
    is spliced before an unlabeled flush tail.  This is evidence only; the dry-run
    remains non-authoritative.
    """
    action = operation.action
    op_id = operation.op_id
    is_subsection = _is_subsection_target(operation.target)

    if action is StructuralAction.TEXT_PATCH:
        patch = operation.text_patch
        if patch is None:
            return USDryRunRefusal(
                op_id=op_id,
                rule_id=US_DRY_RUN_REFUSED_NO_TEXT_PATCH_RULE_ID,
                message="text op carries no text_patch; cannot materialize",
                target_address=str(operation.target),
            )
        if patch.kind is TextPatchKindEnum.APPEND:
            if (
                patch.selector.match_text != "TEXT_END"
                or patch.selector.occurrence != 0
                or patch.selector.occurrence_mode not in {"Auto", "First"}
                or not patch.replacement
            ):
                return USDryRunRefusal(
                    op_id=op_id,
                    rule_id=US_DRY_RUN_REFUSED_APPEND_SELECTOR_RULE_ID,
                    message=(
                        "US APPEND text patches require a non-empty replacement "
                        "and the explicit TEXT_END/occurrence=0 selector"
                    ),
                    target_address=str(operation.target),
                )
            append_text = patch.replacement
            if is_subsection:
                node_text = _running_node_text(
                    before_section,
                    operation.target,
                    before_text,
                    node_overrides,
                    op_id=op_id,
                    recoveries=recoveries,
                    include_descendants=True,
                )
                if node_text is None:
                    return _refuse_absent_text_target(
                        operation,
                        absent_kind="target node",
                        absent_text=str(operation.target),
                    )
                new_node_text = f"{node_text}{append_text}"
                materialized = _splice_resolved_subsection(
                    before_text,
                    before_section,
                    operation.target,
                    node_text,
                    new_node_text,
                )
                if materialized is None:
                    return _refuse_unproved_subsection_splice(operation)
                if node_overrides is not None:
                    _refresh_subsection_text_patch_index(
                        node_overrides,
                        _subsection_segments(operation.target),
                        old_text=node_text,
                        new_text=new_node_text,
                        running=materialized,
                    )
                return (materialized, "", "")
            materialized = f"{before_text}{append_text}"
            _refresh_structural_text_patch_index(
                operation,
                materialized,
                node_overrides,
                before_section=before_section,
            )
            return (materialized, "", "")
        match_text = patch.selector.match_text
        replacement = patch.replacement if patch.kind is TextPatchKindEnum.REPLACE else ""
        # Legacy: -1 replaces every hit and 0 replaces the first hit only.
        # An explicit selection uses that choice instead of the integer.
        if patch.selector.selection is None:
            count = -1 if patch.selector.occurrence == -1 else 1
            last_occurrence = patch.selector.occurrence_mode == "Last"
        else:
            count, last_occurrence, _nth_index = _us_dry_run_replace_count(patch.selector)

        if (
            UNDESIGNATED_PARAGRAPH_OCCURRENCE_PROVENANCE
            in operation.provenance_tags
        ):
            return _apply_text_patch_to_undesignated_paragraph(
                operation,
                before_text,
                before_section=before_section,
                node_overrides=node_overrides,
                match_text=match_text,
                replacement=replacement or "",
            )

        if is_subsection:
            # Sub-section-scoped text patch: confine the match/replace to the
            # targeted node's text. This prevents striking an occurrence of the
            # anchor in the WRONG sub-section (a whole-section string replace would
            # hit the first occurrence anywhere). The node text is taken from the
            # RUNNING composition (via node_overrides) so a later patch against the
            # SAME node acts on the text a prior patch produced, not the now-stale
            # pristine before-edition node.
            node_text = _running_node_text(
                before_section,
                operation.target,
                before_text,
                node_overrides,
                op_id=op_id,
                recoveries=recoveries,
                full_subtree_overrides=full_subtree_overrides,
            )
            if node_text is not None:
                idempotent_insert = _idempotent_text_insert_observation(
                    operation, node_text
                )
                if idempotent_insert is not None:
                    if idempotent_text_insertions is not None:
                        idempotent_text_insertions.append(idempotent_insert)
                    # The typed insert operand is already present in this exact
                    # source node.  Keep the running section unchanged; returning
                    # a normal materialization (rather than a refusal) preserves
                    # the op's accounting while the observation makes the no-op
                    # explicit and strict-auditable.
                    return (before_text, "", "")
                # ``each place`` scopes the complete named subsection subtree,
                # not only the parent's chapeau.  A flattened annual-edition
                # payload may expose the first occurrence on the subsection
                # carrier and later occurrences on paragraph descendants; if we
                # stop after the parent match, a source-owned conforming change
                # silently leaves those descendants stale.  Keep FIRST/LAST and
                # through-tail selectors node-local; widen only the explicit
                # each-place family to the already-indexed typed subtree.
                if (
                    count == -1
                    and not last_occurrence
                    and RULE_STRIKE_INSERT_THROUGH_TAIL
                    not in operation.provenance_tags
                ):
                    subtree_text = _running_subtree_text(
                        before_section,
                        operation.target,
                        before_text,
                        node_overrides,
                        op_id=op_id,
                        recoveries=recoveries,
                        include_unlabeled_tail_descendants=True,
                    )
                    if subtree_text is not None and subtree_text != node_text:
                        node_text = subtree_text
                effective_match_text = match_text
                if not _token_in_text(node_text, match_text):
                    recovered_match_text = _article_variant_match_anchor(
                        node_text=node_text,
                        match_text=match_text,
                        replacement=replacement or "",
                    )
                    recovery_rule_id = (
                        US_DRY_RUN_RECOVERED_TEXT_ANCHOR_ARTICLE_VARIANT_RULE_ID
                    )
                    recovery_reason_code = "article_variant_a_the_unique"
                    if recovered_match_text is None:
                        recovered_match_text = _apostrophe_variant_match_anchor(
                            node_text=node_text,
                            match_text=match_text,
                        )
                        recovery_rule_id = (
                            US_DRY_RUN_RECOVERED_TEXT_ANCHOR_APOSTROPHE_VARIANT_RULE_ID
                        )
                        recovery_reason_code = "apostrophe_variant_unique"
                    if recovered_match_text is not None:
                        effective_match_text = recovered_match_text
                        if text_anchor_recoveries is not None:
                            text_anchor_recoveries.append(
                                USDryRunTextAnchorRecovery(
                                    op_id=op_id,
                                    target_address=str(operation.target),
                                    original_match_text=match_text,
                                    recovered_match_text=recovered_match_text,
                                    reason_code=recovery_reason_code,
                                    rule_id=recovery_rule_id,
                                )
                            )
                    else:
                        # The immediate container may not contain the anchor while deeper
                        # descendants do (e.g. "in paragraph (4)" but ``120`` only appears
                        # in subparagraph (A)/(B) clauses).  Apply the patch inside the
                        # target subtree without widening beyond it.
                        if (
                            node_overrides is not None
                            and patch.selector.selection is not TextOccurrenceSelection.NTH
                        ):
                            subtree_materialized = _apply_text_patch_to_target_subtree(
                                before_text,
                                target_segments=_subsection_segments(operation.target),
                                match_text=match_text,
                                replacement=replacement or "",
                                count=count,
                                last_occurrence=last_occurrence,
                                node_overrides=node_overrides,
                            )
                            if subtree_materialized is not None:
                                return (subtree_materialized, "", "")
                        # The anchor is not in the running node or its descendants. Either a
                        # prior IDENTICAL patch on this node already consumed the only/last
                        # occurrence (the dual-identical-patch tail), or a sibling op
                        # rewrote the node away from this anchor. Striking an anchor the
                        # running node no longer carries is a NO-OP against the live text, not
                        # a wrong materialization: REFUSE it (mirroring the absent-anchor
                        # refusal) so the section's already-applied sibling patches keep
                        # their correct composition instead of being tanked into a section-
                        # wide residual. Refusing (not collapsing onto the prior edit) is
                        # what keeps two identical patches from colliding on one occurrence.
                        return _refuse_absent_text_target(
                            operation, absent_kind="match anchor", absent_text=match_text
                        )
                sentence_parent_occurrence, sentence_parent_ambiguous = (
                    _sentence_parent_original_occurrence(
                        operation,
                        before_section=before_section,
                        target_text=node_text,
                        match_text=effective_match_text,
                    )
                    if count == 1 and not last_occurrence
                    else (None, False)
                )
                if sentence_parent_ambiguous:
                    return USDryRunRefusal(
                        op_id=op_id,
                        rule_id=(
                            US_DRY_RUN_REFUSED_SENTENCE_PARENT_ANCHOR_AMBIGUOUS_RULE_ID
                        ),
                        message=(
                            "sentence-parent-scoped text patch has multiple live "
                            "anchor occurrences after a prior typed sibling edit, "
                            "but the unique before-edition occurrence could not "
                            "be mapped; refusing rather than striking an inserted "
                            "sibling by first-occurrence accident"
                        ),
                        target_address=str(operation.target),
                    )
                # First-occurrence (count==1) or each-place (count==-1) replace inside
                # the RUNNING node text. First-occurrence always takes the LEFTMOST
                # remaining match: for two SAME-anchor patches on one node, patch 0
                # rewrites the leftmost match here and records the result in
                # node_overrides; patch 1 then sees the post-patch node and rewrites
                # the NEXT match — each consumes its own occurrence in source order.
                if DEFINITION_BODY_ANCHOR_OCCURRENCE_PROVENANCE in operation.provenance_tags:
                    # A typed Definitions source witness selects the repeated
                    # phrase in the definition body rather than the same words
                    # in the defined-term label.  Replay consumes this selector
                    # carrier; it never re-scans amendment prose to infer the
                    # distinction.
                    new_node_text = _replace_nth_token_in_text(
                        node_text,
                        match_text=effective_match_text,
                        replacement=replacement or "",
                        occurrence=patch.selector.occurrence,
                    )
                    if new_node_text == node_text:
                        return _refuse_absent_text_target(
                            operation,
                            absent_kind="definition body anchor occurrence",
                            absent_text=match_text,
                        )
                elif (
                    HEADING_BODY_DUPLICATE_ANCHOR_OCCURRENCE_PROVENANCE
                    in operation.provenance_tags
                ):
                    new_node_text = _replace_nth_token_in_text(
                        node_text,
                        match_text=effective_match_text,
                        replacement=replacement or "",
                        occurrence=patch.selector.occurrence,
                    )
                    if new_node_text == node_text:
                        return _refuse_absent_text_target(
                            operation,
                            absent_kind="heading/body duplicate anchor occurrence",
                            absent_text=match_text,
                        )
                elif RULE_PARAGRAPH_BODY_ANCHOR_OCCURRENCE in operation.provenance_tags:
                    # An unqualified paragraph insertion is source-owned body
                    # text when the same anchor also occurs in the paragraph
                    # heading.  Prefer the second live occurrence; if the
                    # paragraph has no duplicate, the body is necessarily the
                    # sole occurrence and the typed selector remains faithful.
                    body_occurrence = (
                        patch.selector.occurrence
                        if patch.selector.occurrence >= 0
                        else 0
                    )
                    matches = _token_match_spans(node_text, effective_match_text)
                    if body_occurrence == 1 and len(matches) == 1:
                        body_occurrence = 0
                    new_node_text = _replace_nth_token_in_text(
                        node_text,
                        match_text=effective_match_text,
                        replacement=replacement or "",
                        occurrence=body_occurrence,
                    )
                    if new_node_text == node_text:
                        return _refuse_absent_text_target(
                            operation,
                            absent_kind="paragraph body anchor occurrence",
                            absent_text=match_text,
                        )
                elif sentence_parent_occurrence is not None:
                    new_node_text = _replace_nth_token_in_text(
                        node_text,
                        match_text=effective_match_text,
                        replacement=replacement or "",
                        occurrence=sentence_parent_occurrence,
                    )
                    if text_anchor_recoveries is not None:
                        text_anchor_recoveries.append(
                            USDryRunTextAnchorRecovery(
                                op_id=op_id,
                                target_address=str(operation.target),
                                original_match_text=effective_match_text,
                                recovered_match_text=effective_match_text,
                                reason_code="sentence_parent_original_occurrence",
                                rule_id=RULE_SENTENCE_PARENT_SCOPE,
                            )
                        )
                else:
                    new_node_text = _apply_text_patch_with_tail_dispatch(
                        operation,
                        node_text,
                        match_text=effective_match_text,
                        replacement=replacement or "",
                        count=count,
                    )
                # An open-ended ``all that follows`` strike owns the complete
                # typed target subtree, not merely the target node's chapeau.
                # Annual-edition source trees commonly expose paragraph children
                # as separate nodes (e.g. paragraph (2) followed by (A)/(B)/(C));
                # applying the tail to the parent alone would retain those
                # explicitly targeted descendants, while applying it to the whole
                # section would delete later siblings.  Use the typed subtree span
                # and keep the replacement bounded to that span.
                if (
                    (
                        RULE_STRIKE_INSERT_TAIL in operation.provenance_tags
                        or RULE_STRIKE_INSERT_TAIL_PUNCT_WORD
                        in operation.provenance_tags
                        or RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT
                        in operation.provenance_tags
                    )
                    and node_text is not None
                ):
                    subtree_text = _running_subtree_text(
                        before_section,
                        operation.target,
                        before_text,
                        node_overrides,
                        op_id=op_id,
                        recoveries=recoveries,
                        include_unlabeled_tail_descendants=True,
                    )
                    if (
                        subtree_text is not None
                        and subtree_text != node_text
                        and _token_in_text(subtree_text, effective_match_text)
                    ):
                        new_subtree_text = _apply_text_patch_with_tail_dispatch(
                            operation,
                            subtree_text,
                            match_text=effective_match_text,
                            replacement=replacement or "",
                            count=count,
                        )
                        if new_subtree_text is None:
                            return _refuse_absent_text_target(
                                operation,
                                absent_kind="match anchor in target subtree",
                                absent_text=effective_match_text,
                            )
                        materialized = before_text.replace(
                            subtree_text, new_subtree_text, 1
                        )
                        if node_overrides is not None:
                            target_segments = _subsection_segments(operation.target)
                            for key in list(node_overrides):
                                if _subsection_segments_prefix(key, target_segments):
                                    del node_overrides[key]
                            _index_node_text(
                                new_subtree_text,
                                target_segments,
                                node_overrides,
                                as_root=True,
                            )
                            _refresh_sibling_overrides(
                                node_overrides,
                                target_segments,
                                running=materialized,
                            )
                        return (materialized, "", "")
                if new_node_text is None:
                    # Bounded through-tail: refuse when either anchor is absent from
                    # the running node, or when out of order; never fall through to a
                    # corrupt cut. The end anchor (or left anchor as a fallback) is the
                    # self-evidencing witness. (TAIL/regular helpers never return None,
                    # so reaching this refuse means the THROUGH family failed to find
                    # its end anchor in the running node text.)
                    end_match = (
                        operation.text_patch.selector.end_match_text
                        if operation.text_patch is not None
                        else None
                    ) or match_text
                    if (
                        RULE_STRIKE_INSERT_THROUGH_TAIL
                        in operation.provenance_tags
                        or RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT
                        in operation.provenance_tags
                    ):
                        subtree_text = _running_subtree_text(
                            before_section,
                            operation.target,
                            before_text,
                            node_overrides,
                            op_id=op_id,
                            recoveries=recoveries,
                        )
                        if subtree_text is not None and _token_in_text(
                            subtree_text, match_text
                        ):
                            new_subtree_text = _apply_text_patch_with_tail_dispatch(
                                operation,
                                subtree_text,
                                match_text=match_text,
                                replacement=replacement or "",
                                count=count,
                            )
                            if new_subtree_text is not None:
                                materialized = before_text.replace(
                                    subtree_text, new_subtree_text, 1
                                )
                                if node_overrides is not None:
                                    target_segments = _subsection_segments(
                                        operation.target
                                    )
                                    for key in list(node_overrides):
                                        if _subsection_segments_prefix(
                                            key, target_segments
                                        ):
                                            del node_overrides[key]
                                    _index_node_text(
                                        new_subtree_text,
                                        target_segments,
                                        node_overrides,
                                        as_root=True,
                                    )
                                    _refresh_sibling_overrides(
                                        node_overrides,
                                        target_segments,
                                        running=materialized,
                                    )
                                return (materialized, "", "")
                    return _refuse_absent_text_target(
                        operation,
                        absent_kind="through end anchor",
                        absent_text=end_match,
                    )
                # Splice at the resolved node span. The first equal string is a
                # different subsection when the same text occurs twice.
                materialized = _splice_resolved_subsection(
                    before_text,
                    before_section,
                    operation.target,
                    node_text,
                    new_node_text,
                )
                if materialized is None:
                    return _refuse_unproved_subsection_splice(operation)
                if node_overrides is not None:
                    # The target and its descendants are already typed source
                    # nodes. A normal phrase patch must not re-scan the flattened
                    # result: prose cross-references such as ``(b)(2)`` would be
                    # mistaken for newly-created children. Structural payloads
                    # use the dedicated typed indexers at their own seams.
                    _refresh_subsection_text_patch_index(
                        node_overrides,
                        _subsection_segments(operation.target),
                        old_text=node_text,
                        new_text=new_node_text,
                        running=materialized,
                    )
                return (materialized, "", "")
            # Sub-section node not locatable (the split did not expose it cleanly).
            # Fall back to a section-level string replace only when the anchor is
            # target-independent: true each-place, or a single first-occurrence
            # anchor in the section. ``occurrence_mode="Last"`` is node-relative
            # terminal-punctuation semantics; if the named node is not locatable,
            # whole-section rightmost punctuation is target hijacking (F3 §3505).
            if (
                not last_occurrence
                and RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT
                not in operation.provenance_tags
                and _token_in_text(before_text, match_text)
                and (
                    count == -1 or _token_count_in_text(before_text, match_text) == 1
                )
            ):
                materialized = _apply_text_patch_with_tail_dispatch(
                    operation,
                    before_text,
                    match_text=match_text,
                    replacement=replacement or "",
                    count=count,
                )
                if materialized is None:
                    # The THROUGH family's end anchor was not locatable in the
                    # running section text (the section-level fallback reached the
                    # function but the end anchor is absent or out of order). Refuse
                    # rather than silently fall back to a single-occurrence replace.
                    end_match = (
                        operation.text_patch.selector.end_match_text
                        if operation.text_patch is not None
                        else None
                    ) or match_text
                    return _refuse_absent_text_target(
                        operation, absent_kind="through end anchor", absent_text=end_match
                    )
                return (materialized, "", "")
            if not _token_in_text(before_text, match_text):
                # The targeted sub-section node is not locatable AND its match anchor
                # is absent from the whole section: the target node is not present in
                # this window's before edition. Refuse (mirroring REPEAL) rather than
                # tank the section's sibling ops with a divergent residual.
                return _refuse_absent_text_target(
                    operation, absent_kind="match anchor", absent_text=match_text
                )
            rule_id = US_DRY_RUN_RESIDUAL_SUBSECTION_NODE_NOT_LOCATED_RULE_ID
            disposition = DISPOSITION_LAWVM_WRONG
            if before_section is not None:
                gap_rule = _source_tree_gap_rule_for_address(
                    before_section, operation.target
                )
                if gap_rule is not None:
                    rule_id = gap_rule
                    disposition = DISPOSITION_MISSING_SOURCE
            return (
                "",
                rule_id,
                disposition,
            )

        if not _token_in_text(before_text, match_text):
            # The strike anchor is not literally present in the (whole) section: the
            # target node this op edits is absent from this window's before edition.
            # Never fuzzy-match. Refuse (mirroring REPEAL) so a sibling op's correct
            # materialization of the same section is not corrupted into an empty,
            # section-tanking residual.
            return _refuse_absent_text_target(
                operation, absent_kind="match anchor", absent_text=match_text
            )
        idempotent_insert = _idempotent_text_insert_observation(
            operation, before_text
        )
        if idempotent_insert is not None:
            if idempotent_text_insertions is not None:
                idempotent_text_insertions.append(idempotent_insert)
            return (before_text, "", "")
        exception_entries = _each_place_exception_entries(operation)
        if exception_entries is not None and count == -1:
            # Container-scope each-place strike fanned onto this section (#220):
            # honor any sub-unit / first-instance exceptions span-precisely.
            section_label = _section_target_number(operation.target) or ""
            partial_entries = tuple(
                sorted(
                    e
                    for e in exception_entries
                    if _entry_partial_for_section(e, section_label)
                )
            )
            if partial_entries:
                materialized = _apply_each_place_patch_protected(
                    before_text,
                    before_section,
                    node_overrides,
                    operation,
                    match_text=match_text,
                    replacement=replacement or "",
                    partial_entries=partial_entries,
                    op_id=op_id,
                )
                if materialized is None:
                    return USDryRunRefusal(
                        op_id=op_id,
                        rule_id=US_DRY_RUN_REFUSED_EACH_PLACE_EXCEPTIONS_UNUSABLE_RULE_ID,
                        message=(
                            "each-place strike exception unit could not be located "
                            "in the running section text; refusing rather than "
                            "striking text the enacted exception protects"
                        ),
                        target_address=str(operation.target),
                    )
                _refresh_structural_text_patch_index(
                    operation,
                    materialized,
                    node_overrides,
                    before_section=before_section,
                )
                return (materialized, "", "")
        materialized = _apply_text_patch_with_tail_dispatch(
            operation,
            before_text,
            match_text=match_text,
            replacement=replacement or "",
            count=count,
        )
        if materialized is None:
            end_match = (
                operation.text_patch.selector.end_match_text
                if operation.text_patch is not None
                else None
            ) or match_text
            return _refuse_absent_text_target(
                operation, absent_kind="through end anchor", absent_text=end_match
            )
        _refresh_structural_text_patch_index(
            operation,
            materialized,
            node_overrides,
            before_section=before_section,
        )
        return (materialized, "", "")

    if (
        action is StructuralAction.INSERT
        and operation.anchor is not None
        and _is_subsection_target(operation.anchor)
    ):
        # "inserting [before|after] paragraph (N) the following: <block>" — splice
        # the payload as a NEW node relative to the anchor node's full span. The
        # anchor (not the target) names the node to position against. Gated on the
        # anchor being a SUB-SECTION node so an add-at-end op (anchored at the whole
        # section) still takes the append-at-section-end path below.
        payload = operation.payload
        payload_text = payload.text if payload is not None else ""
        if payload is None or not payload_text:
            return USDryRunRefusal(
                op_id=op_id,
                rule_id=US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID,
                message=f"insert-node-after op ({str(operation.anchor)}) has no payload",
                target_address=str(operation.anchor),
            )
        source_parent_projection = _project_source_parent_payload_marker(
            payload,
            payload_text,
            source_section=before_section,
            target_segments=_subsection_segments(operation.target),
        )
        if source_parent_projection is not None:
            payload_text = source_parent_projection.text
            if structural_projections is not None:
                structural_projections.append(
                    USDryRunStructuralProjection(
                        op_id=op_id,
                        target_address=str(operation.target),
                        preserved_prefix="",
                        payload_marker=source_parent_projection.payload_marker,
                        mode="source_parent_path_body_projection",
                        source_parent_path=source_parent_projection.source_parent_path,
                        rule_id=US_DRY_RUN_SOURCE_PARENT_PATH_BODY_PROJECTION_RULE_ID,
                    )
                )
        # Resolve against the RUNNING anchor subtree (via node_overrides) so an append
        # that follows an earlier text patch on the SAME node splices onto the text
        # that patch produced.  We use the full subtree (parent + descendants) because
        # a paragraph split into ``(10) ... but—`` plus ``(A)/(B)/(C)`` must receive
        # the insertion *after* subparagraph (C), not after the parent intro.
        anchor_text = _running_subtree_text(
            before_section,
            operation.anchor,
            before_text,
            node_overrides,
            op_id=op_id,
            recoveries=recoveries,
            include_unlabeled_tail_descendants=True,
        )
        if anchor_text is None:
            rule_id = US_DRY_RUN_RESIDUAL_SUBSECTION_NODE_NOT_LOCATED_RULE_ID
            disposition = DISPOSITION_LAWVM_WRONG
            if before_section is not None:
                gap_rule = _source_tree_gap_rule_for_address(
                    before_section, operation.anchor
                )
                if gap_rule is not None:
                    rule_id = gap_rule
                    disposition = DISPOSITION_MISSING_SOURCE
            return (
                "",
                rule_id,
                disposition,
            )
        is_before = operation.witness_rule_id in {
            RULE_INSERT_NODE_BEFORE,
            RULE_INSERT_NODE_BEFORE_PREFIX,
        }
        tail_boundary = None
        if not is_before:
            tail_boundary = _insert_after_unlabeled_tail_boundary(
                operation,
                anchor_text,
                before_text,
                before_section=before_section,
                node_overrides=node_overrides,
            )
        payload_sibling_overrides: NodeOverrides = {}
        payload_starts_structural = (
            payload_text.lstrip().lstrip('"“').lstrip().startswith("(")
        )
        if is_before and node_overrides is not None and payload_starts_structural:
            # A BEFORE insert creates siblings; it must never overwrite an occupied
            # label. Build the payload index in isolation, then compare its concrete
            # addresses with the running source-tree index before admitting it.
            _index_node_text(
                payload_text,
                _subsection_segments(operation.anchor)[:-1],
                payload_sibling_overrides,
                as_root=False,
            )
            occupied_keys = set(node_overrides)
            if before_section is not None:
                occupied_keys.update(
                    _subsection_segments(node.address)
                    for node in split_statutory_subsections(before_section)[0]
                )
            occupied_payload_keys = sorted(
                key
                for key in payload_sibling_overrides
                if any(_subsection_segments_equal(key, occupied) for occupied in occupied_keys)
            )
            if occupied_payload_keys:
                return USDryRunRefusal(
                    op_id=op_id,
                    rule_id=US_DRY_RUN_REFUSED_INSERT_DESTINATION_OCCUPIED_RULE_ID,
                    message=(
                        "insert-before payload would overwrite an occupied node "
                        f"({occupied_payload_keys[0]}); refusing rather than "
                        "silently replacing an existing sibling"
                    ),
                    target_address=str(operation.anchor),
                )
        if tail_boundary is None:
            new_anchor_text = (
                f"{payload_text} {anchor_text}"
                if is_before
                else f"{anchor_text} {payload_text}"
            ).strip()
            ancestor_new_text = new_anchor_text
            materialized = before_text.replace(anchor_text, new_anchor_text, 1)
        else:
            # The lowerer's paragraph-level witness names the structural anchor,
            # not the following unlabelled flush continuation.  Keep that tail in
            # place after the inserted node while retaining the anchor override as
            # the anchor-plus-payload span for later append-after composition.
            new_anchor_text = (
                f"{tail_boundary.structural_text} {payload_text}"
            ).strip()
            ancestor_new_text = (
                f"{new_anchor_text} {tail_boundary.preserved_tail.lstrip()}"
            ).strip()
            start = before_text.find(tail_boundary.full_text)
            if start < 0 or before_text.count(tail_boundary.full_text) != 1:
                # The helper already proved the running span; this guard keeps a
                # direct caller from turning a stale source span into a broad
                # replacement if the section changed between the two checks.
                return USDryRunRefusal(
                    op_id=op_id,
                    rule_id=US_DRY_RUN_RESIDUAL_SUBSECTION_NODE_NOT_LOCATED_RULE_ID,
                    message=(
                        "typed insert-after flush boundary became non-unique in the "
                        "running section; refusing rather than widening the splice"
                    ),
                    target_address=str(operation.anchor),
                )
            end = start + len(tail_boundary.full_text)
            materialized = (
                before_text[:start]
                + ancestor_new_text
                + before_text[end:]
            )
            if insert_after_tail_observations is not None:
                insert_after_tail_observations.append(
                    USDryRunInsertAfterUnlabeledTailObservation(
                        op_id=op_id,
                        target_address=str(operation.target),
                        anchor_address=str(operation.anchor),
                        inserted_text=payload_text,
                        preserved_tail=tail_boundary.preserved_tail.strip(),
                    )
                )
        if node_overrides is not None:
            anchor_segments = _subsection_segments(operation.anchor)
            anchor_index_segments = (
                _node_override_key(node_overrides, anchor_segments)
                or anchor_segments
            )
            # For BEFORE, retain the anchor's own span as its live node text: the
            # payload is a sibling before it, not part of the anchor. AFTER retains
            # the historical combined span so later append-after operations remain
            # after the payload already inserted.
            if not is_before:
                node_overrides[anchor_index_segments] = new_anchor_text
            # When the inserted payload opens with a structural marker it is a new
            # structural unit. If the source adds the payload AT THE END of the
            # anchor node itself (target == anchor), the payload's markers are
            # children of the anchor (e.g. clauses (i)-(iii) under subparagraph
            # (B)). Otherwise this is an insert-before/after-anchor sibling, and
            # the payload's top-level units are children of the anchor's parent.
            if payload_starts_structural:
                if is_before:
                    node_overrides.update(payload_sibling_overrides)
                elif str(operation.target) == str(operation.anchor):
                    # The anchor already owns a typed live subtree.  Re-indexing
                    # the entire post-patch parent from surface prose can change
                    # marker interpretation after an earlier sibling edit (for
                    # example, removing a paragraph's run-in opener makes its
                    # ``(A)/(B)`` children look like direct children of the
                    # subsection).  Preserve those existing paths and admit only
                    # the newly appended payload under the anchor's known level.
                    # This keeps later renumber/repeal targets bound to the source
                    # tree rather than to a lossy re-parse of the mutated text.
                    if source_parent_projection is not None:
                        projected_payload = _dc_replace(
                            payload,
                            text=payload_text,
                        )
                        _index_typed_payload_nodes(
                            projected_payload,
                            anchor_index_segments,
                            node_overrides,
                        )
                    else:
                        _index_node_text(
                            payload_text,
                            anchor_index_segments,
                            node_overrides,
                            as_root=False,
                        )
                else:
                    if source_parent_projection is not None:
                        projected_payload = _dc_replace(
                            payload,
                            text=payload_text,
                        )
                        _index_typed_payload_nodes(
                            projected_payload,
                            _subsection_segments(operation.target),
                            node_overrides,
                        )
                    else:
                        _index_node_text(
                            payload_text,
                            anchor_index_segments[:-1],
                            node_overrides,
                            as_root=False,
                        )
            _refresh_ancestor_overrides(
                node_overrides,
                anchor_index_segments,
                old_text=anchor_text,
                new_text=ancestor_new_text,
                running=materialized,
            )
            if is_before:
                _refresh_sibling_overrides(
                    node_overrides,
                    anchor_index_segments,
                    running=materialized,
                )
        return (materialized, "", "")

    if action is StructuralAction.REPEAL and not is_subsection:
        # A whole-section repeal is represented by an absent body on the
        # section-text surface.  Admit it only when the typed target is the
        # exact title/section node present in the before source tree; chapter,
        # title, and source-less direct calls remain typed refusals below.  The
        # exact source-node witness keeps this from widening a lower-granularity
        # repeal into a sibling/container deletion (AGENTS.md §1.0/§1.3).
        section_number = (
            _exact_title_section_target(operation.target, title=before_section.title)
            if before_section is not None
            else None
        )
        if (
            before_section is not None
            and not before_section.repealed
            and section_number == before_section.section
        ):
            if node_overrides is not None:
                node_overrides.clear()
            return ("", "", "")

    if action is StructuralAction.REPEAL and is_subsection:
        # "by striking subsection (X)" — remove the node's span from the section
        # text and recompose. Only at sub-section granularity; a whole-section repeal
        # (handled below) is not a text edit. The node may have been introduced by an
        # earlier op in this section's composition (e.g. an insert followed by a
        # conforming strike), so resolve against the running node state.
        node_text = _running_subtree_text(
            before_section,
            operation.target,
            before_text,
            node_overrides,
            op_id=op_id,
            recoveries=recoveries,
        )
        if node_text is None:
            # The struck node is not present — introduced by an un-lowered sibling/future
            # op or a conditional/sunset repeal of a not-yet-present node. Striking a
            # node that is not there is a NO-OP against the before text, not a wrong
            # materialization: refuse the op so the section's sibling ops keep their
            # correct composition.
            return USDryRunRefusal(
                op_id=op_id,
                rule_id=US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID,
                message=(
                    f"strike-subsection target {str(operation.target)} not present in "
                    "the before/running edition (introduced by an un-lowered sibling op or a "
                    "conditional/sunset strike); not composed"
                ),
                target_address=str(operation.target),
            )
        # Delete the resolved span. The first equal string is a different subsection.
        materialized = _splice_resolved_subsection(
            before_text,
            before_section,
            operation.target,
            node_text,
            "",
        )
        if materialized is None:
            return _refuse_unproved_subsection_splice(operation)
        # Collapse the double space the removed span may leave between neighbours.
        materialized = re.sub(r"\s{2,}", " ", materialized).strip()
        if node_overrides is not None:
            # Remove the repealed node and any indexed descendants from the live state.
            target_segments = _subsection_segments(operation.target)
            for key in list(node_overrides.keys()):
                if _subsection_segments_prefix(key, target_segments):
                    del node_overrides[key]
        return (materialized, "", "")

    if (
        action is StructuralAction.INSERT
        and operation.witness_rule_id == RULE_INSERT_AFTER_SECTION_HEADING
    ):
        # The section heading is outside ``statutory_text``.  A proven
        # ``after-the-heading`` insert therefore prefixes the typed subsection
        # payload to the existing section body.  This is a structural sibling
        # splice, not a raw-text fallback: the lowerer has already proved the
        # bare section target and the payload's leading subsection marker.
        payload_text = operation.payload.text if operation.payload is not None else ""
        if not payload_text:
            return USDryRunRefusal(
                op_id=op_id,
                rule_id=US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID,
                message=(
                    "section-heading insert carries no typed quotedContent payload; "
                    "refusing rather than inventing a subsection body"
                ),
                target_address=str(operation.target),
            )
        if payload_text[0] in {'"', "“"}:
            payload_text = payload_text[1:].lstrip()
        if payload_text and payload_text[-1] in {'"', '”'}:
            payload_text = payload_text[:-1].rstrip()
        if not payload_text.lstrip().startswith("("):
            return USDryRunRefusal(
                op_id=op_id,
                rule_id=US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID,
                message=(
                    "section-heading insert payload does not open with a structural "
                    "subsection marker; refusing rather than widening the target"
                ),
                target_address=str(operation.target),
            )

        # The new subsection is inserted at the first-child position.  A live
        # destination collision is a hard refusal (AGENTS.md §1.0/§1.4); use the
        # typed running index, not a second scan of the section prose, so prior
        # redesignations in the same amendment window remain authoritative.
        payload_overrides: NodeOverrides = {}
        _index_node_text(payload_text, (), payload_overrides, as_root=False)
        if node_overrides is not None:
            occupied_payload_keys = sorted(
                key
                for key in payload_overrides
                if any(_subsection_segments_equal(key, occupied) for occupied in node_overrides)
            )
            if occupied_payload_keys:
                return USDryRunRefusal(
                    op_id=op_id,
                    rule_id=US_DRY_RUN_REFUSED_INSERT_DESTINATION_OCCUPIED_RULE_ID,
                    message=(
                        "section-heading payload would overwrite an occupied live "
                        f"subsection ({occupied_payload_keys[0]}); refusing rather "
                        "than silently replacing existing text"
                    ),
                    target_address=str(operation.target),
                )

        materialized = f"{payload_text} {before_text}".strip()
        if node_overrides is not None:
            node_overrides.update(payload_overrides)
        return (materialized, "", "")

    if operation.witness_rule_id == RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END:
        return _materialize_structural_end_tail_replace(
            operation,
            before_text,
            before_section=before_section,
            node_overrides=node_overrides,
            recoveries=recoveries,
            full_subtree_overrides=full_subtree_overrides,
        )

    if action in (StructuralAction.REPLACE, StructuralAction.INSERT):
        # Whole-node replace / add-at-end carry a structured payload node. At the
        # section-text surface we can only faithfully represent these when the
        # payload is plain text appended/substituted; a structural redesign of the
        # section body is NOT section-text representable -> typed refusal.
        if is_subsection:
            payload = operation.payload
            if payload is None or not payload.text:
                return USDryRunRefusal(
                    op_id=op_id,
                    rule_id=US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID,
                    message=(
                        f"{action.value} op targets sub-section node "
                        f"({str(operation.target)}) with no plain-text payload"
                    ),
                    target_address=str(operation.target),
                )
            payload_text = payload.text
            source_parent_projection: _SourceParentPayloadProjection | None = None
            # Resolve against the RUNNING target. A structural REPLACE owns the
            # complete named unit, including its descendants: ``striking subsection
            # (b) and inserting the following`` replaces the old ``(b)`` subtree,
            # not merely the opening paragraph while leaving old ``(b)(1)``/
            # ``(b)(2)`` children behind. The source target is the authorization
            # boundary, and the subtree span is proven by the typed source-tree
            # split; no section-wide string fallback is permitted. INSERT remains
            # node-local (append after the target's full span), so it keeps the
            # existing anchor/subtree path below.
            if action is StructuralAction.REPLACE:
                node_text = _running_subtree_text(
                    before_section,
                    operation.target,
                    before_text,
                    node_overrides,
                    op_id=op_id,
                    recoveries=recoveries,
                    include_unlabeled_tail_descendants=True,
                )
            else:
                node_text = _running_node_text(
                    before_section,
                    operation.target,
                    before_text,
                    node_overrides,
                    op_id=op_id,
                    recoveries=recoveries,
                    include_descendants=(action is StructuralAction.INSERT),
                )
            if node_text is None:
                # We could not locate the targeted node in the running section (the
                # split did not expose it cleanly, or an earlier op moved it): a
                # sub-section payload cannot be applied blindly. Typed residual.
                rule_id = US_DRY_RUN_RESIDUAL_SUBSECTION_NODE_NOT_LOCATED_RULE_ID
                disposition = DISPOSITION_LAWVM_WRONG
                if before_section is not None:
                    gap_rule = _source_tree_gap_rule_for_address(
                        before_section, operation.target
                    )
                    if gap_rule is not None:
                        rule_id = gap_rule
                        disposition = DISPOSITION_MISSING_SOURCE
                return (
                    "",
                    rule_id,
                    disposition,
                )
            if action is StructuralAction.REPLACE:
                # Amend-to-read of the sub-section node: the payload IS the node's
                # new body. Substitute it for the located target subtree. Remove
                # stale descendant overrides before indexing the new payload so a
                # later sibling op cannot re-admit children from the before edition.
                new_node_text = payload_text
                source_parent_projection = _project_source_parent_payload_marker(
                    payload,
                    new_node_text,
                    source_section=before_section,
                    target_segments=_subsection_segments(operation.target),
                )
                if source_parent_projection is not None:
                    new_node_text = source_parent_projection.text
                    if structural_projections is not None:
                        structural_projections.append(
                            USDryRunStructuralProjection(
                                op_id=op_id,
                                target_address=str(operation.target),
                                preserved_prefix="",
                                payload_marker=source_parent_projection.payload_marker,
                                mode="source_parent_path_body_projection",
                                source_parent_path=(
                                    source_parent_projection.source_parent_path
                                ),
                                rule_id=(
                                    US_DRY_RUN_SOURCE_PARENT_PATH_BODY_PROJECTION_RULE_ID
                                ),
                            )
                        )
                preserved = _preserve_run_in_parent_marker(
                    node_text,
                    new_node_text,
                    operation.target,
                )
                if preserved is not None:
                    new_node_text, preserved_prefix, payload_marker = preserved
                    if structural_projections is not None:
                        structural_projections.append(
                            USDryRunStructuralProjection(
                                op_id=op_id,
                                target_address=str(operation.target),
                                preserved_prefix=preserved_prefix,
                                payload_marker=payload_marker,
                            )
                        )
            else:  # INSERT after a sub-section node -> append the payload to the node.
                new_node_text = f"{node_text} {payload_text}".strip()
            materialized = _splice_resolved_subsection(
                before_text,
                before_section,
                operation.target,
                node_text,
                new_node_text,
            )
            if materialized is None:
                return _refuse_unproved_subsection_splice(operation)
            if node_overrides is not None:
                # Index the substituted/appended node and any descendants it carries
                # (e.g. a replaced paragraph with subparagraphs) so follow-on ops
                # targeting children or later inserted siblings can locate them.
                target_segments = _subsection_segments(operation.target)
                target_index_segments = (
                    _node_override_key(node_overrides, target_segments)
                    or target_segments
                )
                if action is StructuralAction.REPLACE:
                    implicit_resolution = _source_parent_path_implicit_paragraph_resolution(
                        before_section,
                        target_segments,
                    )
                    if implicit_resolution is not None:
                        # The publisher split the recovered paragraph's body and
                        # its numbered children into sibling keys.  The typed
                        # recovered span owns those exact keys; retire only them
                        # before indexing the replacement, never adjacent nodes.
                        for covered_segments in implicit_resolution.covered_segments:
                            covered_key = _node_override_key(
                                node_overrides, covered_segments
                            )
                            if covered_key is not None:
                                del node_overrides[covered_key]
                    for key in list(node_overrides):
                        if _subsection_segments_prefix(key, target_index_segments):
                            del node_overrides[key]
                indexed_root = None
                if action is StructuralAction.REPLACE:
                    payload_for_index = payload
                    if source_parent_projection is not None:
                        payload_for_index = _dc_replace(
                            payload,
                            text=new_node_text,
                        )
                    indexed_root = _index_typed_payload_nodes(
                        payload_for_index,
                        target_index_segments,
                        node_overrides,
                    )
                if indexed_root is None:
                    indexed_root = _index_node_text(
                        new_node_text,
                        target_index_segments,
                        node_overrides,
                        as_root=True,
                    )
                elif indexed_root == target_index_segments:
                    # The typed payload carries the source-owned root text, but
                    # the running projection may have preserved a proven parent
                    # marker (or otherwise normalized the replacement boundary).
                    # Keep that root override aligned with the actual composed
                    # text while leaving typed descendant spans authoritative.
                    node_overrides[indexed_root] = _normalize_text(new_node_text)
                refreshed_key = indexed_root or target_index_segments
                _refresh_ancestor_overrides(
                    node_overrides,
                    refreshed_key,
                    old_text=node_text,
                    new_text=node_overrides[refreshed_key],
                    running=materialized,
                )
            return (materialized, "", "")
        if operation.payload is None or not operation.payload.text:
            return USDryRunRefusal(
                op_id=op_id,
                rule_id=US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID,
                message=(
                    f"{action.value} op has no plain-text payload representable at "
                    "section-text granularity"
                ),
                target_address=str(operation.target),
            )
        if action is StructuralAction.INSERT:
            payload_text = operation.payload.text
            section_number = _section_target_number(operation.target)
            payload_has_section_catchline = (
                _insert_payload_catchline_section_number(payload_text) is not None
            )
            # Guard (AGENTS.md §1.1: no silent target hijacking; §0: declared
            # mutation boundary). When the payload opens with a section-level
            # catchline (USLM ``§ <num>.`` OR Statutes-at-Large ``SEC. <num>.``)
            # for a section number DIFFERENT from the op's target, the amendatory
            # lowerer mis-routed the op — most often a Public Law section that
            # creates an entirely separate USC section was routed to an existing
            # target's address (e.g. PL 110-246 SEC. 416 creating USC 7:228d
            # alongside the existing 7:228d body). Appending the body to the
            # named target would silently materialize another section's text
            # under the wrong address. Refuse (never compose) so the section's
            # other ops keep composing on the unchanged before text (the safe
            # wrong: over-retention, never over-repeal). Source witness: the
            # payload's leading catchline number vs the target section number;
            # both travel on the typed refusal. Embeds the offending payload
            # preview (§1.10: a diagnostic about source text the pipeline could
            # not faithfully handle MUST embed the snippet).
            if section_number is not None:
                payload_catchline_num = _insert_payload_catchline_section_number(
                    payload_text
                )
                # The catchline-vs-target decision is a US section-label IDENTITY
                # (collision) question: does the payload's leading catchline name
                # the SAME section as the op's target, or a DIFFERENT one (a
                # mis-routed op that would materialize another section's text under
                # the wrong address)? Route that identity decision through the US
                # label algebra (#186) — the frontend datum that OWNS the US
                # section-label calculus — rather than a raw string ``!=``. The
                # algebra's ``collides`` is normalized-identity equality over the
                # shared kernel collision key (``normalized_label_key``): two labels
                # denote the same section iff their ``collision_key`` s are equal.
                # This is the honest US analogue of EE dispatching insert-ordering
                # through ``EE_LABEL_ALGEBRA`` and UK sibling ORDER through
                # ``UK_LABEL_ALGEBRA``; US never mints/positions labels (its inserted
                # sections carry explicit anchor labels), so its load-bearing wire is
                # label IDENTITY, not order/successor. Byte-preserving: the algebra
                # is BUILT from the same kernel ``normalized_label_key`` this guard
                # compared implicitly, and ``test_label_algebra_us.py`` pins that
                # equality (a catchline num and a target section number for the same
                # section are drawn from the same USC numbering, so their normalized
                # identity keys agree exactly when the raw labels do).
                catchline_mismatch = (
                    payload_catchline_num is not None
                    and not US_LABEL_ALGEBRA.collides(
                        US_LABEL_ALGEBRA.parse(payload_catchline_num),
                        (US_LABEL_ALGEBRA.parse(section_number),),
                    )
                )
                if catchline_mismatch:
                    return USDryRunRefusal(
                        op_id=op_id,
                        rule_id=US_DRY_RUN_REFUSED_INSERT_CATCHLINE_MISMATCH_RULE_ID,
                        message=(
                            f"INSERT op targets section {section_number!r} but "
                            f"payload opens with a section catchline for "
                            f"{payload_catchline_num!r}; appending this body "
                            f"would silently materialize a different section's "
                            f"text under the wrong address (AGENTS.md §1.1: no "
                            f"silent target hijacking)"
                        ),
                        target_address=str(operation.target),
                        detail={
                            "target_section": section_number,
                            "payload_catchline_section": payload_catchline_num,
                            "payload_preview": payload_text[:400],
                        },
                    )
            # A structured section payload carries a source-owned body child when
            # USLM flattened ``<num>`` and ``<content>`` without a nested quote
            # marker. Consume that typed carrier first; otherwise use the legacy
            # catchline/body-marker projection for flattened payloads that do carry
            # the marker.
            structured_body = _structured_section_payload_body(
                operation.payload, section_number or ""
            )
            if structured_body is not None:
                typed_projection = _typed_section_catchline_projection(
                    operation.payload,
                    section_number or "",
                    source_witness=(
                        operation.source.raw_text if operation.source is not None else ""
                    ),
                )
                if typed_projection is not None and section_catchline_projections is not None:
                    section_catchline_projections.append(
                        USDryRunSectionCatchlineProjection(
                            op_id=op_id,
                            target_address=str(operation.target),
                            section_number=section_number or "",
                            catchline_text=typed_projection.catchline_text,
                            body_marker=typed_projection.body_marker,
                            mode=typed_projection.mode,
                        )
                    )
                payload_text = structured_body
            elif section_number is not None:
                # A whole-new-section insert payload carries its own catchline.
                # Project it off the body-only oracle surface. First strip the
                # leading wrapper smart-quote (the USLM converter precedes
                # "§ <num>." with ""); then strip_replacement_section_catchline
                # returns the body text starting at the nested quote marker.
                candidate = payload_text
                if candidate and candidate[0] in "\"“":
                    after_quote = candidate[1:].lstrip()
                    if _payload_section_number(after_quote) == section_number:
                        candidate = after_quote
                stripped = strip_replacement_section_catchline(
                    candidate, section_number
                )
                if stripped is not None:
                    payload_text = stripped
                else:
                    flat_projection = _project_flattened_section_catchline(
                        candidate,
                        section_number,
                        source_witness=(
                            operation.source.raw_text if operation.source is not None else ""
                        ),
                    )
                    if flat_projection is not None:
                        payload_text = flat_projection.body_text
                        if section_catchline_projections is not None:
                            section_catchline_projections.append(
                                USDryRunSectionCatchlineProjection(
                                    op_id=op_id,
                                    target_address=str(operation.target),
                                    section_number=section_number,
                                    catchline_text=flat_projection.catchline_text,
                                    body_marker=flat_projection.body_marker,
                                    mode=flat_projection.mode,
                                )
                            )
            # After catchline strip (or for non-catchline inserts), strip the leading
            # wrapper/body-marker smart-quote (U+201C) the converter attaches to
            # quotedContent. The published USC never carries it; keeping it as
            # materialized text would mismatch the oracle without a substantive
            # statutory difference. The trailing U+201D is likewise stripped.
            if payload_text and payload_text[0] == "“":
                payload_text = payload_text[1:].lstrip()
            if payload_text and payload_text[-1] == "”":
                payload_text = payload_text[:-1].rstrip()
            materialized = f"{before_text} {payload_text}".strip()
            if node_overrides is not None and payload_text.lstrip().startswith("("):
                # Index the appended block's top-level units so later sub-section ops on
                # a freshly inserted section can locate them without treating the
                # entire flattened payload as the first subsection's live span.
                # The typed synthetic source split keeps sibling replacements
                # confined to their named node (AGENTS.md §1.0/§1.3).
                section_typed_indexed = _index_typed_section_payload_nodes(
                    operation.payload,
                    operation.target,
                    node_overrides,
                ) if operation.payload is not None else False
                if section_typed_indexed:
                    # The parsed section tree owns every descendant path. Do not
                    # re-scan the flattened body after this admission: prose
                    # references such as ``paragraph (1)`` are not new structural
                    # children (AGENTS.md §1.12).
                    return (materialized, "", "")
                title_labels = tuple(
                    label
                    for kind, label in operation.target.path
                    if kind == "title"
                )
                target_title = (
                    int(title_labels[0])
                    if len(title_labels) == 1 and title_labels[0].isdigit()
                    else None
                )
                if target_title is None or section_number is None:
                    _index_node_text(payload_text, (), node_overrides, as_root=False)
                elif payload_has_section_catchline:
                    _index_section_payload_nodes(
                        payload_text,
                        title=target_title,
                        section_number=section_number,
                        node_overrides=node_overrides,
                    )
                else:
                    # An existing-section subsection insert is already a typed
                    # body carrier. Use the marker-aware indexer so references
                    # such as ``subsection (b)`` inside a new ``(e)`` body stay
                    # prose and cannot clobber a live sibling override.
                    _index_node_text(payload_text, (), node_overrides, as_root=False)
        else:  # REPLACE whole node -> the payload IS the new section body.
            # An "amend ... to read as follows" payload opens with the section's
            # own ``§ <num>. <heading>`` catchline before the first quoted body
            # unit. The body-only oracle surface carries the catchline in the
            # heading, not the statutory text, so project it off the materialized
            # body to compare like-with-like (a surface projection, not a repair).
            payload_text = operation.payload.text
            section_number = _section_target_number(operation.target)
            structured_body = _structured_section_payload_body(
                operation.payload, section_number or ""
            )
            if structured_body is not None:
                payload_text = structured_body
            elif section_number is not None:
                stripped = strip_replacement_section_catchline(
                    payload_text, section_number
                )
                if stripped is not None:
                    payload_text = stripped
                else:
                    flat_projection = _project_flattened_section_catchline(
                        payload_text,
                        section_number,
                        source_witness=(
                            operation.source.raw_text if operation.source is not None else ""
                        ),
                    )
                    if flat_projection is not None:
                        payload_text = flat_projection.body_text
                        if section_catchline_projections is not None:
                            section_catchline_projections.append(
                                USDryRunSectionCatchlineProjection(
                                    op_id=op_id,
                                    target_address=str(operation.target),
                                    section_number=section_number,
                                    catchline_text=flat_projection.catchline_text,
                                    body_marker=flat_projection.body_marker,
                                    mode=flat_projection.mode,
                                )
                            )
            materialized = payload_text
        return (materialized, "", "")

    if action is StructuralAction.RENUMBER and is_subsection and operation.destination is not None:
        # "redesignating paragraph (N) as paragraph (M)" — relabel ONLY the node's
        # leading enumerator inside its located span. The from-label appears in the
        # node text as its leading "(N)"; we rewrite that single leading enumerator,
        # never a cross-reference elsewhere in the section. When the node is not
        # cleanly locatable, a typed residual (never an unscoped global relabel).
        # Resolve against the RUNNING composition, not only the pristine before
        # edition. A same-window chain may redesignate a node and then address
        # that newly named node again (for example 10 -> 11 followed by 11 -> 12).
        # Re-reading ``before_section`` would refuse the second op as absent and
        # silently leave the old label in the materialized text.
        from_label = operation.target.leaf_label()
        to_label = operation.destination.leaf_label()
        target_segments = _subsection_segments(operation.target)
        destination_segments = _subsection_segments(operation.destination)
        # A redesignation chain may contain an occupied destination.  In that
        # case the source addresses are a simultaneous mapping (for example
        # (4)->(5) followed by (5)->(6)); the existing paragraph (5), not the
        # paragraph just relabelled from (4), owns the second operation.  Prefer
        # the before-edition source node whenever it exists, while still using
        # the running index for a genuinely new address (the §482 (11)->(12)
        # witness, where (11) is introduced by an earlier operation in the
        # same window).
        resolved = _locate_subsection_text_resolved(before_section, operation.target)
        if resolved is not None:
            if resolved.recovery_rule_id and recoveries is not None:
                recoveries.append(
                    USDryRunTargetRecovery(
                        op_id=op_id,
                        target_address=str(operation.target),
                        target_segments=target_segments,
                        resolved_node_segments=resolved.resolved_segments,
                        rule_id=resolved.recovery_rule_id,
                    )
                )
            resolved_override_key = (
                _node_override_key(node_overrides, resolved.resolved_segments)
                if node_overrides is not None
                else None
            )
            node_text = (
                node_overrides[resolved_override_key]
                if node_overrides is not None and resolved_override_key is not None
                else None
            )
            if node_text is None:
                node_text = resolved.text
        else:
            node_text = _running_node_text(
                before_section,
                operation.target,
                before_text,
                node_overrides,
                op_id=op_id,
                recoveries=recoveries,
            )
        if node_text is None or node_text not in before_text:
            # The from-node being redesignated is not present in this window's before
            # edition (introduced by an un-lowered sibling op, or already moved by an
            # earlier op). Relabelling an absent node is a NO-OP against the before
            # text: refuse (mirroring REPEAL) rather than tank the section's sibling
            # ops with a divergent residual that would corrupt the composition.
            return _refuse_absent_text_target(
                operation, absent_kind="redesignate-from node", absent_text=f"({from_label})"
            )
        source_parent = _source_parent_path_resolution(
            before_section,
            target_segments,
        )
        if source_parent is not None and not source_parent.marker_visible:
            # The source heading path owns the node identity, but the annual
            # publisher omitted the parent's leading marker from the statutory
            # body.  There is no safe surface token to relabel: preserve the
            # source-faithful text and carry only the typed identity migration.
            materialized = before_text
            if node_overrides is None:
                if migration_observations is not None:
                    migration_observations.append(
                        USDryRunMigrationObservation(
                            op_id=op_id,
                            from_address=str(operation.target),
                            to_address=str(operation.destination),
                            state="materialized",
                            rule_id=(
                                US_DRY_RUN_RENUMBER_SOURCE_PARENT_PATH_IDENTITY_REKEY_RULE_ID
                            ),
                        )
                    )
                return (materialized, "", "")

            target_index_segments = (
                resolved.resolved_segments
                if resolved is not None
                else (_node_override_key(node_overrides, target_segments) or target_segments)
            )
            source_subtree_overrides = {
                key[len(target_index_segments) :]: value
                for key, value in node_overrides.items()
                if _subsection_segments_prefix(key, target_index_segments)
            }
            destination_occupied = any(
                _subsection_segments_prefix(key, destination_segments)
                and not _subsection_segments_prefix(key, target_index_segments)
                for key in node_overrides
            )
            if destination_occupied and pending_rekeys is not None:
                pending_rekeys.append(
                    _PendingNodeRekey(
                        op_id=op_id,
                        from_address=str(operation.target),
                        to_address=str(operation.destination),
                        destination_segments=destination_segments,
                        node_text=node_text,
                    )
                )
                if migration_observations is not None:
                    migration_observations.append(
                        USDryRunMigrationObservation(
                            op_id=op_id,
                            from_address=str(operation.target),
                            to_address=str(operation.destination),
                            state="pending",
                            rule_id=(
                                US_DRY_RUN_RENUMBER_SOURCE_PARENT_PATH_IDENTITY_REKEY_RULE_ID
                            ),
                        )
                    )
            for key in tuple(node_overrides):
                if _subsection_segments_prefix(key, target_index_segments):
                    del node_overrides[key]
            if rekey_destination and not destination_occupied:
                node_overrides[destination_segments] = _normalize_text(node_text)
                for relative, value in source_subtree_overrides.items():
                    if relative:
                        node_overrides[destination_segments + relative] = value
                _refresh_sibling_overrides(
                    node_overrides,
                    destination_segments,
                    running=materialized,
                )
            if (
                not destination_occupied
                and migration_observations is not None
            ):
                migration_observations.append(
                    USDryRunMigrationObservation(
                        op_id=op_id,
                        from_address=str(operation.target),
                        to_address=str(operation.destination),
                        state="materialized",
                        rule_id=(
                            US_DRY_RUN_RENUMBER_SOURCE_PARENT_PATH_IDENTITY_REKEY_RULE_ID
                        ),
                    )
                )
            if pending_rekeys is not None:
                _activate_pending_node_rekeys(
                    node_overrides,
                    pending_rekeys,
                    running=materialized,
                    observations=migration_observations,
                )
            return (materialized, "", "")
        source_label = _leading_structural_marker_label(node_text)
        projected = _project_renumbered_node_markers(
            node_text,
            target_segments,
            destination_segments,
            from_label,
            to_label,
        )
        if projected is None:
            if source_label is None or _normalized_label_key(source_label) != _normalized_label_key(
                from_label
            ):
                # The located node does not begin with the expected enumerator:
                # refuse to relabel rather than rewrite the wrong token.
                return (
                    "",
                    US_DRY_RUN_RESIDUAL_SUBSECTION_NODE_NOT_LOCATED_RULE_ID,
                    DISPOSITION_LAWVM_WRONG,
                )
            lead = f"({source_label})"
            destination_marker = _preserve_marker_label_case(source_label, to_label)
            new_node_text = node_text.replace(lead, f"({destination_marker})", 1)
            full_run_projection = False
        else:
            new_node_text, full_run_projection = projected
        materialized = _splice_resolved_subsection(
            before_text,
            before_section,
            operation.target,
            node_text,
            new_node_text,
        )
        if materialized is None:
            return _refuse_unproved_subsection_splice(operation)
        destination_occupied = False
        if node_overrides is not None:
            # Keep the live source-tree index in step with the relabelled text.
            # When a later operation names an absent destination, rekey the whole
            # subtree so it can address that destination (including descendants)
            # without reaching back to the pre-amendment representation. Ancestors
            # retain their physical span; refresh their text before removing the
            # old key, then index the new root under the destination address.
            target_index_segments = (
                resolved.resolved_segments
                if resolved is not None
                else (_node_override_key(node_overrides, target_segments) or target_segments)
            )
            source_subtree_overrides = {
                key[len(target_index_segments) :]: value
                for key, value in node_overrides.items()
                if _subsection_segments_prefix(key, target_index_segments)
            }
            _refresh_ancestor_overrides(
                node_overrides,
                target_index_segments,
                old_text=node_text,
                new_text=new_node_text,
                running=materialized,
            )
            destination_occupied = any(
                _subsection_segments_prefix(key, destination_segments)
                and not _subsection_segments_prefix(key, target_index_segments)
                for key in node_overrides
            )
            # A full run-in marker projection is a materialized migration only
            # when its destination is free. If the destination is occupied, the
            # source identity is still pending; emitting both states for the same
            # operation would falsely report a completed canonical rekey before
            # the incumbent moves.
            if (
                full_run_projection
                and not destination_occupied
                and migration_observations is not None
            ):
                migration_observations.append(
                    USDryRunMigrationObservation(
                        op_id=op_id,
                        from_address=str(operation.target),
                        to_address=str(operation.destination),
                        state="materialized",
                        rule_id=US_DRY_RUN_RENUMBER_RUN_IN_MARKER_PROJECTION_RULE_ID,
                    )
                )
            if destination_occupied and pending_rekeys is not None:
                # The relabelled source is physically present in ``materialized``
                # but cannot yet be indexed at its destination because the
                # incumbent destination still owns that address. Carry the
                # source identity explicitly until a later same-wave renumber
                # moves the incumbent; do not overwrite either node in the
                # address-keyed index.
                pending_rekeys.append(
                    _PendingNodeRekey(
                        op_id=op_id,
                        from_address=str(operation.target),
                        to_address=str(operation.destination),
                        destination_segments=destination_segments,
                        node_text=new_node_text,
                    )
                )
                if migration_observations is not None:
                    migration_observations.append(
                        USDryRunMigrationObservation(
                            op_id=op_id,
                            from_address=str(operation.target),
                            to_address=str(operation.destination),
                            state="pending",
                            rule_id=US_DRY_RUN_RENUMBER_PENDING_DESTINATION_RULE_ID,
                        )
                    )
            # An occupied destination remains indexed under its original source
            # address so a simultaneous mapping's next operation resolves that
            # source sibling rather than the node just relabelled into its slot.
            for key in tuple(node_overrides):
                if _subsection_segments_prefix(key, target_index_segments):
                    del node_overrides[key]
            if rekey_destination and not destination_occupied:
                # RENUMBER carries a typed source subtree.  Rekey its already
                # indexed descendants by relative path instead of reparsing the
                # rendered marker text (which would reinterpret ``(A)`` as a
                # paragraph when the moved subsection is now rooted at ``(a)``).
                # This is the representation-regression firewall: the source-tree
                # nodes own child identity; the section surface is only a witness.
                node_overrides[destination_segments] = _normalize_text(new_node_text)
                for relative, value in source_subtree_overrides.items():
                    if relative:
                        node_overrides[destination_segments + relative] = value
            if rekey_destination and not destination_occupied:
                _refresh_sibling_overrides(
                    node_overrides,
                    destination_segments,
                    running=materialized,
                )
            if pending_rekeys is not None:
                _activate_pending_node_rekeys(
                    node_overrides,
                    pending_rekeys,
                    running=materialized,
                    observations=migration_observations,
                )
        elif full_run_projection and migration_observations is not None:
            migration_observations.append(
                USDryRunMigrationObservation(
                    op_id=op_id,
                    from_address=str(operation.target),
                    to_address=str(operation.destination),
                    state="materialized",
                    rule_id=US_DRY_RUN_RENUMBER_RUN_IN_MARKER_PROJECTION_RULE_ID,
                )
            )
        return (materialized, "", "")

    # REPEAL / RENUMBER / HEADING_* are structural at the section level: a section
    # repeal becomes a repealed stub, a renumber moves a node. The section-text
    # surface cannot faithfully represent these as a text edit -> typed refusal.
    return USDryRunRefusal(
        op_id=op_id,
        rule_id=US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID,
        message=f"{action.value} op is structural and not representable at section-text granularity",
        target_address=str(operation.target),
    )


def _oracle_changed_section_keys(
    before: UscSourceDocument,
    after: UscSourceDocument,
) -> tuple[str, ...]:
    """The set of section keys whose normalized statutory text changed.

    A fact of the source editions: the witness denominator for the window.  The
    established section-text projection remains byte-stable for benchmark
    consumers; duplicate candidates are carried separately by the typed source
    witness and never treated as an implicit precedence rule.
    """
    before_map = _section_text_projection(before)
    after_map = _section_text_projection(after)
    changed: list[str] = []
    for section in set(before_map) | set(after_map):
        if _norm(before_map.get(section, "")) != _norm(after_map.get(section, "")):
            changed.append(f"{before.title}:{section}")
    return tuple(sorted(changed, key=_section_sort_key))


def _section_text_candidates(
    document: UscSourceDocument,
) -> dict[str, tuple[str, ...]]:
    """Group every source-tree statutory body by section label.

    This is deliberately a candidate carrier, not a resolver: duplicate labels
    remain ordered source candidates and no candidate is granted semantic
    precedence here.  Callers that need a single comparison projection must keep
    the duplicate witness alongside that projection.
    """
    grouped: dict[str, list[str]] = {}
    for section in document.sections:
        grouped.setdefault(section.section, []).append(section.statutory_text)
    return {label: tuple(texts) for label, texts in grouped.items()}


def _section_text_projection(document: UscSourceDocument) -> dict[str, str]:
    """Return the legacy comparison projection, with duplicate evidence separate.

    The final candidate preserves the historical report bytes for consumers that
    compare the annual-edition surface.  This is explicitly *not* a legal target
    resolver: callers must pair it with :func:`_duplicate_section_witnesses`, and
    claimed rows use the retained candidate set to classify a matching source
    materialization as an oracle-side ambiguity.
    """
    candidates = _section_text_candidates(document)
    return {label: texts[-1] for label, texts in candidates.items()}


def _duplicate_section_witnesses(
    document: UscSourceDocument,
) -> tuple[USDryRunDuplicateSectionWitness, ...]:
    """Return typed witnesses for every duplicate label in one USC edition."""
    candidates = _section_text_candidates(document)
    return tuple(
        USDryRunDuplicateSectionWitness(
            section_key=f"{document.title}:{section}",
            edition_year=document.year,
            candidate_text_lengths=tuple(len(text) for text in texts),
        )
        for section, texts in sorted(candidates.items())
        if len(texts) > 1
    )


def _matches_duplicate_oracle_candidate(
    materialized: str,
    candidates: Sequence[str],
) -> bool:
    """Whether a materialization matches one retained duplicate oracle body.

    Exact and already-owned editorial normalization are both comparison-only
    witnesses.  This helper never chooses a candidate or rewrites the
    materialization; the caller emits the duplicate-label residual when a match
    proves the disagreement is on the ambiguous oracle surface.
    """
    if not candidates or (not materialized and all(not text for text in candidates)):
        return False
    return any(
        _norm(materialized) == _norm(candidate)
        or _norm_editorial(materialized) == _norm_editorial(candidate)
        for candidate in candidates
    )


def _section_sort_key(section_key: str) -> tuple[int, str, str]:
    title, _, section = section_key.partition(":")
    digits = "".join(ch for ch in section if ch.isdigit())
    return (int(digits) if digits else 0, section, title)


def _admit_technical_amendment_overrides(
    flat_ops: Sequence[LegalOperation],
    overrides: Sequence[USAmendatoryTechnicalOverride],
) -> tuple[list[LegalOperation], tuple[USDryRunRefusal, ...]]:
    """Admit only source-proven technical replacement pairs.

    A technical Public Law amendment is an ``as-if-included`` correction to an
    earlier directory instruction, not an independent later strike/renumber
    wave.  The typed override carrier names the exact source-instruction prefix
    it may supersede and the codified target it proves.  This seam admits the
    replacement only when the lowered stream contains exactly two earlier
    operations under that prefix with the expected chained REPEAL/RENUMBER
    shape.  Any mismatch is conserved as a blocking refusal and leaves the
    earlier stream intact (the safe over-retention default).
    """

    admitted = list(flat_ops)
    refusals: list[USDryRunRefusal] = []
    for override in overrides:
        candidates = [
            (index, operation)
            for index, operation in enumerate(admitted)
            if override.superseded_instruction_prefix in operation.op_id
            and operation.source is not None
            and operation.source.statute_id != override.source_statute_id
        ]
        shape_ok = False
        if len(candidates) == 2:
            candidate_operations = tuple(operation for _, operation in candidates)
            replacement_repeals = tuple(
                operation
                for operation in override.replacement_operations
                if operation.action is StructuralAction.REPEAL
            )
            replacement_renumbers = tuple(
                operation
                for operation in override.replacement_operations
                if operation.action is StructuralAction.RENUMBER
            )
            candidate_repeals = tuple(
                operation
                for operation in candidate_operations
                if operation.action is StructuralAction.REPEAL
            )
            candidate_renumbers = tuple(
                operation
                for operation in candidate_operations
                if operation.action is StructuralAction.RENUMBER
            )
            override_target = override.target

            def is_direct_child(
                address: LegalAddress, *, target: LegalAddress = override_target
            ) -> bool:
                return (
                    address.root == target.root
                    and len(address.path) == len(target.path) + 1
                    and address.path[: len(target.path)] == target.path
                )

            if (
                len(replacement_repeals) == 1
                and len(replacement_renumbers) == 1
                and len(candidate_repeals) == 1
                and len(candidate_renumbers) == 1
            ):
                replacement_repeal = replacement_repeals[0]
                replacement_renumber = replacement_renumbers[0]
                candidate_repeal = candidate_repeals[0]
                candidate_renumber = candidate_renumbers[0]
                shape_ok = (
                    is_direct_child(replacement_repeal.target)
                    and is_direct_child(replacement_renumber.target)
                    and replacement_repeal.destination is None
                    and replacement_renumber.destination
                    == replacement_repeal.target
                    and is_direct_child(candidate_repeal.target)
                    and is_direct_child(candidate_renumber.target)
                    and candidate_repeal.destination is None
                    and candidate_renumber.destination == candidate_repeal.target
                    and candidate_renumber.target == replacement_repeal.target
                    and candidate_repeal.target != replacement_repeal.target
                    and replacement_renumber.target != replacement_repeal.target
                )
        if not shape_ok:
            refusals.append(
                USDryRunRefusal(
                    op_id=override.source_instruction_id,
                    rule_id=(
                        US_DRY_RUN_REFUSED_TECHNICAL_AMENDMENT_OVERRIDE_UNPROVEN_RULE_ID
                    ),
                    message=(
                        "typed technical amendment override could not prove the "
                        "unique earlier structural replacement operation pair "
                        "under its superseded source prefix; retained the earlier "
                        "candidate stream and withheld the replacement"
                    ),
                    target_address=str(override.target),
                    detail={
                        "superseded_instruction_prefix": (
                            override.superseded_instruction_prefix
                        ),
                        "candidate_op_ids": tuple(
                            operation.op_id for _, operation in candidates
                        ),
                        "replacement_op_ids": tuple(
                            operation.op_id
                            for operation in override.replacement_operations
                        ),
                        "source_text": override.source_text[:400],
                        "replay_authorized": False,
                    },
                )
            )
            continue

        candidate_indexes = {index for index, _ in candidates}
        insertion_index = min(candidate_indexes)
        replacement = list(override.replacement_operations)
        next_ops: list[LegalOperation] = []
        for index, operation in enumerate(admitted):
            if index == insertion_index:
                next_ops.extend(replacement)
            if index not in candidate_indexes:
                next_ops.append(operation)
        admitted = next_ops
    return admitted, tuple(refusals)


def build_us_dry_run(
    *,
    before_htm: bytes,
    after_htm: bytes,
    plaw_blobs: Mapping[str, bytes],
    title: int,
    before_year: str = "",
    after_year: str = "",
    enacted: str = "",
    prior_edition_htms: Mapping[str, bytes] | None = None,
    classification_index: Any = None,
    write_receipts_out: list[WriteReceipt] | None = None,
    after_laws_enacted_through: str = "",
    cross_act_effective_dates: Mapping[tuple[str, str], str] | None = None,
    codification_body_payloads: Mapping[str, USCodificationBodyPayload] | None = None,
) -> USDryRunReport:
    """Build the section-level dry-run report for one (before, after, PL) window.

    ``plaw_blobs`` maps a statute id (e.g. ``"PL 118-42"``) to its USLM XML bytes.
    Only ops whose resolved target is under ``title`` are materialized; off-title
    ops are typed-refused (never materialized into the wrong corpus).

    ``prior_edition_htms`` maps a year string to an EARLIER USC edition's title
    htm (years at or before ``before_year``). These editions corroborate which
    permanent text an after-edition matches. They do not prove a sunset. A
    changed section the amendment layer would call ``missing_source`` is
    reclassified ``sunset_reversion`` only when
    :func:`lawvm.us_federal.sunset.classify_sunset_reversion` reports an
    in-window source expiry with reversion language or a quoted prior text.
    Text equality alone leaves the section in ``missing_source``. A future
    expiry is not classified as a reversion. A classification that lacks a
    permanent or temporary version is reported and its overlay stays
    ``WITHHELD``; no content-bearing overlay is published for that gap.

    ``write_receipts_out`` (optional) collects one section-text-granularity
    :class:`WriteReceipt` per MATERIALIZED op (AGENTS.md §2.3 receipt contract;
    see :mod:`lawvm.us_federal.us_write_receipts` for the algorithmic-frontier
    granularity limitation US records). Additive evidence: passing the sink does
    NOT change the report (the §2.7 grounding-neutral invariant). ``None`` (the
    default) skips emission entirely.
    """
    after_cutoff: date | None = None
    if after_year.isdigit():
        after_cutoff = date(int(after_year), 12, 31)
    if after_laws_enacted_through:
        # The after edition self-declares which Public Laws it incorporates (the
        # ``SEARCHABLE-LAWS-ENACTED-THROUGH-DATE`` header marker, ``YYYYMMDD``).
        # That witnessed date IS the edition's temporal boundary; the December-31
        # fallback above is systematically ~2 weeks early (annual editions run to
        # the end of the congressional session in mid-January — e.g. the 2012
        # edition is enacted-through 2013-01-15 and INCLUDES PL 112-274, enacted
        # 2013-01-14), which wrongly deferred every op from a January-enacted
        # window law (#220).
        raw = after_laws_enacted_through.strip()
        parsed_cutoff: date | None = None
        if len(raw) == 8 and raw.isdigit():
            try:
                parsed_cutoff = date(int(raw[:4]), int(raw[4:6]), int(raw[6:8]))
            except ValueError:
                parsed_cutoff = None
        if parsed_cutoff is not None:
            after_cutoff = parsed_cutoff

    def _op_not_yet_in_force(op: LegalOperation) -> str | None:
        """Return a human reason if ``op`` should be skipped for temporal reasons."""
        if after_cutoff is None or op.source is None:
            return None
        if op.source.legal_status == PENDING_CONDITION_STATUS:
            return (
                "source effective date is conditional/pending and not demonstrably "
                f"in force as of after-edition cutoff {after_cutoff.isoformat()}"
            )
        effective = op.source.effective or ""
        if effective:
            try:
                op_effective = date.fromisoformat(effective)
            except ValueError:
                return None
            if op_effective > after_cutoff:
                return f"effective date {effective} is after after-edition cutoff {after_cutoff.isoformat()}"
        expires = op.source.expires or ""
        if expires:
            try:
                op_expires = date.fromisoformat(expires)
            except ValueError:
                return None
            # Source-side expiry is the *inclusive* last day in force. The dry-run
            # after-edition represents the end of the after-year, so if the provision
            # expired on or before that date it is no longer in force for the window.
            if op_expires <= after_cutoff:
                return f"expiry date {expires} is on or before after-edition cutoff {after_cutoff.isoformat()}"
        return None

    before_doc = parse_usc_title_document(before_htm, title=title, year=before_year)
    after_doc = parse_usc_title_document(after_htm, title=title, year=after_year)
    prior_docs: dict[str, UscSourceDocument] = {}
    for year, htm in (prior_edition_htms or {}).items():
        prior_docs[year] = parse_usc_title_document(htm, title=title, year=year)
    before_text_by_section = _section_text_projection(before_doc)
    original_before_text_by_section = dict(before_text_by_section)
    before_section_by_number = {s.section: s for s in before_doc.sections}
    after_section_by_number = {s.section: s for s in after_doc.sections}
    original_before_section_by_number = dict(before_section_by_number)
    after_text_by_section = _section_text_projection(after_doc)
    # Keep every duplicate oracle candidate for comparison classification.  The
    # legacy single-text map remains a projection for existing row payloads, but
    # it is never the sole evidence for a duplicate label.
    after_text_candidates_by_section = _section_text_candidates(after_doc)
    duplicate_section_witnesses = (
        *_duplicate_section_witnesses(before_doc),
        *_duplicate_section_witnesses(after_doc),
    )

    oracle_changed = _oracle_changed_section_keys(before_doc, after_doc)

    rows: list[USDryRunSectionRow] = []
    refusals: list[USDryRunRefusal] = []
    target_recoveries: list[USDryRunTargetRecovery] = []
    migration_observations: list[USDryRunMigrationObservation] = []
    text_anchor_recoveries: list[USDryRunTextAnchorRecovery] = []
    idempotent_text_insertions: list[USDryRunIdempotentTextInsertObservation] = []
    insert_after_tail_observations: list[
        USDryRunInsertAfterUnlabeledTailObservation
    ] = []
    structural_projections: list[USDryRunStructuralProjection] = []
    section_catchline_projections: list[USDryRunSectionCatchlineProjection] = []
    heading_projections: list[USDryRunHeadingProjection] = []
    oracle_editorial_findings: list[USDryRunOracleEditorialFinding] = []
    clause_ast_shadows: list[ClauseASTShadowResult] = []
    claimed_sections: set[str] = set()

    # Phase 1: lower each Public Law, then route every op to its section's
    # materializing queue in ENACTMENT ORDER — sorted by enacted date, tie-broken
    # by statute id (so laws sharing an enacted date have a stable, total order).
    # Off-title ops are refused here;
    # section-existence checks are deferred until after Phase 1a so that a new
    # section created by one window law (a section-level INSERT) can be amended by
    # a later window law in the same window.
    section_ops: dict[str, list[LegalOperation]] = {}
    # Sections (this title) with at least one op refused on TEMPORAL grounds
    # (not yet effective / pending condition at the after-edition cutoff). A
    # claimed section here whose composed text mismatches an oracle CHANGE is
    # typed ``deferred_op`` (F3, OLRC pre-incorporation), not ``lawvm_wrong``.
    deferred_refusal_sections: set[str] = set()
    # F3 lowering-time deferral channel (see below): bare section labels ("103")
    # whose future-effective amend-to-read rewrite was withheld at lowering time.
    # Kept separate from the op-refusal channel so the report can publish this set
    # (``lowering_deferred_sections``) and ``deferred_op_section_keys`` reconciles
    # the ROW typing with the north-star count from ONE source of truth.
    lowering_deferred_sections: set[str] = set()
    # Sections whose lowerer recognized ordinal-sentence surgery but withheld it as
    # not representable by the section-text op surface.
    lowering_sentence_strike_sections: set[str] = set()
    lowering_sentence_surgery_rule_by_section: dict[str, str] = {}
    lowered_reports: list[tuple[str, str, bytes, USAmendatoryReport]] = []
    act_section_reference_mappings: list[USActSectionReferenceMapping] = []
    lowering_findings: list[USAmendatoryFinding] = []
    technical_overrides: list[USAmendatoryTechnicalOverride] = []
    for statute_id, blob in plaw_blobs.items():
        if cross_act_effective_dates is None and codification_body_payloads is None:
            # Keep the minimal monkeypatch/test adapter contract used by older
            # callers: optional acquisition witnesses are only threaded when the
            # acquisition layer actually supplied them.
            report = lower_plaw_amendatory(
                blob,
                statute_id=statute_id,
                enacted=enacted,
                proof_title=str(title),
                classification_index=classification_index,
            )
        elif cross_act_effective_dates is not None and codification_body_payloads is None:
            report = lower_plaw_amendatory(
                blob,
                statute_id=statute_id,
                enacted=enacted,
                proof_title=str(title),
                classification_index=classification_index,
                cross_act_effective_dates=cross_act_effective_dates,
            )
        elif cross_act_effective_dates is None and codification_body_payloads is not None:
            report = lower_plaw_amendatory(
                blob,
                statute_id=statute_id,
                enacted=enacted,
                proof_title=str(title),
                classification_index=classification_index,
                codification_body_payloads=codification_body_payloads,
            )
        else:
            assert cross_act_effective_dates is not None
            assert codification_body_payloads is not None
            report = lower_plaw_amendatory(
                blob,
                statute_id=statute_id,
                enacted=enacted,
                proof_title=str(title),
                classification_index=classification_index,
                cross_act_effective_dates=cross_act_effective_dates,
                codification_body_payloads=codification_body_payloads,
            )
        report_enacted = report.enacted or statute_id
        lowered_reports.append((report_enacted, statute_id, blob, report))
        if isinstance(report, USAmendatoryReport):
            clause_ast_shadows.append(
                build_clause_ast_shadow_from_report(
                    report,
                    source_artifact_id=statute_id,
                    source_bytes=blob,
                )
            )
        # Minimal monkeypatched report doubles may omit this optional evidence
        # carrier; a real lowerer always publishes the typed tuple.
        act_section_reference_mappings.extend(
            getattr(report, "reference_mappings", ()) or ()
        )
        # Minimal test/adaptor reports may expose only ``operations()`` and
        # ``instructions``; a real USAmendatoryReport always owns this typed
        # tuple.  Preserve every ordinary finding at the dry-run waist rather
        # than retaining only the specialized families interpreted below.
        lowering_findings.extend(getattr(report, "findings", ()) or ())
        technical_overrides.extend(
            getattr(report, "technical_overrides", ()) or ()
        )
        # F3 (lowering-time deferral): a whole-section "amended to read as follows"
        # whose FUTURE-EFFECTIVE language is owned by the temporal layer is WITHHELD
        # at lowering time as a ``deferred_amend_to_read`` finding — it never becomes
        # an op the dry-run temporal guard can defer, so its section is absent from
        # the op-refusal ``deferred_refusal_sections`` collected below. But the OLRC
        # after-edition oracle routinely PRE-INCORPORATES that future-effective
        # rewrite (the AIA §3 first-inventor-to-file rewrites of §§102/103/135/291,
        # etc., appear in the 2012 edition though effective 2013-03-16). Absent this
        # seed, the title-wide conforming each-place strike then fans onto such a
        # section, materializes the OLD (pre-rewrite) body, and the composed-vs-
        # pre-incorporated-oracle mismatch is mis-typed ``lawvm_wrong``. Seeding the
        # deferred-finding target sections here types that mismatch ``deferred_op``
        # (F3, temporal_mismatch) — the honest disposition (the oracle editorially
        # pre-dated a future op we CORRECTLY did not apply), never a repair-to-oracle.
        # ``getattr`` guard: a few dry-run unit tests monkeypatch
        # ``lower_plaw_amendatory`` with a minimal report double exposing only
        # ``operations()`` + ``enacted`` — treat a report without ``instructions`` as
        # carrying no deferred findings (there is nothing to seed).
        for instruction in getattr(report, "instructions", ()) or ():
            f = instruction.finding
            if f is None:
                continue
            ta = instruction.target_address
            if ta is None:
                continue
            fkey = _section_key_from_address(ta)
            if f.rule_id in (
                HEADING_STRIKE_FINDING_RULE_ID,
                HEADING_REPLACE_FINDING_RULE_ID,
            ):
                operands = _heading_projection_operands(f.raw_text)
                if fkey is not None and operands is not None:
                    heading_projections.append(
                        USDryRunHeadingProjection(
                            section_key=f"{fkey[0]}:{fkey[1]}",
                            source_instruction_id=f.instruction_id,
                            source_rule_id=f.rule_id,
                            old_text=operands[0],
                            new_text=operands[1],
                            raw_text=f.raw_text,
                        )
                    )
                continue
            if f.rule_id in (
                SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID,
                SENTENCE_STRIKE_FINDING_RULE_ID,
            ):
                if (
                    fkey is not None
                    and fkey[0].isdigit()
                    and int(fkey[0]) == int(title)
                ):
                    lowering_sentence_strike_sections.add(fkey[1])
                    lowering_sentence_surgery_rule_by_section.setdefault(fkey[1], f.rule_id)
                continue
            if f.rule_id != DEFERRED_AMEND_TO_READ_FINDING_RULE_ID:
                continue
            if fkey is not None and fkey[0].isdigit() and int(fkey[0]) == int(title):
                deferred_refusal_sections.add(fkey[1])
                lowering_deferred_sections.add(fkey[1])
                continue
            # A WHOLE-CHAPTER future-effective rewrite ("Chapter N of title M ... is
            # amended to read as follows", e.g. AIA §6's Chapter 31 inter-partes-
            # review rewrite) is deferred with a CHAPTER target — no section segment.
            # The OLRC pre-incorporates the future chapter body into every member
            # section, so each member the conforming each-place strike then fans onto
            # is the SAME F3 pre-dating. Seed the chapter's before-edition member
            # sections. GUARD: only a genuine "chapter … to read as follows" BODY
            # rewrite qualifies — a "the item relating to section X in the table of
            # sections" conforming finding (also chapter-scoped, deferred) touches NO
            # section body, so it must NOT suppress a real section-body divergence.
            chapter = _deferred_whole_chapter_rewrite(ta, f.raw_text)
            if chapter is not None:
                for s in before_doc.sections:
                    if s.chapter == chapter and not s.repealed:
                        deferred_refusal_sections.add(s.section)
                        lowering_deferred_sections.add(s.section)
    lowered_reports.sort(key=lambda x: (x[0] or x[1], x[1]))

    # Unified ordering kernel . Build the flat lowered op stream in the
    # prior enactment-sorted report × ``operations()`` order, then route it through
    # the shared :func:`order_ops` (``us_ordering_profile``). The kernel's temporal
    # key — ``(enacted_or_statute_id, statute_id, sequence)`` — IS the old
    # ``lowered_reports.sort`` key followed by the within-report instruction
    # sequence, and the sort is STABLE, so ops sharing a sequence (an instruction's
    # primary op + its ``extra_operations``) keep their ``operations()`` input
    # order. The ordered op stream is therefore byte-identical to the old sorted
    # report × ``operations()`` iteration for non-colliding inputs. The kernel
    # emits a ``us``-prefixed same-moment cross-act finding (bucketed by
    # ``effective or enacted`` — US amendments apply at enactment) for a genuine
    # incompatible-payload collision. The explicit US admission seam below then
    # conserves every unresolved participant as a blocking refusal; no sequence
    # order is allowed to choose a winner.
    flat_ops: list[LegalOperation] = []
    for _enacted, _statute_id, _blob, report in lowered_reports:
        flat_ops.extend(report.operations())
    flat_ops, technical_override_refusals = _admit_technical_amendment_overrides(
        flat_ops,
        technical_overrides,
    )
    refusals.extend(technical_override_refusals)
    ordered_result = order_us_ops(flat_ops)
    # The shared ordering kernel is now the phase-local admission owner: its
    # ``OrderedOps.dispositions`` already withholds every unresolved participant
    # and carries one rejection receipt per op.  Keep only the group-level
    # cross-act row on the report's same-moment evidence plane; the per-op
    # findings remain conserved as the typed refusal receipts below.  Re-running
    # the legacy US admission helper here would see an already-withheld stream
    # and falsely report the participants as absent (representation regression).
    same_moment_findings = tuple(
        finding
        for finding in ordered_result.findings
        if finding.kind == US_SAME_MOMENT_CONFLICT_KIND and not finding.op_id
    )
    for rejected in ordered_result.dispositions.rejected_items:
        operation = rejected.item
        detail = {
            "blocking": rejected.blocking,
            "safe_default": "over_retain_until_precedence_claim_is_validated",
        }
        if rejected.reason_code == US_SAME_MOMENT_WITHHELD_RULE_ID:
            detail["conflict_kind"] = US_SAME_MOMENT_CONFLICT_KIND
        refusals.append(
            USDryRunRefusal(
                op_id=operation.op_id,
                rule_id=rejected.reason_code,
                message=rejected.reason,
                target_address=str(operation.target),
                detail={**detail, "replay_authorized": False},
            )
        )
    temporal_unique_ops: list[LegalOperation] = []
    temporal_duplicate_operation_ids: list[str] = []
    temporal_seen_ids: set[str] = set()
    for operation in flat_ops:
        if operation.op_id in temporal_seen_ids:
            if operation.op_id not in temporal_duplicate_operation_ids:
                temporal_duplicate_operation_ids.append(operation.op_id)
            continue
        temporal_seen_ids.add(operation.op_id)
        temporal_unique_ops.append(operation)
    temporal_as_of = (
        after_cutoff.isoformat()
        if after_cutoff is not None
        else (
            f"{after_year}-12-31"
            if re.fullmatch(r"[0-9]{4}", after_year)
            else "0001-01-01"
        )
    )
    temporal_account = build_us_temporal_account(
        temporal_unique_ops,
        temporal_as_of,
    )
    admitted_ops = ordered_result.ops

    # Same-target whole-section INSERTs are a distinct ambiguity from the
    # cross-act REPLACE/REPEAL detector above.  The source can contain two
    # section-creation candidates with one catchline (PL 117-263 §398 is the
    # real witness), but no precedence rule tells the section materializer to
    # choose either body.  Detect only candidates that are in force for this
    # window; a future-effective candidate must remain on the ordinary temporal
    # refusal lane and must not poison an otherwise active insert.
    active_ops = tuple(
        operation
        for operation in admitted_ops
        if _op_not_yet_in_force(operation) is None
    )
    section_rekey_plans = _section_renumber_reinsert_plans(
        active_ops,
        title=title,
        before_section_by_number=original_before_section_by_number,
    )
    section_rekey_by_op_id = {
        plan.operation.op_id: plan for plan in section_rekey_plans
    }
    # Project the explicit source-level migration into the section-text bases:
    # the old source label is vacated for the later INSERT, while its old body is
    # carried to the newly named destination.  Both changes are owned by the
    # typed plan and surfaced through ``migration_observations`` below.
    for plan in section_rekey_plans:
        before_text_by_section[plan.source_section] = ""
        before_section_by_number[plan.source_section] = synthetic_usc_section(
            title=title,
            section=plan.source_section,
            text="",
        )
        before_text_by_section[plan.destination_section] = plan.source_text
        before_section_by_number[plan.destination_section] = synthetic_usc_section(
            title=title,
            section=plan.destination_section,
            text=plan.source_text,
            heading=plan.source_heading,
        )
    # Source-owned conforming rekeys are comparison witnesses only.  Collect
    # active-window witnesses across titles: OLRC may project a codification
    # rekey declared in one title into a reference in the scored title.  Keep
    # the map limited to active operations so a future-effective mapping cannot
    # explain an earlier after-edition oracle.
    cross_reference_rekeys = _cross_reference_rekey_pairs(
        active_ops,
    )
    usc_reference_rekeys = _usc_reference_rekey_pairs(active_ops)
    conflicting_insert_groups = _conflicting_whole_section_insert_groups(
        active_ops, title=title
    )
    conflicting_insert_by_op_id = {
        operation.op_id: group
        for group in conflicting_insert_groups.values()
        for operation in group
    }

    container_fanout_ops: list[LegalOperation] = []
    container_fanout_witnesses: dict[str, _ContainerScopeFanout] = {}
    container_fanout_matched_op_ids: set[str] = set()
    for operation in admitted_ops:
        # Temporal guard: skip instructions that are not yet in force, or that
        # have already expired, relative to the after-edition snapshot. Both
        # source-side effective and expiry dates travel in OperationSource so the
        # dry-run window can refuse future/conditional provisions without silently
        # corrupting the comparison.
        temporal_reason = _op_not_yet_in_force(operation)
        if temporal_reason is not None:
            refusals.append(
                USDryRunRefusal(
                    op_id=operation.op_id,
                    rule_id=US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID,
                    message=f"{temporal_reason}; not applied in this dry-run window",
                    target_address=str(operation.target),
                    detail={
                        "effective": operation.source.effective if operation.source else "",
                        "expires": operation.source.expires if operation.source else "",
                        "after_cutoff": after_cutoff.isoformat() if after_cutoff else "",
                        "statute_id": operation.source.statute_id if operation.source else "",
                    },
                )
            )
            deferred_key = _section_key_from_address(operation.target)
            if (
                deferred_key is not None
                and deferred_key[0].isdigit()
                and int(deferred_key[0]) == int(title)
            ):
                deferred_refusal_sections.add(deferred_key[1])
            continue

        conflict_group = conflicting_insert_by_op_id.get(operation.op_id)
        if conflict_group is not None:
            candidate = _whole_section_insert_target_key(operation, title=title)
            section = candidate.section if candidate is not None else ""
            conflict_ids = tuple(op.op_id for op in conflict_group)
            payload_witnesses = tuple(
                {
                    "op_id": op.op_id,
                    "statute_id": op.source.statute_id if op.source else "",
                    "payload_preview": (
                        op.payload.text[:400] if op.payload is not None else ""
                    ),
                }
                for op in conflict_group
            )
            refusals.append(
                USDryRunRefusal(
                    op_id=operation.op_id,
                    rule_id=US_DRY_RUN_REFUSED_CONFLICTING_WHOLE_SECTION_INSERTS_RULE_ID,
                    message=(
                        f"whole-section INSERT candidates for section {section!r} "
                        "carry incompatible payloads; no source precedence rule "
                        "proves a winner, so this candidate is refused rather than "
                        "concatenated or selected by sequence order"
                    ),
                    target_address=str(operation.target),
                    detail={
                        "section": section,
                        "conflicting_op_ids": conflict_ids,
                        "payload_witnesses": payload_witnesses,
                        "resolution": "same_target_payload_precedence_unproven",
                    },
                )
            )
            continue

        key = _section_key_from_address(operation.target)
        if key is None or int(key[0]) != int(title):
            # Container-scope each-place text patch (whole title / whole chapter,
            # e.g. AIA §20(j)'s "Title 35 ... is amended by striking 'of this
            # title' each place that term appears", #220): fan the ONE enacted op
            # out to every before-edition section in the container that carries
            # the anchor, honoring the typed WHOLE-SECTION exceptions here (the
            # sub-unit / first-instance exceptions ride on each fanned op and are
            # honored span-precisely by the materializer).
            fanout = (
                _container_scope_fanout(operation, title=title, before_doc=before_doc)
                if key is None
                else None
            )
            if fanout is not None:
                if fanout.poisoned:
                    refusals.append(
                        USDryRunRefusal(
                            op_id=operation.op_id,
                            rule_id=US_DRY_RUN_REFUSED_EACH_PLACE_EXCEPTIONS_UNUSABLE_RULE_ID,
                            message=(
                                "container-scope each-place strike carries an "
                                "unparsed exception list; refusing rather than "
                                "striking text the enacted exceptions may protect"
                            ),
                            target_address=str(operation.target),
                        )
                    )
                    continue
                container_fanout_ops.append(operation)
                container_fanout_witnesses[operation.op_id] = fanout
                for fan_section in fanout.sections:
                    container_fanout_matched_op_ids.add(operation.op_id)
                    fanned = _dc_replace(
                        operation,
                        op_id=f"{operation.op_id}@s{fan_section}",
                        target=LegalAddress(
                            path=(
                                ("title", str(title)),
                                ("section", fan_section),
                            )
                        ),
                    )
                    section_ops.setdefault(fan_section, []).append(fanned)
                continue
            refusals.append(
                USDryRunRefusal(
                    op_id=operation.op_id,
                    rule_id=US_DRY_RUN_REFUSED_TARGET_NOT_TITLE_RULE_ID,
                    message=(
                        f"op target {str(operation.target)!r} does not resolve under "
                        f"title {title}; out of proof scope"
                    ),
                    target_address=str(operation.target),
                )
            )
            continue
        _op_title, section = key
        section_ops.setdefault(section, []).append(operation)

    # Phase 1a: Seed synthetic before-sections for sections created by window-level
    # INSERT ops. A new section has no before-edition paragraph structure, so later
    # sub-section ops (e.g. amend-to-read of paragraph (1)) cannot locate nodes.
    # We parse the initial INSERT payload into a best-effort UscSection so
    # subsequent ops can compose sub-section edits on the newly created section.
    created_section_sequence: dict[str, int] = {}
    created_section_typed_payload: dict[str, IRNode] = {}
    for operations in section_ops.values():
        for op in operations:
            if op.action is not StructuralAction.INSERT:
                continue
            if op.payload is None or not op.payload.text:
                continue
            section_number = _payload_section_number(op.payload.text)
            if section_number is None:
                section_number = _typed_payload_section_number(op.payload)
            if section_number is None:
                continue
            if section_number in before_section_by_number:
                continue
            payload_text = op.payload.text
            # Apply the same source-owned body projection the materializer uses so
            # the synthetic section's text matches the running text after the
            # insert. Fall back to the legacy catchline/quote projection when the
            # payload has no typed structured child.
            structured_body = _structured_section_payload_body(
                op.payload, section_number
            )
            if structured_body is not None:
                prior_typed_sequence = created_section_sequence.get(section_number)
                if (
                    prior_typed_sequence is None
                    or op.sequence < prior_typed_sequence
                ):
                    created_section_typed_payload[section_number] = op.payload
                candidate = structured_body
            else:
                candidate = payload_text
                if candidate and candidate[0] in "\"“":
                    after_quote = candidate[1:].lstrip()
                    if _payload_section_number(after_quote) == section_number:
                        candidate = after_quote
                stripped = strip_replacement_section_catchline(candidate, section_number)
                if stripped is not None:
                    candidate = stripped
                else:
                    flat_projection = _project_flattened_section_catchline(
                        candidate,
                        section_number,
                        source_witness=(
                            op.source.raw_text if op.source is not None else ""
                        ),
                    )
                    if flat_projection is not None:
                        candidate = flat_projection.body_text
            # Drop the leading nested-quote marker so structural markers like ``(1)``
            # are recognized by paragraph splitting (the quote is not whitespace and
            # would otherwise hide the first ``(token)`` boundary).
            if candidate and candidate[0] in "\"“":
                candidate = candidate[1:].lstrip()
            before_section_by_number[section_number] = synthetic_usc_section(
                title=title,
                section=section_number,
                text=candidate,
            )
            # Ensure the before-text map also has an entry (empty: the materializer
            # will fill it from the insert).
            if section_number not in before_text_by_section:
                before_text_by_section[section_number] = ""
            prior = created_section_sequence.get(section_number)
            if prior is None or op.sequence < prior:
                created_section_sequence[section_number] = op.sequence

    # Phase 1a.1: A container-scope each-place patch that appears AFTER a same-window
    # section INSERT also reaches the newly created section. The before-edition
    # fan-out above cannot see those sections by construction; this second pass is
    # sequence-gated and anchor-gated so it cannot widen an earlier title-scope op or
    # a section whose inserted text does not carry the enacted match.
    for operation in container_fanout_ops:
        path = operation.target.path
        if len(path) != 1:
            # Synthetic inserted sections do not carry chapter metadata, so only
            # bare-title each-place ops can be soundly extended in this pass.
            continue
        entries = _each_place_exception_entries(operation) or frozenset()
        whole_section_exempt = {
            parts[1]
            for entry in entries
            if (parts := entry.split(":")) and len(parts) == 2 and parts[0] == "s"
        }
        patch = operation.text_patch
        if patch is None:
            continue
        match_text = patch.selector.match_text
        for section, insert_sequence in created_section_sequence.items():
            if operation.sequence <= insert_sequence:
                continue
            if section in whole_section_exempt:
                continue
            source_section = before_section_by_number.get(section)
            if source_section is None:
                continue
            if not _token_in_text(source_section.statutory_text, match_text):
                continue
            container_fanout_matched_op_ids.add(operation.op_id)
            fanned = _dc_replace(
                operation,
                op_id=f"{operation.op_id}@s{section}",
                target=LegalAddress(
                    path=(
                        ("title", str(title)),
                        ("section", section),
                    )
                ),
            )
            section_ops.setdefault(section, []).append(fanned)

    # An owned container fan-out may have no before-edition match because its
    # anchor appears only in a later same-window INSERT (handled above) or
    # nowhere in the window.  After the inserted-section pass has had its chance,
    # retain the latter as a typed refusal instead of silently dropping it.
    for operation in container_fanout_ops:
        if operation.op_id in container_fanout_matched_op_ids:
            continue
        fanout = container_fanout_witnesses[operation.op_id]
        patch = operation.text_patch
        match_text = patch.selector.match_text if patch is not None else ""
        refusals.append(
            USDryRunRefusal(
                op_id=operation.op_id,
                rule_id=US_DRY_RUN_REFUSED_EACH_PLACE_NO_APPLICABLE_SECTION_RULE_ID,
                message=(
                    "container-scope each-place strike has no applicable "
                    "before-edition or same-window inserted section carrying its "
                    "quoted anchor; refusing rather than dropping the operation"
                ),
                target_address=str(operation.target),
                detail={
                    "match_text": match_text,
                    "considered_sections": list(fanout.considered_sections),
                    "exempted_sections": list(fanout.exempted_sections),
                    "resolution": "no_applicable_container_section",
                },
            )
        )

    # Phase 1a.2: a same-wave INSERT→RENUMBER pair can now be recognized because
    # Phase 1a has seeded the synthetic source section from the typed INSERT. The
    # source label exists only in that synthetic map; remove its queue from
    # ordinary composition so the structural RENUMBER cannot be refused after
    # the INSERT has already landed at the temporary label. The typed plan
    # publishes the destination row below and keeps both source operations in the
    # evidence ledger.
    section_created_rekey_plans = _section_renumber_created_plans(
        active_ops,
        title=title,
        before_section_by_number=before_section_by_number,
        original_before_section_by_number=original_before_section_by_number,
    )
    for plan in section_created_rekey_plans:
        section_ops.pop(plan.source_section, None)

    # Phase 1b: Refuse ops on sections still absent from the before edition and not
    # created by a window-level INSERT.
    for section, operations in list(section_ops.items()):
        if section in before_section_by_number:
            continue
        for operation in operations:
            refusals.append(
                USDryRunRefusal(
                    op_id=operation.op_id,
                    rule_id=US_DRY_RUN_REFUSED_SECTION_NOT_IN_BEFORE_RULE_ID,
                    message=(
                        f"target section {section!r} is not present in the before "
                        f"edition (title {title}, year {before_year}) and no INSERT "
                        f"in this window creates it"
                    ),
                    target_address=str(operation.target),
                    detail={"section": section},
                )
            )
        del section_ops[section]

    # Phase 2: compose each section's ops onto its before-text in source order, then
    # compare the composed result against the oracle once.
    for section, operations in section_ops.items():
        section_key = f"{title}:{section}"
        before_text = before_text_by_section.get(section, "")
        before_section = before_section_by_number.get(section)
        oracle_text = after_text_by_section.get(section, "")
        oracle_changed_here = _norm(before_text) != _norm(oracle_text)
        oracle_editorial_finding = _probable_intent_oracle_finding(
            section_key=section_key,
            after_section=after_section_by_number.get(section),
            operations=operations,
        )

        running = before_text
        op_ids: list[str] = []
        actions: list[str] = []
        match_texts: list[str] = []
        replacements: list[str] = []
        composed_refused = False
        # Set when the shared mid-chain resolver skipped an unresolvable compound-chain
        # op (empty node-not-located signal) and continued composing the rest. The
        # surviving composition is real; if it does not fully agree, the section is a
        # partial-composition CAPABILITY GAP (missing_source), never a lawvm_wrong empty.
        partial_composition_gap = False
        # The FIRST skipped signal's (rule_id, disposition). When NO op ever landed
        # (every op was skipped — a single unresolvable op, not a compound chain), the
        # section never composed anything: we preserve the original per-op signal
        # semantics EXACTLY (empty materialization + the specific source-footing rule id)
        # rather than the generic mid-chain gap rule, so a single-op source-tree-footing
        # gap (e.g. target-ancestor-absent) keeps its precise diagnosis byte-identically.
        first_skipped_signal: tuple[str, str] | None = None
        # A whole-section REPEAL for this section that our section-text surface cannot
        # represent (it deletes the section; there is no in-text edit for that). When
        # the oracle ALSO emptied the section, the repeal EXPLAINS the oracle change —
        # any residual left by an incidental conforming each-place strike on the (now
        # vestigial) before-body is NOT a wrong materialization.
        refused_structural_repeal = False
        # A refused text target whose exact source anchor is absent from the initial
        # before edition is a source-footing witness.  Keep it separate from
        # ``partial_composition_gap``: a refusal does not return the empty
        # node-not-located signal, so a later landed sibling can otherwise make the
        # final mismatch look like a plain replay bug.  We only set this for anchors
        # absent from the *initial* before text; an anchor consumed by an earlier
        # sibling remains a replay/order residual.
        refused_text_target = False
        # Tracks the CURRENT text of each sub-section node a prior op in this
        # section's composition rewrote, so several ops against the SAME node (a
        # multi-patch instruction, or two SAME-anchor patches on different
        # occurrences) act on the running node text, each consuming its own
        # occurrence in source order. See _running_node_text / _materialize_one.
        node_overrides: NodeOverrides = {}
        pending_rekeys: list[_PendingNodeRekey] = []
        full_subtree_overrides: set[tuple[tuple[str, str], ...]] = set()
        # Seed from the before-edition split for accurate first-op addresses; new
        # windows use the synthetic section created by a window-level INSERT.
        if before_section is not None:
            typed_payload = created_section_typed_payload.get(section)
            typed_indexed = (
                typed_payload is not None
                and _index_typed_section_payload_nodes(
                    typed_payload,
                    before_section.address,
                    node_overrides,
                )
            )
            if not typed_indexed:
                for node in split_statutory_subsections(before_section)[0]:
                    node_overrides[_subsection_segments(node.address)] = node.text
        for operation_index, operation in enumerate(operations):
            section_rekey_plan = section_rekey_by_op_id.get(operation.op_id)
            if section_rekey_plan is not None:
                # A section-level RENUMBER is structural, but this exact
                # vacated-destination plan has already moved its source body to
                # the destination base above.  Account for the operation in the
                # source section's row and emit the typed crosswalk; do not send
                # it through the generic section-text refusal path.
                op_ids.append(operation.op_id)
                actions.append(operation.action.value)
                migration_observations.append(
                    USDryRunMigrationObservation(
                        op_id=operation.op_id,
                        from_address=str(operation.target),
                        to_address=str(operation.destination),
                        state="materialized",
                        rule_id=US_DRY_RUN_SECTION_RENUMBER_VACATED_DESTINATION_RULE_ID,
                    )
                )
                continue
            compound_resolution = _resolve_compound_section_child_scope(
                operation,
                operations,
                operation_index,
                before_section,
                running,
            )
            if compound_resolution is not None:
                original_operation = operation
                operation = compound_resolution.operation
                target_recoveries.append(
                    USDryRunTargetRecovery(
                        op_id=original_operation.op_id,
                        target_address=str(original_operation.target),
                        target_segments=compound_resolution.original_segments,
                        resolved_node_segments=compound_resolution.resolved_segments,
                        rule_id=US_DRY_RUN_RECOVERED_COMPOUND_SECTION_CHILD_SCOPE_RULE_ID,
                    )
                )
            outcome = _materialize_one(
                operation,
                running,
                before_section=before_section,
                node_overrides=node_overrides,
                recoveries=target_recoveries,
                text_anchor_recoveries=text_anchor_recoveries,
                idempotent_text_insertions=idempotent_text_insertions,
                insert_after_tail_observations=insert_after_tail_observations,
                structural_projections=structural_projections,
                section_catchline_projections=section_catchline_projections,
                pending_rekeys=pending_rekeys,
                migration_observations=migration_observations,
                full_subtree_overrides=full_subtree_overrides,
                rekey_destination=_renumber_destination_used_later(
                    operation,
                    operations[operation_index + 1 :],
                    before_section,
                    operations[:operation_index],
                ),
            )
            if isinstance(outcome, USDryRunRefusal):
                refusals.append(outcome)
                composed_refused = True
                if outcome.rule_id == US_DRY_RUN_REFUSED_TEXT_TARGET_NODE_ABSENT_RULE_ID:
                    patch = operation.text_patch
                    refused_text_target = refused_text_target or bool(
                        patch is not None
                        and not _source_target_contains_text_anchor(
                            before_section,
                            operation.target,
                            before_text,
                            patch.selector.match_text,
                        )
                    )
                if (
                    operation.action is StructuralAction.REPEAL
                    and outcome.rule_id
                    == US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID
                ):
                    refused_structural_repeal = True
                continue
            materialized, signal_rule_id, signal_disposition = outcome
            if signal_rule_id:
                # SHARED MID-CHAIN RESOLVER. Every signal from ``_materialize_one``
                # carries an EMPTY materialization (the op did not land): the targeted
                # sub-section node could not be located in the running composition —
                # in a compound chain this is the one op whose foundation RENUMBER/
                # strike was refused as absent from the before edition. Rather than
                # BREAK the loop (discarding every correctly-composed sibling op and
                # tanking the section to an empty ``lawvm_wrong``), SKIP this single op
                # and CONTINUE composing the remaining ops on the running text. Record
                # the partial-composition gap; the section's final disposition is
                # decided after the whole chain composes (agreement wins; otherwise a
                # missing_source capability gap). Both the lawvm_wrong-typed and the
                # source-tree-footing (``missing_source``) node-not-located signals are
                # the same empty-materialization skip class here.
                partial_composition_gap = True
                if first_skipped_signal is None:
                    first_skipped_signal = (signal_rule_id, signal_disposition)
                continue
            op_ids.append(operation.op_id)
            actions.append(operation.action.value)
            patch = operation.text_patch
            match_texts.append(patch.selector.match_text if patch else "")
            replacements.append((patch.replacement or "") if patch else "")
            if write_receipts_out is not None and not signal_rule_id:
                # §2.3 per-op WriteReceipt at the US section-text apply seam.
                # Only for a truly materialized op (no residual signal); a
                # match-not-found signal means the op did not land. Additive
                # evidence — never feeds the dry-run gate (§2.7 grounding-neutral;
                # the sink is opt-in and the report is byte-identical without it).
                write_receipts_out.append(
                    emit_us_op_receipt(
                        operation,
                        before_text=running,
                        after_text=_normalize_text(materialized),
                    )
                )
            running = _normalize_text(materialized)

        if not op_ids and composed_refused:
            # Every op for this section was a typed refusal (e.g. all sub-section
            # structural redesigns): no section-text row is produced.
            continue

        claimed_sections.add(section_key)
        row_op_id = "+".join(op_ids) if op_ids else section_key
        row_action = "+".join(dict.fromkeys(actions)) if actions else ""
        row_match = " | ".join(m for m in match_texts if m)
        row_replacement = " | ".join(r for r in replacements if r)
        target_address = str(operations[0].target)

        if not op_ids and first_skipped_signal is not None:
            # TOTAL non-composition: every op for this section was a node-not-located
            # SIGNAL (not a compound chain — a single unresolvable op, or several all
            # unresolvable). Nothing composed, so this is NOT a partial-composition gap
            # — preserve the FIRST signal's ORIGINAL typing byte-identically (empty
            # materialization + its specific source-footing / node-not-located rule id
            # and disposition), so e.g. a single ``target_ancestor_absent_in_source_tree``
            # gap keeps its precise diagnosis rather than the generic mid-chain rule.
            skip_rule_id, skip_disposition = first_skipped_signal
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=skip_rule_id,
                    disposition=skip_disposition,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text="",
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
            continue

        materialized = running
        if _norm(materialized) == _norm(oracle_text):
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.AGREE,
                    rule_id=US_DRY_RUN_SECTION_AGREES_RULE_ID,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif (
            len(after_text_candidates_by_section.get(section, ())) > 1
            and _matches_duplicate_oracle_candidate(
                materialized,
                after_text_candidates_by_section[section],
            )
        ):
            # The after-edition carries more than one body under this label.  A
            # source-faithful materialization matches one retained candidate (or
            # its already-owned editorial projection), but no deterministic rule
            # proves which duplicate is the legal oracle node.  Preserve the
            # ambiguity and classify the residual on the oracle/source surface;
            # never select a candidate by dict/list order or rewrite our text.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_ORACLE_DUPLICATE_SECTION_LABEL_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _heading_projection_matches(
            materialized,
            oracle_text,
            tuple(
                projection
                for projection in heading_projections
                if projection.section_key == section_key
            ),
        ):
            # A typed heading-only source finding explains the exact remaining
            # delta. The body-text waist intentionally held that operation out;
            # classify the capability gap as missing_source and preserve every
            # source-faithful body edit rather than inventing a heading mutation.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_HEADING_NOT_SECTION_REPRESENTABLE_RULE_ID,
                    disposition=DISPOSITION_MISSING_SOURCE,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif oracle_editorial_finding is not None:
            # A probable-intent note is an oracle-side explanation only when no
            # exact typed heading projection already accounts for the remaining
            # delta.  Keep the narrower source-owned capability gap authoritative
            # over the broader editorial note; do not let a note hide a held-out
            # heading operation.
            oracle_editorial_findings.append(oracle_editorial_finding)
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_ORACLE_PROBABLE_INTENT_SUBSTITUTION_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_typed_insert_quote_wrapper_projection(
            before_text=before_text,
            materialized=materialized,
            oracle=oracle_text,
            operations=operations,
        ):
            # A fresh typed section INSERT carries source wrapper quotes and
            # enacted quote glyphs that the annual Code surface drops or
            # re-renders.  Preserve the typed payload in replay and classify
            # only the exact quote-character projection.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_ORACLE_TYPED_INSERT_QUOTE_WRAPPER_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_case_projection_after_source_patch(
            materialized=materialized,
            oracle_text=oracle_text,
            operations=operations,
        ):
            # USLM's typed small-caps heading operand may be lower-case while
            # the annual Code publishes the same enacted phrase in capitals.
            # Keep the source-faithful surface and account for the comparison
            # projection; case-folding is deliberately not part of replay.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_ORACLE_CASE_PROJECTION_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _norm_editorial(materialized) == _norm_editorial(oracle_text):
            # The residual vanishes once the OLRC quote-stripping/spacing editorial
            # projection is applied: our materialization is faithful to the enacted
            # instruction; the gap is on the oracle's editorial side. Disposition
            # oracle_suspect (generalized F1). Typed heading projections are tested
            # first, so this broad class cannot hide a known capability gap. We do
            # NOT repair our text to match.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_typed_child_codified_reference_projection(
            materialized=materialized,
            oracle=oracle_text,
            operations=operations,
        ):
            # The typed paragraph payload carries enacted Act-relative section
            # labels and its source catchline; the annual-edition body projects
            # those labels to codified USC references and omits the catchline.
            # Preserve the source-faithful materialization and classify only this
            # exact oracle-side projection.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=(
                        US_DRY_RUN_RESIDUAL_ORACLE_TYPED_CHILD_CODIFIED_REFERENCE_PROJECTION_RULE_ID
                    ),
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_typed_insert_usc_reference_projection(
            before_text=before_text,
            materialized=materialized,
            oracle=oracle_text,
            operations=operations,
        ):
            # The typed inserted paragraph owns the named-Act and explicit USC
            # citation.  OLRC projects that complete source citation to its
            # codified ``section N of title T`` surface; retain the enacted
            # wording and classify only the exact comparison projection.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=(
                        US_DRY_RUN_RESIDUAL_ORACLE_TYPED_INSERT_USC_REFERENCE_PROJECTION_RULE_ID
                    ),
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_typed_subsection_catchline_projection(
            before_text=before_text,
            materialized=materialized,
            oracle_text=oracle_text,
            operations=operations,
        ):
            # Compound typed subsection replacements own their subsection and
            # nested paragraph catchlines.  The section-body oracle may omit
            # those source catchlines while retaining every body word; keep the
            # enacted text in replay and classify only the exact projection.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_ORACLE_TYPED_SUBSECTION_CATCHLINE_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_source_truncated_section_insert_payload(
            before_text=before_text,
            materialized=materialized,
            oracle=oracle_text,
            operations=operations,
        ) or _has_source_truncated_headingless_subsection_payload(
            materialized=materialized,
            oracle=oracle_text,
            operations=operations,
        ) or _has_source_truncated_clause_payload(materialized, oracle_text):
            # The source XML supplied either a catchline-only whole-section INSERT,
            # a headingless subsection replacement, or a truncated structural
            # clause (e.g. "(i) any member"); our materialization faithfully
            # reproduces that source, while the oracle shows the completed body.
            # The gap is on the source/oracle surface, not the lowering, and no
            # body is synthesized here.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_SOURCE_TRUNCATED_PAYLOAD_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_olrc_grammar_cleanup(
            materialized,
            oracle_text,
            before_text,
        ):
            # Source-faithful clause deletion retained "issued a certificate"; the
            # OLRC consolidation silently renders the grammatical "issue a
            # certificate". Classify, do not repair: LawVM has no source authority
            # to mutate the retained verb.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_OLRC_GRAMMAR_CLEANUP_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_retained_title_scope_strike(
            op_id=row_op_id,
            section=section,
            match_text=row_match,
            materialized=materialized,
            oracle_text=oracle_text,
        ):
            # A same-window inserted section was touched by a later title-wide
            # each-place strike, but the oracle retained the struck phrase. The
            # materialized text follows the enacted op; classify the oracle
            # retention instead of suppressing the source-authorized strike.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_ORACLE_RETAINED_TITLE_SCOPE_STRIKE_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_act_section_insert_catchline_rekey(
            before_text=before_text,
            materialized=materialized,
            oracle_text=oracle_text,
            operations=operations,
            mappings=act_section_reference_mappings,
        ):
            # The typed inserted subsection owns both the catchline and the
            # Act-relative reference.  OLRC's body projection drops the former
            # and rekeys the latter; preserve the enacted payload and classify
            # only this complete, source-witnessed comparison projection.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=(
                        US_DRY_RUN_RESIDUAL_ORACLE_ACT_SECTION_INSERT_CATCHLINE_REKEY_RULE_ID
                    ),
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_act_section_reference_rekey(
            before_text=before_text,
            materialized=materialized,
            oracle_text=oracle_text,
            operations=operations,
            mappings=act_section_reference_mappings,
        ):
            # The amendatory lowerer carried an Act-relative section mapping from
            # its source chapeau.  The OLRC projected that mapped label into this
            # section's cross-reference; keep the enacted payload untouched and
            # classify only the complete comparison projection.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_ORACLE_ACT_SECTION_REFERENCE_REKEY_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_act_section_reference_typo(
            before_text=before_text,
            materialized=materialized,
            oracle_text=oracle_text,
            operations=operations,
            mappings=act_section_reference_mappings,
        ):
            # The typed source mapping proves the expected codified label, but
            # the annual-edition oracle carries one bounded label typo.  Replace
            # the complete source citation only in the comparison projection;
            # preserve the enacted ``of this Act`` surface in replay.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=(
                        US_DRY_RUN_RESIDUAL_ORACLE_ACT_SECTION_REFERENCE_TYPO_RULE_ID
                    ),
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_cross_reference_rekey(
            before_text=before_text,
            materialized=materialized,
            oracle_text=oracle_text,
            pairs=cross_reference_rekeys,
        ) or _has_oracle_usc_reference_rekey(
            before_text=before_text,
            materialized=materialized,
            oracle_text=oracle_text,
            pairs=usc_reference_rekeys,
        ):
            # An active source operation explicitly witnesses a cross-reference
            # mapping, but this section itself retains the old reference while
            # the OLRC after-edition applies the mapping editorially.  Keep our
            # source-faithful materialization and classify the projection only.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_ORACLE_CROSS_REFERENCE_REKEY_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_citation_suffix_cleanup(
            before_text=before_text,
            materialized=materialized,
            oracle_text=oracle_text,
            operations=operations,
        ):
            # The source payload introduced a complete prose-form citation, but
            # OLRC dropped only its courtesy ``United States Code`` suffix. Keep
            # the enacted citation in materialization and classify the exact
            # oracle projection; no source text is rewritten here.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_ORACLE_CITATION_SUFFIX_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_subsection_heading_projection(
            before_text=before_text,
            materialized=materialized,
            oracle_text=oracle_text,
            operations=operations,
        ):
            # The typed subsection payload owns its ``(a) Heading.—`` prefix,
            # but the section-text oracle begins at the first typed paragraph.
            # Preserve the source-faithful heading and classify only this exact
            # oracle projection.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_ORACLE_SUBSECTION_HEADING_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_redesignated_subsection_catchline_projection(
            before_text=before_text,
            materialized=materialized,
            oracle_text=oracle_text,
            before_section=before_section,
            after_section=after_section_by_number.get(section),
            operations=operations,
        ):
            # A source-owned subsection RENUMBER carried the node identity and
            # separately typed body edits, while the annual edition copied a
            # phrase from the updated section catchline into that renamed
            # subsection.  Keep the enacted materialization and classify only
            # the exact oracle-side catchline expansion.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=(
                        US_DRY_RUN_RESIDUAL_ORACLE_REDESIGNATED_SUBSECTION_CATCHLINE_RULE_ID
                    ),
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_retained_source_text_patch(
            before_text=before_text,
            materialized=materialized,
            oracle_text=oracle_text,
            operations=operations,
        ):
            # The source-backed, unique text patch landed in the materialization
            # while the oracle retained the exact before text.  This is an
            # oracle-retention finding, never a repair-to-oracle mutation.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_ORACLE_RETAINED_SOURCE_TEXT_PATCH_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_punctuation_after_source_patch(
            before_text=before_text,
            materialized=materialized,
            oracle_text=oracle_text,
            operations=operations,
        ):
            # The source-backed replacement landed faithfully, but OLRC removed
            # one comma immediately after its replacement boundary.  Preserve
            # the enacted punctuation and classify only the oracle projection.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_ORACLE_PUNCTUATION_AFTER_SOURCE_PATCH_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_boundary_space_after_source_patch(
            before_text=before_text,
            materialized=materialized,
            oracle_text=oracle_text,
            operations=operations,
        ):
            # A source-backed replacement crossed a word boundary without a
            # leading space; the OLRC after-edition restores one courtesy space.
            # Preserve the enacted materialization and classify only this exact
            # oracle-side projection.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_ORACLE_BOUNDARY_SPACE_AFTER_SOURCE_PATCH_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_enacted_date_expansion_after_source_patch(
            before_text=before_text,
            materialized=materialized,
            oracle_text=oracle_text,
            operations=operations,
        ):
            # The typed source patch names an enacted-date phrase; the OLRC
            # after-edition resolves it to the exact source enactment date.
            # Preserve the enacted phrase and classify only this oracle-side
            # projection.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_ORACLE_ENACTED_DATE_EXPANSION_AFTER_SOURCE_PATCH_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif _has_oracle_repealed_subunit_note_projection(
            before_text=before_text,
            materialized=materialized,
            oracle_text=oracle_text,
            operations=operations,
        ):
            # A typed subunit repeal removed the enacted body, while the annual
            # Code retained only its bracketed editorial repeal note.  Preserve
            # the source-faithful deletion and classify the exact note projection;
            # the note never authorizes replay or changes the target scope.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_ORACLE_REPEALED_SUBUNIT_NOTE_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        elif refused_structural_repeal and not _norm(oracle_text):
            # The oracle EMPTIED this section (a repeal) and the on-target REPEAL op
            # was refused as not representable at section-text granularity (there is
            # no in-text edit for whole-section deletion). Any residual left by an
            # incidental conforming each-place strike on the now-vestigial before-body
            # is NOT a wrong materialization — the oracle change is EXPLAINED by the
            # repeal we correctly recognized but our section-text surface cannot
            # render. This is a standing lowering CAPABILITY gap (``missing_source`` →
            # cnf_unsupported), never a ``lawvm_wrong`` replay bug; we do NOT repair
            # the text to the empty oracle.
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_REFUSED_STRUCTURAL_NOT_SECTION_REPRESENTABLE_RULE_ID,
                    disposition=DISPOSITION_MISSING_SOURCE,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )
        else:
            # Our composed text disagrees with the oracle after-text. We do NOT
            # repair to the oracle. Disposition lawvm_wrong; the rule id
            # distinguishes "claimed a section the oracle never changed" from
            # "materialization wrong vs a genuine oracle change".
            if not oracle_changed_here:
                # When the materialized text is significantly longer than the
                # oracle (i.e. the op inserted a large block the oracle didn't
                # record), the op was likely MIS-ROUTED by the classification
                # table to a section the PL didn't actually amend. A genuine
                # text_mismatch on an unchanged section would have a ratio
                # close to 1.0 (the op altered text that the oracle preserved);
                # a mis-route lands at >1.5x (the op appended a full new
                # section body). This is a LawVM-side over-materialization — a
                # landed replay defect, NOT an oracle pathology — so it is typed
                # to its OWN gate-BILLABLE disposition (distinct rule id, projects
                # to ``replay_bug``) rather than laundered into the benign
                # ``oracle_suspect`` family that would absorb it out of the gate.
                # The before text is still preserved (§0: over-retention is the
                # safe wrong); we never repair the over-materialized text to the
                # oracle. A near-ratio mismatch stays a plain ``lawvm_wrong``.
                mat_len = len(materialized or "")
                orc_len = max(len(oracle_text or ""), 1)
                if mat_len > orc_len * 1.5 and oracle_changed_here is False:
                    rule_id = US_DRY_RUN_RESIDUAL_OVER_MATERIALIZED_MIS_ROUTE_RULE_ID
                    disposition = DISPOSITION_OVER_MATERIALIZED
                else:
                    rule_id = US_DRY_RUN_RESIDUAL_CLAIMED_BUT_ORACLE_UNCHANGED_RULE_ID
                    disposition = DISPOSITION_LAWVM_WRONG
            elif section in deferred_refusal_sections:
                # The oracle changed this section AND at least one on-target op
                # was deferred on temporal grounds: the OLRC pre-incorporated
                # future-effective text (F3), so this composed-vs-oracle mismatch
                # is temporally incommensurable — driven by ops we CORRECTLY did
                # not apply, not (provably) by a wrong materialization.
                rule_id = US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
                disposition = DISPOSITION_DEFERRED_OP
            elif section in lowering_sentence_strike_sections:
                # The lowerer recognized on-target ordinal-sentence surgery but
                # withheld it as not section-representable. If some other op still
                # claimed the section and the composed text mismatches an oracle
                # change, the gap is the held-out sentence-surgery capability, not a
                # wrong landed materialization. Preserve a typed sentence-surgery
                # witness; do not synthesize a sentence op or repair to oracle.
                rule_id = lowering_sentence_surgery_rule_by_section.get(
                    section,
                    SENTENCE_STRIKE_FINDING_RULE_ID,
                )
                disposition = DISPOSITION_MISSING_SOURCE
            elif partial_composition_gap:
                # SHARED MID-CHAIN RESOLVER outcome. One compound-chain op could not
                # resolve its sub-section target against the running composition (its
                # foundation RENUMBER/strike was refused as absent from the before
                # edition, or its ancestor level is absent from the source tree) and was
                # SKIPPED; the surviving composition does not fully agree. This is a
                # resolver CAPABILITY GAP — not a wrong materialization of a landed op.
                # Type ``missing_source`` (cnf_unsupported), never ``lawvm_wrong``. The
                # composed text is PRESERVED (§0: over-retention is the safe wrong); we
                # never repair to the oracle and never discard the correctly-composed
                # sibling ops. When the skipped op carried a SPECIFIC source-tree-footing
                # diagnosis (``target_ancestor_absent_in_source_tree`` etc. — a
                # ``missing_source``-typed signal), keep that PRECISE rule id (it is more
                # informative than the generic mid-chain gap); only the plain
                # node-not-located (``lawvm_wrong``-typed) skip uses the generic mid-chain
                # rule. Either way the disposition is the honest ``missing_source``.
                if (
                    first_skipped_signal is not None
                    and first_skipped_signal[1] == DISPOSITION_MISSING_SOURCE
                ):
                    rule_id = first_skipped_signal[0]
                else:
                    rule_id = (
                        US_DRY_RUN_RESIDUAL_PARTIAL_COMPOSITION_MID_CHAIN_GAP_RULE_ID
                    )
                disposition = DISPOSITION_MISSING_SOURCE
            elif refused_text_target and oracle_changed_here:
                # A text/RENUMBER target was explicitly refused because the
                # before/running edition did not expose the source-named node or
                # anchor, while at least one sibling operation still composed.  The
                # refusal remains visible above; the surviving source-faithful text
                # is preserved, but a changed-oracle mismatch cannot be charged as a
                # replay bug when the section contains this unresolved source lane.
                # Keep the rule narrower than the generic mid-chain gap so the
                # comparison ledger records the exact capability frontier.
                rule_id = US_DRY_RUN_RESIDUAL_TEXT_TARGET_NODE_ABSENT_RULE_ID
                disposition = DISPOSITION_MISSING_SOURCE
            else:
                rule_id = US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID
                disposition = DISPOSITION_LAWVM_WRONG
            rows.append(
                USDryRunSectionRow(
                    op_id=row_op_id,
                    action=row_action,
                    target_address=target_address,
                    section_key=section_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=rule_id,
                    disposition=disposition,
                    match_text=row_match,
                    replacement=row_replacement,
                    before_text=before_text,
                    materialized_text=materialized,
                    oracle_text=oracle_text,
                    oracle_changed=oracle_changed_here,
                )
            )

    # A vacated section destination has no ordinary operation queue of its own:
    # the source RENUMBER is routed under the old label, while the old body is
    # carried here by the typed migration plan.  Publish one destination row so
    # the moved state is accounted for and the changed-section boundary does not
    # hide the rekey behind the source INSERT.
    for plan in section_rekey_plans:
        destination_key = f"{title}:{plan.destination_section}"
        if destination_key in claimed_sections:
            # The recognizer currently excludes competing destination targets;
            # retain a defensive ambiguity guard if that contract changes.
            continue
        destination_oracle = after_text_by_section.get(plan.destination_section, "")
        destination_before = original_before_text_by_section.get(
            plan.destination_section, ""
        )
        destination_materialized = plan.source_text
        destination_changed = _norm(destination_before) != _norm(destination_oracle)
        destination_op_id = f"{plan.operation.op_id}@destination"
        if _norm(destination_materialized) == _norm(destination_oracle):
            rows.append(
                USDryRunSectionRow(
                    op_id=destination_op_id,
                    action=plan.operation.action.value,
                    target_address=str(plan.operation.destination),
                    section_key=destination_key,
                    row_status=USDryRunRowStatus.AGREE,
                    rule_id=US_DRY_RUN_SECTION_AGREES_RULE_ID,
                    before_text=destination_before,
                    materialized_text=destination_materialized,
                    oracle_text=destination_oracle,
                    oracle_changed=destination_changed,
                )
            )
        elif _norm_editorial(destination_materialized) == _norm_editorial(
            destination_oracle
        ):
            rows.append(
                USDryRunSectionRow(
                    op_id=destination_op_id,
                    action=plan.operation.action.value,
                    target_address=str(plan.operation.destination),
                    section_key=destination_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    before_text=destination_before,
                    materialized_text=destination_materialized,
                    oracle_text=destination_oracle,
                    oracle_changed=destination_changed,
                )
            )
        else:
            rows.append(
                USDryRunSectionRow(
                    op_id=destination_op_id,
                    action=plan.operation.action.value,
                    target_address=str(plan.operation.destination),
                    section_key=destination_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID,
                    disposition=DISPOSITION_LAWVM_WRONG,
                    before_text=destination_before,
                    materialized_text=destination_materialized,
                    oracle_text=destination_oracle,
                    oracle_changed=destination_changed,
                )
            )
        claimed_sections.add(destination_key)

    # A same-wave INSERT→RENUMBER migration has no old-edition source body to
    # publish under the temporary label. Emit the moved inserted body only at its
    # typed destination, with the migration observation as the operation-level
    # witness. The comparison branches mirror the vacated-destination carrier;
    # neither branch edits the source-faithful materialized text.
    for plan in section_created_rekey_plans:
        destination_key = f"{title}:{plan.destination_section}"
        if destination_key in claimed_sections:
            # The recognizer excludes competing destination operations, but keep
            # this defensive guard so a future extension cannot overwrite a row.
            continue
        migration_observations.append(
            USDryRunMigrationObservation(
                op_id=plan.operation.op_id,
                from_address=str(plan.operation.target),
                to_address=str(plan.operation.destination),
                state="materialized",
                rule_id=US_DRY_RUN_SECTION_RENUMBER_CREATED_DESTINATION_RULE_ID,
            )
        )
        destination_oracle = after_text_by_section.get(plan.destination_section, "")
        destination_before = original_before_text_by_section.get(
            plan.destination_section, ""
        )
        destination_materialized = plan.source_text
        destination_changed = _norm(destination_before) != _norm(destination_oracle)
        destination_op_id = f"{plan.operation.op_id}@destination"
        if _norm(destination_materialized) == _norm(destination_oracle):
            rows.append(
                USDryRunSectionRow(
                    op_id=destination_op_id,
                    action=plan.operation.action.value,
                    target_address=str(plan.operation.destination),
                    section_key=destination_key,
                    row_status=USDryRunRowStatus.AGREE,
                    rule_id=US_DRY_RUN_SECTION_AGREES_RULE_ID,
                    before_text=destination_before,
                    materialized_text=destination_materialized,
                    oracle_text=destination_oracle,
                    oracle_changed=destination_changed,
                )
            )
        elif _norm_editorial(destination_materialized) == _norm_editorial(
            destination_oracle
        ):
            rows.append(
                USDryRunSectionRow(
                    op_id=destination_op_id,
                    action=plan.operation.action.value,
                    target_address=str(plan.operation.destination),
                    section_key=destination_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    before_text=destination_before,
                    materialized_text=destination_materialized,
                    oracle_text=destination_oracle,
                    oracle_changed=destination_changed,
                )
            )
        elif _has_oracle_created_section_dash_projection(
            insert_operation=plan.insert_operation,
            materialized=destination_materialized,
            oracle=destination_oracle,
        ):
            rows.append(
                USDryRunSectionRow(
                    op_id=destination_op_id,
                    action=plan.operation.action.value,
                    target_address=str(plan.operation.destination),
                    section_key=destination_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_ORACLE_CREATED_SECTION_DASH_PROJECTION_RULE_ID,
                    disposition=DISPOSITION_ORACLE_SUSPECT,
                    before_text=destination_before,
                    materialized_text=destination_materialized,
                    oracle_text=destination_oracle,
                    oracle_changed=destination_changed,
                )
            )
        else:
            rows.append(
                USDryRunSectionRow(
                    op_id=destination_op_id,
                    action=plan.operation.action.value,
                    target_address=str(plan.operation.destination),
                    section_key=destination_key,
                    row_status=USDryRunRowStatus.RESIDUAL,
                    rule_id=US_DRY_RUN_RESIDUAL_TEXT_MISMATCH_RULE_ID,
                    disposition=DISPOSITION_LAWVM_WRONG,
                    before_text=destination_before,
                    materialized_text=destination_materialized,
                    oracle_text=destination_oracle,
                    oracle_changed=destination_changed,
                )
            )
        claimed_sections.add(destination_key)

    claimed_tuple = tuple(sorted(claimed_sections, key=_section_sort_key))

    # F2: consult the temporal/sunset detector before settling on a residual. A
    # proven reversion reclassifies an unclaimed change from missing_source, and
    # the narrow claimed lane reclassifies only an operation whose whole target
    # subtree has expired from the after-edition. An ambiguous temporal note stays
    # a typed finding; the detector never repairs to the oracle.
    claimed_rows = {row.section_key: row for row in rows}
    claimed_operations = {
        f"{title}:{section}": tuple(operations)
        for section, operations in section_ops.items()
    }
    sunset_reversions, sunset_findings = _detect_sunsets(
        title=title,
        before_year=before_year,
        after_year=after_year,
        before_doc=before_doc,
        after_doc=after_doc,
        prior_docs=prior_docs,
        oracle_changed=oracle_changed,
        claimed=set(claimed_tuple),
        claimed_rows=claimed_rows,
        claimed_operations=claimed_operations,
    )
    sunset_overlay_materializations = _materialize_sunset_overlays(
        title=title,
        before_year=before_year,
        after_year=after_year,
        before_doc=before_doc,
        after_doc=after_doc,
        classifications=sunset_reversions,
    )

    # A claimed sunset row still carries its source operation and materialized
    # text as evidence, but its residual family is temporal rather than a replay
    # defect.  Keep the row itself typed so every projection sees the same
    # disposition; the sunset witness remains on the report carrier.
    sunset_keys = {f"{title}:{classification.section}" for classification in sunset_reversions}
    for index, row in enumerate(rows):
        if row.section_key not in sunset_keys:
            continue
        if row.row_status is not USDryRunRowStatus.RESIDUAL:
            continue
        rows[index] = _dc_replace(
            row,
            rule_id=US_SUNSET_REVERSION_RULE_ID,
            disposition=DISPOSITION_SUNSET_REVERSION,
        )

    boundary = _build_boundary_proof(
        title=title,
        oracle_changed=oracle_changed,
        claimed=claimed_tuple,
    )

    # Preserve every lowered operation's source footing, including operations
    # refused before section composition and fan-out operations whose concrete
    # target id differs from the incumbent report operation.  The evidence
    # carrier is built from typed operations already in memory; no raw Public
    # Law text is re-scanned after lowering (§1.12).
    source_operations = [
        operation
        for _enacted, _statute_id, _blob, lowered_report in lowered_reports
        for operation in lowered_report.operations()
    ]
    source_operations.extend(
        operation
        for operations in section_ops.values()
        for operation in operations
    )
    source_operations.extend(plan.operation for plan in section_rekey_plans)
    source_occurrences = build_us_dry_run_source_occurrences(source_operations)

    # Stage 8: join only explicit source-tree Act mappings to their emitted
    # operations.  The lowerer has already owned the mapping and operation
    # identity; this projection performs no raw Public Law re-scan and never
    # promotes a U.S.C. target into replay authority.
    codification_source_join, codification_unresolved_mapping_ids = (
        _build_us_codification_source_join(
            plaw_blobs=plaw_blobs,
            mappings=tuple(act_section_reference_mappings),
            operations=tuple(flat_ops),
        )
    )

    unique_target_recoveries = _deduplicate_target_recovery_observations(
        target_recoveries
    )
    return USDryRunReport(
        title=title,
        before_year=before_year,
        after_year=after_year,
        statute_ids=tuple(sorted(plaw_blobs)),
        rows=tuple(rows),
        refusals=tuple(refusals),
        oracle_changed_sections=oracle_changed,
        claimed_sections=claimed_tuple,
        boundary_proof=boundary,
        source_occurrences=source_occurrences,
        lowering_findings=tuple(lowering_findings),
        act_section_reference_mappings=tuple(act_section_reference_mappings),
        codification_source_join=codification_source_join,
        codification_unresolved_mapping_ids=codification_unresolved_mapping_ids,
        sunset_reversions=sunset_reversions,
        sunset_findings=sunset_findings,
        sunset_overlay_materializations=sunset_overlay_materializations,
        temporal_account=temporal_account,
        temporal_duplicate_operation_ids=tuple(temporal_duplicate_operation_ids),
        target_recoveries=unique_target_recoveries,
        target_recovery_duplicate_count=(
            len(target_recoveries) - len(unique_target_recoveries)
        ),
        migration_observations=tuple(migration_observations),
        text_anchor_recoveries=tuple(text_anchor_recoveries),
        idempotent_text_insertions=tuple(idempotent_text_insertions),
        insert_after_tail_observations=tuple(insert_after_tail_observations),
        structural_projections=tuple(structural_projections),
        section_catchline_projections=tuple(section_catchline_projections),
        heading_projections=tuple(heading_projections),
        oracle_editorial_findings=tuple(oracle_editorial_findings),
        duplicate_section_witnesses=duplicate_section_witnesses,
        clause_ast_shadows=tuple(clause_ast_shadows),
        same_moment_findings=same_moment_findings,
        lowering_deferred_sections=tuple(
            sorted(f"{title}:{s}" for s in lowering_deferred_sections)
        ),
        lowering_sentence_strike_sections=tuple(
            sorted(f"{title}:{s}" for s in lowering_sentence_strike_sections)
        ),
    )


def _materialize_sunset_overlays(
    *,
    title: int,
    before_year: str,
    after_year: str,
    before_doc: UscSourceDocument,
    after_doc: UscSourceDocument,
    classifications: Sequence[SunsetClassification],
) -> tuple[USOverlayMaterialization, ...]:
    """Fold proven sunset classifications over source-owned section state.

    The detector owns the temporal claim; this helper owns only the
    point-in-time overlay fold.  A classification with a source-proven prior
    permanent version and an expiry date is materialized at the after-edition
    cutoff and must select that permanent background with ``reverted=True``.
    A note-only or date-incomplete classification is retained as an explicit
    ``WITHHELD`` materialization rather than borrowing the after text as an
    unowned legal-time background.
    """

    before_candidates = _section_text_candidates(before_doc)
    after_candidates = _section_text_candidates(after_doc)
    after_cutoff = (
        f"{after_year}-12-31"
        if re.fullmatch(r"[0-9]{4}", after_year)
        else ""
    )
    materializations: list[USOverlayMaterialization] = []
    for classification in classifications:
        section = classification.section
        address = LegalAddress(
            path=(("title", str(title)), ("section", section))
        )
        lineage_event_id = (
            f"us:sunset:{title}:{section}:{before_year}->{after_year}"
        )
        witness = classification.witness
        before_texts = before_candidates.get(section, ())
        after_texts = after_candidates.get(section, ())
        future_expiry = bool(after_cutoff) and bool(witness.sunset_date) and (
            witness.sunset_date > after_cutoff
        )
        if (
            not after_cutoff
            or future_expiry
            or len(before_texts) != 1
            or len(after_texts) != 1
            or witness.permanent_version is None
            or witness.temporary_version is None
        ):
            materializations.append(
                USOverlayMaterialization(
                    address=address,
                    # The fallback is an explicit carrier sentinel for a
                    # malformed edition label; the selection is WITHHELD and
                    # therefore cannot be interpreted as legal-time authority.
                    as_of=after_cutoff or "0001-01-01",
                    selection=USOverlaySelection.WITHHELD,
                    selected_version=None,
                    reverted=False,
                    lineage_event_id=lineage_event_id,
                    rule_id=US_TEMPORAL_OVERLAY_UNRESOLVED_RULE_ID,
                )
            )
            continue

        permanent_content, temporary_content = build_us_sunset_overlay_contents(
            title=title,
            section=section,
            before_year=before_year,
            after_year=after_year,
            before_text=before_texts[0],
            after_text=after_texts[0],
        )
        overlay = build_us_sunset_overlay(
            classification,
            address,
            permanent_content,
            temporary_content,
            lineage_event_id,
        )
        materializations.append(
            materialize_us_temporary_overlay(overlay, after_cutoff)
        )
    return tuple(materializations)


def _detect_sunsets(
    *,
    title: int,
    before_year: str,
    after_year: str,
    before_doc: UscSourceDocument,
    after_doc: UscSourceDocument,
    prior_docs: Mapping[str, UscSourceDocument],
    oracle_changed: tuple[str, ...],
    claimed: set[str],
    claimed_rows: Mapping[str, USDryRunSectionRow] | None = None,
    claimed_operations: Mapping[str, Sequence[LegalOperation]] | None = None,
) -> tuple[tuple[SunsetClassification, ...], tuple[SunsetFinding, ...]]:
    """Run the sunset detector over oracle-changed sections.

    The ordinary lane considers only unclaimed sections: a claimed residual is
    normally a replay/lowering result, not a temporal reversion.  A narrow
    claimed lane is admitted when every operation targets a structural node that
    is absent from the after-edition tree and the row is already a residual.  That
    is the source-owned shape of a temporary overlay whose final text has expired;
    an ordinary text patch targeting a live node remains billable.
    """
    before_candidates = _section_text_candidates(before_doc)
    after_candidates = _section_text_candidates(after_doc)

    reversions: list[SunsetClassification] = []
    findings: list[SunsetFinding] = []
    for section_key in oracle_changed:
        _t, _, section = section_key.partition(":")
        if section_key in claimed:
            row = (claimed_rows or {}).get(section_key)
            operations = (claimed_operations or {}).get(section_key, ())
            after_section = after_doc.section_by_number(section)
            if (
                row is None
                or row.row_status is not USDryRunRowStatus.RESIDUAL
                or after_section is None
                or not _claimed_sunset_targets_are_absent(
                    operations,
                    after_section=after_section,
                )
            ):
                continue
        before_texts = before_candidates.get(section, ())
        after_texts = after_candidates.get(section, ())
        # Sunset classification needs one before/after body as its temporal
        # witness.  Duplicate labels are source-shape ambiguity, not a license to
        # pick a body by dict order; leave that section on the ordinary residual
        # surface where the duplicate witness remains visible.
        if len(before_texts) != 1 or len(after_texts) != 1:
            # The section is absent or structurally ambiguous: not a proven text
            # reversion.
            continue
        after_section = after_doc.section_by_number(section)
        if after_section is None:
            continue
        prior_texts: dict[str, str] = {}
        for year, doc in prior_docs.items():
            ps = doc.section_by_number(section)
            if ps is not None:
                prior_texts[year] = ps.statutory_text
        result = classify_sunset_reversion(
            title=title,
            section=section,
            before_year=before_year,
            after_year=after_year,
            before_text=before_texts[0],
            after_text=after_texts[0],
            after_section=after_section,
            prior_edition_texts=prior_texts,
        )
        if result.classification is not None:
            reversions.append(result.classification)
        elif result.finding is not None:
            findings.append(result.finding)
    return tuple(reversions), tuple(findings)


def _claimed_sunset_targets_are_absent(
    operations: Sequence[LegalOperation],
    *,
    after_section: UscSection,
) -> bool:
    """Prove that a claimed row only touched an expired structural overlay.

    This is deliberately stricter than comparing text: every operation must name
    a sub-section path, and no exact path may survive in the after-edition source
    tree.  A section-level operation, a live target, or an empty operation list
    therefore cannot acquire sunset classification from an oracle resemblance.
    """
    if not operations:
        return False
    after_nodes, _findings = split_statutory_subsections(after_section)
    live_paths = tuple(
        _normalized_subsection_segments(_subsection_segments(node.address))
        for node in after_nodes
    )
    for operation in operations:
        target_segments = _subsection_segments(operation.target)
        if not target_segments:
            return False
        normalized_target = _normalized_subsection_segments(target_segments)
        if any(path == normalized_target for path in live_paths):
            return False
    return True


def _build_boundary_proof(
    *,
    title: int,
    oracle_changed: tuple[str, ...],
    claimed: tuple[str, ...],
) -> MutationBoundaryProof:
    """Prove the claimed changed-section set against the oracle's actual one.

    Each section is one mutation-boundary tree path. ``changed_paths`` is the
    oracle's actual changed-section set (the witness); ``selected_target_paths`` is
    the section set our ops claim to touch. Covered = the intersection;
    unexplained = oracle-changed-but-not-claimed (the honest ``missing_source``
    gap). When the two sets match exactly the boundary is ``proved``; otherwise it
    is ``unresolved`` (a missing lowering surfaces here, never hidden).
    """
    changed_set = set(oracle_changed)
    claimed_set = set(claimed)

    def _paths(section_keys: Iterable[str]) -> tuple[TreePath, ...]:
        out: list[TreePath] = []
        for section_key in section_keys:
            sk_title, _, section = section_key.partition(":")
            out.append(_section_tree_path(sk_title or str(title), section))
        return tuple(out)

    changed_paths = _paths(sorted(changed_set, key=_section_sort_key))
    selected_paths = _paths(claimed)
    covered = sorted(changed_set & claimed_set, key=_section_sort_key)
    unexplained = sorted(changed_set - claimed_set, key=_section_sort_key)
    # Claimed sections the oracle did not change are an over-claim: surface them in
    # detail (they are not part of the oracle changed set, so not "changed_paths").
    over_claimed = sorted(claimed_set - changed_set, key=_section_sort_key)

    boundary_holds = not unexplained and not over_claimed
    status = "proved" if boundary_holds else "unresolved"
    result_codes = () if boundary_holds else ("REPLAY_APPLY_BOUNDARY_UNRESOLVED",)

    return MutationBoundaryProof(
        proof_id=f"us_dry_run:title{title}:changed_set",
        jurisdiction="us",
        materialization_surface=_BOUNDARY_SURFACE,
        operation_id=f"us_dry_run_title{title}_window",
        owner_phase=_OWNER_PHASE,
        rule_id=(
            "us_dry_run_changed_section_set_matches_oracle"
            if boundary_holds
            else "us_dry_run_changed_section_set_diverges_from_oracle"
        ),
        boundary_proof_status=status,
        outcome="changed_section_set_boundary",
        selected_target_paths=selected_paths,
        changed_paths=changed_paths,
        covered_changed_paths=_paths(covered),
        unexplained_changed_paths=_paths(unexplained),
        result_codes=result_codes,
        path_set_invariant_holds=boundary_holds,
        safe_default=_BOUNDARY_SAFE_DEFAULT,
        forbidden_shortcuts=_BOUNDARY_FORBIDDEN_SHORTCUTS,
        detail={
            "oracle_changed_sections": list(oracle_changed),
            "claimed_sections": list(claimed),
            "missing_source_sections": list(unexplained),
            "over_claimed_sections": list(over_claimed),
        },
    )


# ---------------------------------------------------------------------------
# Archive-backed window assembly
# ---------------------------------------------------------------------------


class USDryRunWindowError(ValueError):
    """A requested dry-run window source was not present in the archive."""

    def __init__(self, rule_id: str, message: str) -> None:
        super().__init__(message)
        self.rule_id = rule_id


@dataclass(frozen=True, slots=True)
class USDryRunArchiveAssembly:
    """Archive-backed dry-run result with a complete source account.

    ``report`` is absent only when a required before/after edition is missing;
    missing Public Laws still produce a section report over the available source
    subset and are marked ``PARTIAL``.  The source account remains evidence and
    never authorizes an operation.
    """

    report: USDryRunReport | None
    source_account: USSourceAccount
    status: USSourceWindowStatus


def _archive_source_requests(
    *,
    title: int,
    before_year: int,
    after_year: int,
    plaw_locators: Mapping[str, str],
    additional_manifestations: Iterable[USSourceRequest] = (),
    manifestation_ladders: Iterable[USOfficialManifestationLadder] = (),
) -> tuple[USSourceRequest, ...]:
    requests: list[USSourceRequest] = [
        USSourceRequest(
            source_id=f"usc-before:{title}:{before_year}",
            locator=f"us://usc/{before_year}/title{title}.htm",
            role=USSourceRole.USC_BEFORE,
        ),
        USSourceRequest(
            source_id=f"usc-after:{title}:{after_year}",
            locator=f"us://usc/{after_year}/title{title}.htm",
            role=USSourceRole.USC_AFTER,
        ),
    ]
    requests.extend(
        USSourceRequest(
            source_id=f"plaw:{statute_id}",
            locator=locator,
            role=USSourceRole.PUBLIC_LAW_USLM,
            # The before/after editions are required comparison coordinates;
            # individual Public Laws are independently accounted so one missing
            # law yields a partial run rather than erasing available evidence.
            required=False,
        )
        for statute_id, locator in sorted(plaw_locators.items())
    )
    # Alternate official manifestations are supplied as already-identified
    # typed requests.  Their locator/role relationship is evidence only; this
    # seam never invents a namespace or treats similar bytes as equivalent.
    requests.extend(additional_manifestations)
    for ladder in manifestation_ladders:
        if not isinstance(ladder, USOfficialManifestationLadder):
            raise TypeError(
                "manifestation_ladders must contain USOfficialManifestationLadder values"
            )
        requests.extend(ladder.requests)
    return tuple(requests)


def build_us_dry_run_partial_from_archive(
    archive: UsArchiveReader,
    *,
    title: int,
    before_year: int,
    after_year: int,
    plaw_locators: Mapping[str, str],
    enacted: str = "",
    prior_edition_years: tuple[int, ...] = (),
    classification_index: Any = None,
    additional_manifestations: Iterable[USSourceRequest] = (),
    manifestation_ladders: Iterable[USOfficialManifestationLadder] = (),
) -> USDryRunArchiveAssembly:
    """Assemble a window without erasing unavailable Public Law rows.

    Before/after editions are required comparison coordinates.  Each requested
    Public Law is independently accounted for; missing law bytes are omitted from
    the available blob map solely for this dry-run and remain visible in the
    returned account.  This function intentionally leaves the historical strict
    :func:`build_us_dry_run_from_archive` behavior unchanged for callers that
    require an all-source gate.  ``additional_manifestations`` is an explicit
    official-source ladder supplied by acquisition (for example a slip-law HTML
    row related to ``plaw:PL 118-5``).  It is hashed and accounted for but never
    substituted into the Public Law byte map or treated as semantically
    equivalent by this function.
    """

    requests = _archive_source_requests(
        title=title,
        before_year=before_year,
        after_year=after_year,
        plaw_locators=plaw_locators,
        additional_manifestations=additional_manifestations,
        manifestation_ladders=manifestation_ladders,
    )
    account, available = build_source_account(requests, archive.get)
    if account.status is USSourceWindowStatus.BLOCKED:
        return USDryRunArchiveAssembly(
            report=None,
            source_account=account,
            status=USSourceWindowStatus.BLOCKED,
        )

    before_id = f"usc-before:{title}:{before_year}"
    after_id = f"usc-after:{title}:{after_year}"
    before = available[before_id]
    after = available[after_id]
    plaw_blobs = {
        statute_id: available[f"plaw:{statute_id}"]
        for statute_id in plaw_locators
        if f"plaw:{statute_id}" in available
    }

    prior_edition_htms: dict[str, bytes] = {}
    for year in prior_edition_years:
        if year > before_year:
            continue
        prior = read_usc_annual(archive, year, title)
        if prior is not None:
            prior_edition_htms[str(year)] = prior

    currency = extract_usc_edition_currency(after)
    cross_act_effective_dates = _archive_cross_act_effective_dates(
        archive,
        plaw_blobs,
    )
    codification_body_payloads = _archive_codification_body_payloads(
        archive,
        plaw_blobs,
    )
    report = build_us_dry_run(
        before_htm=before,
        after_htm=after,
        plaw_blobs=plaw_blobs,
        title=title,
        before_year=str(before_year),
        after_year=str(after_year),
        enacted=enacted,
        prior_edition_htms=prior_edition_htms,
        classification_index=classification_index,
        after_laws_enacted_through=currency.get("laws_enacted_through", ""),
        cross_act_effective_dates=cross_act_effective_dates,
        codification_body_payloads=codification_body_payloads,
    )
    return USDryRunArchiveAssembly(
        report=report,
        source_account=account,
        status=account.status,
    )


_PUBLIC_LAW_ID_RE = compile_classifier_regex(r"^PL\s+(?P<congress>\d+)-(?P<number>\d+)$", classifier_id="us_federal.dry_run.module.13842", enable_prefilter=True)


def _archive_cross_act_effective_dates(
    archive: UsArchiveReader,
    plaw_blobs: Mapping[str, bytes],
) -> dict[tuple[str, str], str]:
    """Resolve explicit cross-Act commencement witnesses from the archive.

    The amendatory parser returns a typed Public Law/title dependency. This
    adapter supplies replay with a date only when the cited Public Law is
    present and its named title contains one unambiguous title-level effective
    date. Missing or conflicting witnesses stay unresolved, so the ordinary
    pending-condition refusal remains visible to the dry-run report.
    """
    resolved: dict[tuple[str, str], str] = {}
    ambiguous: set[tuple[str, str]] = set()
    cited_blobs: dict[str, bytes | None] = {}
    for blob in plaw_blobs.values():
        for statute_id, title_token in extract_cross_act_effective_date_references(blob):
            key = (statute_id, title_token)
            if key in ambiguous:
                continue
            match = _PUBLIC_LAW_ID_RE.fullmatch(statute_id)
            if match is None:
                continue
            if statute_id not in cited_blobs:
                cited_blobs[statute_id] = read_plaw_locator(
                    archive,
                    plaw_locator(int(match.group("congress")), int(match.group("number"))),
                )
            cited_blob = cited_blobs[statute_id]
            if cited_blob is None:
                continue
            effective = extract_public_law_title_effective_date(
                cited_blob,
                title_token=title_token,
            )
            if not effective:
                continue
            prior = resolved.get(key)
            if prior is not None and prior != effective:
                ambiguous.add(key)
                resolved.pop(key, None)
            elif key not in ambiguous:
                resolved[key] = effective
    return resolved


def _archive_codification_body_payloads(
    archive: UsArchiveReader,
    plaw_blobs: Mapping[str, bytes],
) -> dict[str, USCodificationBodyPayload]:
    """Resolve exact codification body joins from cited Public Laws.

    A source instruction may authorize a body splice only when its cited Act is
    present and the named section/subsection range yields one complete typed
    payload.  Missing, malformed, or conflicting joins remain absent so the
    lowerer emits a conserved strict-rejectable finding instead of replaying a
    catchline-only insert.
    """
    resolved: dict[str, USCodificationBodyPayload] = {}
    ambiguous: set[str] = set()
    cited_blobs: dict[str, bytes | None] = {}
    for source_statute_id, blob in plaw_blobs.items():
        for reference in extract_codification_text_references(blob):
            instruction_id = reference.source_instruction_id
            if instruction_id in ambiguous:
                continue
            match = _PUBLIC_LAW_ID_RE.fullmatch(reference.underlying_statute_id)
            if match is None:
                continue
            if reference.underlying_statute_id not in cited_blobs:
                cited_blobs[reference.underlying_statute_id] = read_plaw_locator(
                    archive,
                    plaw_locator(
                        int(match.group("congress")),
                        int(match.group("number")),
                    ),
                )
            cited_blob = cited_blobs[reference.underlying_statute_id]
            if cited_blob is None:
                continue
            payload = build_codification_body_payload(
                reference,
                source_statute_id=source_statute_id,
                underlying_data=cited_blob,
            )
            if payload is None:
                continue
            prior = resolved.get(instruction_id)
            if prior is not None and prior != payload:
                ambiguous.add(instruction_id)
                resolved.pop(instruction_id, None)
            elif instruction_id not in ambiguous:
                resolved[instruction_id] = payload
    return resolved


def build_us_dry_run_from_archive(
    archive: UsArchiveReader,
    *,
    title: int,
    before_year: int,
    after_year: int,
    plaw_locators: Mapping[str, str],
    enacted: str = "",
    prior_edition_years: tuple[int, ...] = (),
    classification_index: Any = None,
) -> USDryRunReport:
    """Assemble and run the dry-run for one window directly from the archive.

    ``plaw_locators`` maps a statute id (e.g. ``"PL 118-42"``) to its canonical
    ``us://plaw/...`` locator. Every requested source (both editions and each PL)
    must be present; a missing source raises :class:`USDryRunWindowError` rather
    than running a silently-partial window.

    ``prior_edition_years`` are earlier USC edition years (at or before
    ``before_year``) loaded as prior-permanent reversion targets for the F2 sunset
    layer (channel a). Years not present in the archive are skipped silently — they
    only strengthen channel (a); the note-based channel (b) does not depend on
    them. Required window sources (the before/after editions and the PLs) still
    raise loudly when absent.
    """
    before = read_usc_annual(archive, before_year, title)
    if before is None:
        raise USDryRunWindowError(
            US_DRY_RUN_WINDOW_SOURCE_MISSING_RULE_ID,
            f"before edition us://usc/{before_year}/title{title}.htm not in archive",
        )
    after = read_usc_annual(archive, after_year, title)
    if after is None:
        raise USDryRunWindowError(
            US_DRY_RUN_WINDOW_SOURCE_MISSING_RULE_ID,
            f"after edition us://usc/{after_year}/title{title}.htm not in archive",
        )

    plaw_blobs: dict[str, bytes] = {}
    for statute_id, locator in plaw_locators.items():
        blob = read_plaw_locator(archive, locator)
        if blob is None:
            raise USDryRunWindowError(
                US_DRY_RUN_WINDOW_SOURCE_MISSING_RULE_ID,
                f"public law {statute_id} ({locator}) not in archive",
            )
        plaw_blobs[statute_id] = blob

    prior_edition_htms: dict[str, bytes] = {}
    for year in prior_edition_years:
        if year > before_year:
            continue
        prior = read_usc_annual(archive, year, title)
        if prior is not None:
            prior_edition_htms[str(year)] = prior

    # The after edition's self-declared enacted-through marker is the honest
    # window cutoff (see the ``after_laws_enacted_through`` note in
    # :func:`build_us_dry_run`); absence falls back to the December-31 heuristic.
    currency = extract_usc_edition_currency(after)
    cross_act_effective_dates = _archive_cross_act_effective_dates(
        archive,
        plaw_blobs,
    )
    codification_body_payloads = _archive_codification_body_payloads(
        archive,
        plaw_blobs,
    )

    return build_us_dry_run(
        before_htm=before,
        after_htm=after,
        plaw_blobs=plaw_blobs,
        title=title,
        before_year=str(before_year),
        after_year=str(after_year),
        enacted=enacted,
        prior_edition_htms=prior_edition_htms,
        classification_index=classification_index,
        after_laws_enacted_through=currency.get("laws_enacted_through", ""),
        cross_act_effective_dates=cross_act_effective_dates,
        codification_body_payloads=codification_body_payloads,
    )
