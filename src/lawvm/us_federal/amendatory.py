"""Lower U.S. Public Law USLM amendatory text into canonical LegalOperation candidates.

This is the first U.S. surface that compiles enacted amendatory instructions into
core ``LegalOperation`` envelopes. It does **not** apply them, materialize text, or
claim replay agreement: every op produced here is a *candidate* whose truth is only
established later by the dry-run against the USC oracle.

Source signal
-------------
govinfo PLAW USLM XML marks amendatory language structurally:

- ``<ref href="/us/usc/t11/s101/10A">`` carries the amendment target (and its
  prose form ``Section 101(10A) of title 11, United States Code``);
- ``<amendingAction type="amend|delete|insert|add|redesignate|repeal">`` tags the
  action verbs;
- ``<quotedText>`` carries inline old/new strings (strike/insert);
- ``<quotedContent>`` carries quoted block payloads (add-at-end / amend-to-read).

We lower the *common* forms the prompt enumerates. Anything we cannot lower is
NEVER silently skipped: it becomes a typed finding (``us_amendatory_unlowered``)
and the instruction is recorded with status ``unsupported``/``needs_review``.

Prime Directive (AGENTS.md §0/§1): no silent target hijacking. Unresolved targets
and unparsable payloads are preserved as typed findings, not guessed away.
"""

from __future__ import annotations

import calendar
import contextvars
import hashlib
import re
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from dataclasses import replace as _dc_replace
from datetime import date, datetime, timedelta
from enum import StrEnum
from functools import lru_cache
from typing import Any, Iterable, List, Literal, Mapping, assert_never

from lxml import etree as LET

from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    ScopePredicate,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.filter_result import (
    FilterResult,
    RejectedItem,
    enforce_group_atomicity,
    filter_result_from_parts,
)
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.branch_authority import COMMENCED_STATUS, PENDING_CONDITION_STATUS
from lawvm.core.provenance import (
    OperationSource,
    SourceAnchor,
    unique_byte_run_text_positions,
)
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.xml_parse import parse_corpus_xml

USLM_NS = "http://schemas.gpo.gov/xml/uslm"
_NS = {"u": USLM_NS}


def _parse_uslm_xml(data: bytes) -> ET.Element:
    """Parse Public Law USLM through the hardened XML waist.

    The amendatory recognizers intentionally retain the stdlib ElementTree
    surface, including its element-identity checks and ``ET.ParseError`` API.
    Projecting the hardened lxml tree into that local surface carries only
    source structure and text; it does not authorize an operation or
    reinterpret a clause.  Unresolved entity nodes are omitted just as the
    stdlib parser omits comments and processing instructions, so untrusted
    entity declarations can never enter the semantic text plane.
    """
    try:
        source_root = parse_corpus_xml(data)
    except LET.XMLSyntaxError as exc:
        # Preserve the historical public exception type while keeping the
        # source parser fail-loud and hardened at the XML boundary.
        raise ET.ParseError(str(exc)) from exc

    def project(node: LET._Element) -> ET.Element:
        projected = ET.Element(node.tag, dict(node.attrib))
        projected.text = node.text
        projected.tail = node.tail
        for child in node:
            # lxml represents comments, processing instructions, and unresolved
            # entity references with non-string tags; stdlib ElementTree's
            # default parser does not retain those nodes in the source tree.
            if isinstance(child.tag, str):
                projected.append(project(child))
        return projected

    return project(source_root)

# ---------------------------------------------------------------------------
# Witness rule ids (stable). Each lowered family carries its own id; the single
# finding id flags anything left unlowered.
# ---------------------------------------------------------------------------
RULE_STRIKE_INSERT = "us_amend_strike_insert"
# A source-owned compound whose typed members are one exact structural strike,
# optional terminal-punctuation replacement/redesignation, and a sibling node
# insertion.  The lowerer emits every member in source order and stamps one
# atomic group id; malformed or paragraph-level variants remain on the existing
# held-out residual lane.
RULE_STRIKE_INSERT_STRUCTURAL_COMPOUND = (
    "us_amend_strike_insert_structural_compound"
)
# A narrow strike/insert form whose OLD operand is quoted but whose NEW operand
# is an unquoted, bounded section reference (for example, ``striking
# “section 5338(i)” and inserting section 5338(f)``). The parser requires the
# quotedText OLD operand and the source-owned citation grammar before emitting a
# phrase patch; it is not a generic raw-text fallback. Source witness: PL 114-94
# §3012(a)(2)(A)(i).
RULE_STRIKE_INSERT_UNQUOTED_REFERENCE = "us_amend_strike_insert_unquoted_reference"
# A source-language variant quotes the OLD section-list phrase as ordinary
# prose while the NEW list is carried by one typed quotedText operand (PL
# 115-91 §1051(a)(20)(D)).  The parser below requires equal, duplicate-free
# cardinality on both bounded lists before emitting a phrase patch.
RULE_STRIKE_INSERT_UNQUOTED_SECTION_LIST = (
    "us_amend_strike_insert_unquoted_section_list"
)
# ``striking "X" after "Y" and inserting "Z"`` is a three-operand
# boundary replacement.  The context ``Y`` is part of the selector so a repeated
# ``X`` elsewhere in the target cannot be silently hijacked by the generic
# two-operand strike/insert lowering.
RULE_STRIKE_INSERT_CONTEXTUAL = "us_amend_strike_insert_contextual_anchor"
# ``striking "X" before/after "Y"`` is the pure-strike counterpart of the
# boundary replacement above.  The typed context remains in the selector and the
# replacement retains only ``Y``; a bare ``X`` selector would delete unrelated
# occurrences elsewhere in the resolved target (PL 118-31 §1716(b)(2)/(4)).
RULE_STRIKE_CONTEXTUAL = "us_amend_strike_contextual_anchor"
RULE_STRIKE = "us_amend_strike"
RULE_INSERT_AFTER = "us_amend_insert_after_anchor"
RULE_INSERT_BEFORE = "us_amend_insert_before_anchor"
# A compound source item may carry several typed punctuation insertions under
# one parent clause (for example, two comma-after anchors in one subclause).
# Keep the member family distinct from the generic two-quoted-operand swap: each
# direct source child owns one anchor, and the emitted members retain source
# order and atomic grouping.
RULE_COMPOUND_PUNCTUATION_INSERT = "us_amend_compound_punctuation_insert"
COMPOUND_PUNCTUATION_INSERT_FINDING_RULE_ID = (
    "us_amendatory_compound_punctuation_insert_unresolved"
)
# A narrow insert-after form whose source leaves the OLD anchor unquoted
# (``inserting after review the following “…”``).  The parser requires the
# lexical anchor and the quoted replacement to match the same source clause;
# this is not a generic raw-text fallback for arbitrary unquoted prose.
RULE_INSERT_AFTER_UNQUOTED_ANCHOR = "us_amend_insert_after_unquoted_anchor"
# A narrow insert-before form whose OLD anchor is the unquoted description in a
# statutory list item (``before the item relating to the Under Secretary ... the
# following new item``). The parser requires the complete item anchor and one
# matching quoted replacement; it is not a generic raw-text fallback.
RULE_INSERT_BEFORE_UNQUOTED_ITEM_ANCHOR = "us_amend_insert_before_unquoted_item_anchor"
# The inverse statutory-list form (``after the item relating to ... the
# following``) carries the inserted item in a typed quotedContent block. Keep
# it separate from the before-form because the enacted join direction and
# source witness differ.
RULE_INSERT_AFTER_UNQUOTED_ITEM_ANCHOR = "us_amend_insert_after_unquoted_item_anchor"
# The pure statutory-list strike form (``striking the item relating to X``)
# carries the old item as an unquoted source description.  Its parser proves a
# terminal item boundary and lowers only the exact item text plus punctuation;
# it never treats a bare ``item`` word or an editorial table row as a node.
RULE_STRIKE_UNQUOTED_ITEM_ANCHOR = "us_amend_strike_unquoted_item_anchor"
# In ``item relating to the X`` drafting, ``the`` is the relational determiner,
# not part of the codified list-item text.  Keep its removal explicit and
# provenance-bearing so a text patch cannot silently inherit the surface span.
RULE_ITEM_RELATING_DETERMINER_NORMALIZED = (
    "us_amend_item_relating_determiner_normalized"
)
# A statutory-list item may carry its old anchor in one typed quotedText while
# the new item is a childless quotedContent phrase (``after the item relating to
# “OLD” the following new item: <quotedContent>NEW</quotedContent>``).  Keep this
# source shape distinct from the unquoted-anchor lane so typed anchor ownership
# and the phrase-join direction remain explicit.
RULE_INSERT_AFTER_QUOTED_ITEM_ANCHOR = "us_amend_insert_after_quoted_item_anchor"
# A source-order phrase insert whose new text is the only typed quotedText
# operand and whose old anchor is a plain quoted source span (``inserting
# “NEW” after “OLD”``). The typed payload owns NEW; the bounded recognizer only
# routes the quoted-anchor spelling for exact-payload validation.
RULE_INSERT_AFTER_QUOTED_ANCHOR = "us_amend_insert_after_quoted_anchor"
# A phrase insertion whose anchor is one quotedText operand and whose inserted
# text is carried by a typed quotedContent block. The exact quoted anchor and
# payload are both required before replay authority is emitted.
RULE_INSERT_AFTER_QUOTED_CONTENT = "us_amend_insert_after_quoted_content"
# The inverse drafting order (``inserting before \"OLD\" the following``)
# carries the same typed anchor/payload proof but places the payload before the
# anchor. Keep a distinct witness so a source-shaped recovery remains
# auditable and strict consumers can reject it independently of the established
# after-form rule.
RULE_INSERT_BEFORE_QUOTED_CONTENT = "us_amend_insert_before_quoted_content"
RULE_ADD_AT_END = "us_amend_add_at_end"
RULE_ADD_AT_END_NEW_SECTIONS = "us_amend_add_at_end_new_sections"
RULE_AMEND_TO_READ = "us_amend_to_read"
# A malformed/converted source may reuse one instruction path for multiple
# typed operations (for example, two distinct payloads under the same section
# label).  The lowerer keeps the operations and adds a content-addressed witness
# suffix rather than letting one op identity overwrite another downstream.
OPERATION_ID_COLLISION_WITNESS_RULE_ID = "us_amend_operation_id_collision_witness"
# A narrow whole-node replacement form whose source chapeau says
# ``is amended as follows`` (without ``to read``) and whose typed
# ``quotedContent`` exposes exactly one structural child matching the resolved
# target.  The structural child is the proof; the surface phrase only routes
# into this recognizer.  Source witness: PL 114-329 §315(a).
RULE_AMEND_AS_FOLLOWS = "us_amend_as_follows"
# A Public Law amend-to-read payload may carry the Statutes-at-Large catchline
# (``SEC. 15. ...``) immediately before the opening quote of the enacted USC
# body.  The source chapeau's ``Section 15 of such Act`` witness proves that
# this catchline identifies the slip-law section, not text in the codified body;
# project it off the payload before the legal-operation waist and retain the
# proof as a named, strict-rejectable finding/provenance tag.
RULE_AMEND_TO_READ_SOURCE_CATCHLINE = "us_amend_to_read_source_catchline_projection"
# Some USLM chapeaux place a quoted Act title before the typed ``amend`` action
# (for example PL 116-94 §212(a)(3)(D)).  The ordinary action-prefix classifier
# stops at the first quote, so the source-owned ``amended to read`` phrase would
# otherwise be lost even though the typed action and quotedContent payload are
# present.  This tag records the narrow unquoted-source recovery; it never grants
# replay authority without the existing amend-to-read target/payload proof.
RULE_AMEND_TO_READ_QUOTED_TARGET_PREFIX = (
    "us_amend_to_read_quoted_target_prefix"
)
# A chapeau may name a paragraph by its Act-relative structural description
# (``Paragraph (1) ... of section 464z-3(h) ... is amended``) while the USC ref
# stops at the enclosing subsection.  When the quotedContent carrier exposes
# exactly that paragraph as a typed child, refine the target before lowering;
# the payload child and the unquoted chapeau are the proof, never a marker scan.
RULE_AMEND_TO_READ_TYPED_CHILD_SCOPE = (
    "us_amend_to_read_typed_child_scope"
)
# A flat USLM section may carry a plural paragraph replacement directly on its
# ``<content>`` (without an ``<amendingAction>`` child): ``Paragraphs (1) and
# (2) of section N ... are amended to read as follows``.  The section's own USC
# ref plus the one typed paragraph child per named label is the source proof;
# the bounded prose recognizer only routes this construction into the existing
# amend-to-read replacement family.
RULE_FLAT_SECTION_PARAGRAPH_AMEND_TO_READ = (
    "us_amend_flat_section_paragraphs_to_read"
)
# A technical amendment may replace the operative directory language of an
# earlier Public Law instead of amending the USC body directly.  The typed
# quotedContent payload below proves the exact codified target and replacement
# operations; the dry-run admission seam consumes the carrier only after it
# finds the exact earlier operation pair it supersedes.  It must never be
# lowered as an ordinary later strike/renumber wave, which would apply both the
# superseded and replacement directory language.
RULE_TECHNICAL_AMENDMENT_OVERRIDE = "us_amend_technical_amendment_override"
TECHNICAL_AMENDMENT_UNRESOLVED_FINDING_RULE_ID = (
    "us_amendatory_technical_amendment_override_unresolved"
)
# A source chapeau may identify a codified section by its Act-relative label
# (``Section 6 of such Act (50 U.S.C. 98e)``).  The mapping is evidence for a
# comparison-only codification projection; it never rewrites an inserted payload
# or grants replay authority to a citation rekey.
RULE_ACT_SECTION_REFERENCE_MAPPING = "us_amend_act_section_reference_mapping"
RULE_REPEAL = "us_amend_repeal"
# A bare "by striking section N" may lower to a whole-section REPEAL only
# when the title is supplied by a typed source scope and the resolved target
# exactly matches the named section. Unscoped/cross-title forms remain the
# existing section-number residual rather than guessing a chapter or sibling.
RULE_REPEAL_SECTION_NUMBER = "us_amend_repeal_section_number"
RULE_REDESIGNATE = "us_amend_redesignate"
RULE_STRIKE_UNIT = "us_amend_strike_structural_unit"
RULE_STRIKE_UNIT_LIST = "us_amend_strike_structural_unit_list"
# ``clauses (i) and (ii) of paragraph (1)(B)`` carries an explicit parent
# chain even when the resolved target is only the enclosing section.  The
# child list is lowered only after that singular parent path is proven.
RULE_STRIKE_UNIT_EXPLICIT_PARENT_CONTEXT = (
    "us_amend_strike_structural_unit_explicit_parent_context"
)
# A source may qualify a named structural strike with a positional tiebreaker
# (``striking the first paragraph (1)``).  LegalAddress carries the label but not
# the duplicate-label occurrence; lowering therefore keeps the typed operation
# and emits this witness so strict consumers can reject the unresolved position.
RULE_STRIKE_UNIT_ORDINAL_DROPPED = "us_amend_strike_structural_unit_ordinal_dropped"
# 'by striking paragraphs (1) through (6)' — a contiguous structural-unit RANGE
# strike. Each label in the half-open range [lo..hi] lowers to one REPEAL, the
# same shape as ``RULE_STRIKE_UNIT_LIST``, but the source specifies the members
# as a range rather than an enumeration. Numeric ranges (``1`` through ``6``)
# and single-letter alpha ranges (``i`` through ``k``) are enumerable from
# arithmetic alone; multi-char roman-numeral ranges (``i`` through ``iv``) are
# not, and are left for a more specific finding rather than guessed.
RULE_STRIKE_UNIT_RANGE = "us_amend_strike_structural_unit_range"
# ``striking paragraphs (1) through (4) and inserting the following new
# paragraphs`` replaces each named child, not the enclosing subsection.  The
# source-owned payload is split into one typed member per range label so the
# unmentioned lead-in and sibling nodes remain live.
RULE_STRIKE_INSERT_UNIT_RANGE = "us_amend_strike_insert_structural_unit_range"
STRIKE_INSERT_UNIT_RANGE_PAYLOAD_FINDING_RULE_ID = (
    "us_amendatory_strike_insert_structural_unit_range_payload_unresolved"
)
# A range may explicitly strike more members than the typed replacement block
# supplies; the omitted, explicitly struck members are source-owned REPEALs.
# Keep this distinct from the full range replacement lane so partial accounting
# is visible and cannot be mistaken for a complete payload proof.
RULE_STRIKE_INSERT_UNIT_RANGE_PARTIAL_PAYLOAD = (
    "us_amend_strike_insert_structural_unit_range_partial_payload"
)
# ``striking subsections (e), (f), and (g) and inserting the following new
# subsections`` is the non-contiguous/list counterpart of the range family.  The
# quoted block may continue with newly created siblings (``(h)``, ``(i)``), so
# the lowerer emits child REPLACEs for the struck labels and anchored INSERTs for
# the additional payload members.  It must never replace the enclosing section.
RULE_STRIKE_INSERT_UNIT_LIST = "us_amend_strike_insert_structural_unit_list"
STRIKE_INSERT_UNIT_LIST_PAYLOAD_FINDING_RULE_ID = (
    "us_amendatory_strike_insert_structural_unit_list_payload_unresolved"
)
# A source may strike a structural list and provide a replacement payload only
# for the first (or another explicitly named) member, while the remaining
# struck siblings are intentionally repealed.  This is distinct from the full
# list replacement family: the typed payload labels must be a source-ordered
# subset of the struck labels, with no new sibling payloads smuggled in.
RULE_STRIKE_INSERT_UNIT_LIST_PARTIAL_PAYLOAD = (
    "us_amend_strike_insert_structural_unit_list_partial_payload"
)
# A bounded historical-tolerance lane for the published ``though`` typo in a
# contiguous range connector (e.g. ``paragraphs (2) though (5)``). The typed
# REPEAL candidates remain visible, but the finding makes the normalization
# strict-rejectable and preserves the source pathology.
RULE_STRIKE_UNIT_RANGE_THOUGH = (
    "us_amend_strike_structural_unit_range_through_typo"
)
# A source head such as "the following sections of title 10 ... are amended"
# enumerates distinct section targets after the quoted operands.  The fan-out is
# conservative: only a numbered, consecutive ``(1) Section ... (2) Section ...``
# run is admitted, and each member is re-lowered with an explicit USC target.
RULE_FOLLOWING_SECTION_LIST = "us_amend_following_section_list"
# A relative "of such title" instruction may inherit a title from an explicit
# target in the same amendatory sibling group (PL 116-283 §501(c)(2) follows
# §501(c)(1)'s explicit 10 U.S.C. §525 target). The scope is admitted only when
# that sibling group proves exactly one title; conflicting titles stay unresolved.
RULE_RELATIVE_SIBLING_TITLE_SCOPE = "us_amend_relative_sibling_title_scope"
# A title-only converter href can accompany a source-owned relative section head
# (for example, ``Section 2481(a) of such title``).  The title href supplies only
# the inherited title; the relative prose still owns the exact section and child
# scope.  Keep this provenance distinct from sibling/chapeau title threading so
# a title-root target can never masquerade as the enacted section.
RULE_RELATIVE_CONTAINER_TITLE_SCOPE = "us_amend_relative_container_title_scope"
# Historical USLM prose sometimes uses the plural noun with one section operand
# ("Sections 138c of such title is repealed").  The canonical relative-target
# recognizer admits that exact one-label shape and carries this witness on the
# resulting operation; multi-section lists remain owned by list parsers.
RULE_RELATIVE_PLURAL_SECTION_TARGET = "us_amend_relative_plural_section_target"
# A plural ``in subsections (a)(2) and (c), by ...`` chapeau owns one
# operation per explicitly listed sub-unit.  The typed fan-out keeps a phrase
# patch inside each named node instead of applying the first section-wide match.
RULE_EXPLICIT_SUBUNIT_TARGET_LIST = "us_amend_explicit_subunit_target_list"
# A strike instruction whose leading clause is a lowerable ``striking <unit>``
# but whose trailing clause introduces a SECONDARY action family (``and by
# redesignating ...`` / ``and by inserting ...`` / etc.). Only the strike
# prefix lowers — the rest is held out as a typed finding so the held-out
# portion stays visible (§1.8 — no unsupported lane disappears). The cut only
# fires when the secondary verb is a *different* action family from the strike
# (insert/redesignate/add/renumber/designate/amend/substitute/transfer), so a
# genuine list strike (``striking paragraphs (a) and (b)``) is NOT cut.
RULE_STRIKE_COMPOUND_HELD_OUT = "us_amend_strike_compound_held_out"
# A compound ``striking ... and redesignating ...`` whose two typed clauses
# both lower safely.  The strike members are applied first, followed by the
# canonical redesignation pairs, preserving the enacted action order instead
# of silently dropping the secondary clause.
RULE_STRIKE_REDESIGNATE_COMPOUND = "us_amend_strike_redesignate_compound"
# A source-owned reverse compound: a subsection is redesignated first, then the
# newly named destination is patched (``redesignating subsection (d) as
# subsection (e), and in that subsection by striking ... and inserting ...``).
# The typed pair and the typed quoted operands must agree before the RENUMBER and
# destination TEXT_PATCH are admitted as one atomic group.
RULE_REDESIGNATE_STRIKE_INSERT_COMPOUND = (
    "us_amend_redesignate_strike_insert_compound"
)
RULE_STRIKE_UNIT_MIXED_RANGE_LIST = "us_amend_strike_structural_unit_mixed_range_list"
RULE_REDESIGNATE_RANGE = "us_amend_redesignate_range"
# A source-published ``though`` typo in a contiguous redesignation range is
# admitted only through this named historical-tolerance lane. The operation
# remains source-witnessed, while the finding preserves the pathology for strict
# consumers. Source witness: PL 114-94 §24332(3).
RULE_REDESIGNATE_RANGE_THOUGH = "us_amend_redesignate_range_through_typo"
# A source-published comma between the destination label and the ``through``
# connector is a bounded punctuation pathology, not a new operand. Preserve it
# as a strict-rejectable witness while keeping the typed range mapping intact.
# Source witness: PL 114-328 §922(c)(2)(A).
RULE_REDESIGNATE_RANGE_COMMA = "us_amend_redesignate_range_comma_connector"
# A source lineage annotation may omit the comma before added by. The source
# shape is: paragraph (7) added by section ... of Public Law ... as paragraph
# (8). Keep this exact bounded normalization visible to the operation trace.
RULE_REDESIGNATE_BARE_ADDED_BY = "us_amend_redesignate_bare_added_by_lineage"
RULE_REDESIGNATE_PAIRS = "us_amend_redesignate_pairs"
# ``redesignating paragraphs (3) through (5), (8), and (9) as paragraphs
# (4) through (6), (11), and (12), respectively`` — a single source-order
# mapping whose two operand lists mix contiguous ranges with explicit labels.
# The typed parser expands only bounded numeric/single-letter ranges and refuses
# mismatched or duplicate lists rather than widening a sibling scope.
RULE_REDESIGNATE_MIXED_LIST = "us_amend_redesignate_mixed_list"
# 'redesignating the sections as described in the table' — the section-to-section
# mappings are NOT named in the enactment prose but in a sibling <xhtml:table>
# element inside the parent subsection. One RENUMBER per table row's
# (before, after) section columns. Source witness: PL 115-282 §103(b) — the
# Title-14 sections 1-5 (and 652) are redesignated to 101-106 in one compound
# instruction. Without the table parse, the whole family (17 instructions across
# the same PL) was held out as `UNLOWERED_FINDING_RULE_ID`.
RULE_REDESIGNATE_TABLE = "us_amend_redesignate_table"
# 'redesignating the second/third paragraph (X) as paragraph (Y)' — LawVM's
# ``LegalAddress`` cannot encode duplicate-label instance selection positionally
# ("the second paragraph (6)"), so the ordinal tiebreaker is dropped for
# matching and a witness finding is emitted (§1.1). Strict-mode rejectable.
RULE_REDESIGNATE_ORDINAL_DROPPED = "us_amend_redesignate_ordinal_dropped"
UNDESIGNATED_PARAGRAPH_OCCURRENCE_PROVENANCE = (
    "undesignated_paragraph_occurrence"
)
# A source phrase such as ``the second place it appears`` is a typed occurrence
# selector for the quoted anchor.  The selector's integer is not enough on its
# own (the legacy materializer treats every non-negative value as first), so
# this witness travels with the operation into the dry-run dispatch.
RULE_EXPLICIT_TEXT_OCCURRENCE = "us_amend_text_replace_explicit_occurrence"
EXPLICIT_TEXT_OCCURRENCE_PROVENANCE = RULE_EXPLICIT_TEXT_OCCURRENCE
HEADING_BODY_DUPLICATE_ANCHOR_OCCURRENCE_PROVENANCE = (
    "heading_body_duplicate_anchor_occurrence"
)
# A definition amendment may quote a short phrase that occurs both in the
# defined-term label and in the definition body.  When the typed source
# chapeau names a ``Definitions.—Section N(P)`` target, the phrase edit owns the
# body occurrence; keeping that choice on the selector prevents replay from
# rediscovering the distinction from raw amendment prose.
RULE_DEFINITION_BODY_ANCHOR_OCCURRENCE = (
    "us_amend_definition_body_anchor_occurrence"
)
DEFINITION_BODY_ANCHOR_OCCURRENCE_PROVENANCE = RULE_DEFINITION_BODY_ANCHOR_OCCURRENCE
_DEFINITION_HEADING_RE = compile_classifier_regex(
    r"^definitions[ .\u2014\u2013-]{0,6}$",
    re.IGNORECASE,
    classifier_id="us_amendatory.definition_heading",
)
# A paragraph-level phrase insertion without a heading qualifier addresses the
# paragraph body when the same anchor is also present in that paragraph's
# heading.  The source grammar owns this distinction: an explicit ``in the
# paragraph heading`` clause remains the heading occurrence (the default 0),
# while the unqualified sibling is carried as a typed body-occurrence witness.
RULE_PARAGRAPH_BODY_ANCHOR_OCCURRENCE = (
    "us_amend_paragraph_body_anchor_occurrence"
)
PARAGRAPH_BODY_ANCHOR_OCCURRENCE_PROVENANCE = RULE_PARAGRAPH_BODY_ANCHOR_OCCURRENCE
# 'redesignating clauses (i) and (ii) and subclauses (I) and (II) as subclauses
# (I) and (II) and items (aa) and (bb), respectively' — a compound of two paired
# relabel groups whose source/destination kinds cycle within a single
# instruction (e.g. clauses→subclauses AND subclauses→items in parallel). One
# RENUMBER per pair, zipped by source position.
RULE_REDESIGNATE_MULTI_KIND_PAIRS = "us_amend_redesignate_multi_kind_pairs"
# 'redesignating paragraphs (3) through (7) as subparagraphs (A) through (D),
# respectively' — a cross-kind range mapping digit labels to single-letter alpha
# labels (paragraphs → subparagraphs); the digit maps to its alphabet position
# (1→A, 2→B, ...).
RULE_REDESIGNATE_RANGE_CROSS_KIND = "us_amend_redesignate_range_cross_kind"
# A compound instruction whose first clause is a lowerable ``redesignating`` and
# whose subsequent clause is a different action (``and by inserting`` /
# ``and by transferring`` / etc.) — only the redesignate prefix lowers; the
# rest is held out as a typed finding so the held-out portion stays visible
# (§1.8 — no unsupported lane disappears).
RULE_REDESIGNATE_COMPOUND_HELD_OUT = "us_amend_redesignate_compound_held_out"
# A redesignation may append an explicit sibling-ordering directive (for
# example, ``and moving those redesignated subsections so as to appear in
# alphabetical order``).  The typed RENUMBER parser owns the label migration,
# but LegalOperation has no sibling-slot/order carrier, so the ordering tail is
# held out as a named, strict-rejectable finding instead of being silently
# discarded. Source witness: PL 114-95 §1009(2).
RULE_REDESIGNATE_ORDERING_HELD_OUT = "us_amend_redesignate_ordering_held_out"
# A narrow source-owned compound whose vacated label is immediately reinserted
# as a new sibling (redesignating subsection (b) as subsection (c) and
# inserting after subsection (a) the following new subsection (b)).  The
# recognizer emits the RENUMBER and INSERT as one typed atomic group; generic
# compound redesignate forms remain on the held-out lane above.
RULE_REDESIGNATE_INSERT_COMPOUND = "us_amend_redesignate_insert_compound"
# A source-owned insert-first compound: insert a new structural child, then
# redesignate named sibling children inside the same parenthetical chapeau.
# The two lanes are emitted as one atomic operation group only after both the
# typed payload/anchor and the typed redesignation list prove the same parent.
RULE_INSERT_REDESIGNATE_COMPOUND = "us_amend_insert_redesignate_compound"
# 'redesignating clauses (i) through (iv) as clauses (ii) through (v)' — a
# contiguous range whose endpoints are roman-numeral labels. Mapping a roman
# range to its member-by-member relabel requires enumerating the roman numerals
# in [lo, hi]; the lowerer owns a bounded roman numeral enumerator (1..20, the
# form clauses/subclauses actually use) rather than guessing.
RULE_REDESIGNATE_RANGE_ROMAN = "us_amend_redesignate_range_roman"
# An explicit ``of/in <kind> (label)`` operand scope is part of the legal
# address when the resolved target names only the enclosing section.  The
# contextual parser below admits exactly one such parent and records this
# witness on each emitted RENUMBER; plural/cross-product parents stay residual.
RULE_REDESIGNATE_EXPLICIT_PARENT_CONTEXT = "us_amend_redesignate_explicit_parent_context"
# Parenthetical ``(relating to ...)`` descriptors disambiguate named source
# members but do not change their legal labels.  The normalizer is exact and
# bounded; unrelated parentheticals remain part of the residual.
RULE_REDESIGNATE_OPERAND_DESCRIPTOR = "us_amend_redesignate_operand_descriptor"
# A compound redesignation chain contains two independently paired relabels in
# one instruction: the first relabel establishes a new parent and the second
# relabel acts on children of that newly named parent (for example, clauses
# (i)/(ii) -> subparagraphs (A)/(B), then subclauses (I)/(II) of subparagraph
# (A) -> clauses (i)/(ii)).  The parser emits one RENUMBER per explicit pair and
# refuses the chain unless the singular ``such <kind> (label)`` parent agrees
# with the first destination.
RULE_REDESIGNATE_COMPOUND_CHAIN = "us_amend_redesignate_compound_chain"
# A nested compound whose first operand names a two-level source with one noun
# (``subsection (b)(1) as subsection (a)``), followed by a child relabel under
# the newly named destination (``subparagraphs (A) and (B) of that subsection
# as paragraphs (1) and (2)``).  This is distinct from the ordinary paired-list
# chain because the first source label's inner level is proved by the resolved
# target address, not guessed from the label spelling.  Source witness:
# PL 110-406 §7, Section 104 of title 11.
RULE_REDESIGNATE_NESTED_COMPOUND = "us_amend_redesignate_nested_compound"
# A paired-parent list such as ``clauses (i) and (ii) of paragraphs (1) and
# (2) (as so redesignated)`` is admitted only when the child, parent, and
# destination lists have equal cardinality.  The explicit parenthetical is the
# source witness that the parent list is pairwise, not a cross-product.
RULE_REDESIGNATE_PAIRED_PARENT_CONTEXT = "us_amend_redesignate_paired_parent_context"
# ``subclauses (I) and (II) of each of subparagraphs (A) and (C)`` is an
# explicit cross-product: the child/destination pairs apply independently
# under every named parent.  The ``each of`` wording is the authority for the
# expansion; a plural parent without it remains residual.
RULE_REDESIGNATE_EACH_PARENT_CONTEXT = "us_amend_redesignate_each_parent_context"
# 'redesignating section 311 as section 312' — a single section-level renumber.
# Section labels are bare numerals (no parentheses), unlike
# subsection/paragraph/... labels which carry parens. Source witness: PL 108-177
# §302 "(A) by redesignating section 311 as section 312; and" and similar forms
# across PL 109-233, PL 110-181, PL 111-203.
RULE_REDESIGNATE_SECTION = "us_amend_redesignate_section"
# 'redesignating such subsection as subsection (b)' — the source unit is named
# by ``such <kind>`` (the just-discussed unit in the preceding clause), so the
# from-address is the resolved target itself and the to-address is the new
# (kind, label). ``as so redesignated`` / ``(as amended by this paragraph)``
# modifiers are stripped before matching.
RULE_REDESIGNATE_SUCH = "us_amend_redesignate_such"
# 'redesignating chapter 107 as chapter 106A' — a chapter-level renumber.
# Source witness: PL 108-375 §1074 "(1) by redesignating chapter 107 as chapter
# 106A; and". Bare numerals, parent is the title.
RULE_REDESIGNATE_CHAPTER = "us_amend_redesignate_chapter"
# 'redesignating subchapter II as subchapter III' — a subchapter-level renumber.
# The source target must resolve to the containing chapter; a bare subchapter
# label is not enough authority to append a child below an arbitrary section or
# title. Source witness: PL 116-283 §8215(c)(1).
RULE_REDESIGNATE_SUBCHAPTER = "us_amend_redesignate_subchapter"
RULE_INSERT_NODE_AFTER = "us_amend_insert_node_after_unit"
# ``inserting after such subparagraph (X) the following new subparagraph``
# carries an explicit inherited anchor label, but the ``such`` source qualifier
# is outside the ordinary node-anchor grammar. Keep this recovery distinct so
# the qualifier and its typed sibling proof remain auditable.
# Source witness: PL 114-42 §2(4), 42 U.S.C. §1395cc(a)(1)(X).
RULE_INSERT_NODE_AFTER_SUCH = "us_amend_insert_node_after_such"
# ``inserting after section N a new section M consisting of`` carries the
# predecessor and created section labels in the chapeau, while the typed
# quotedContent section child carries the enacted body.  Keep this distinct
# from the ``the following`` node-insert lane so the construction's explicit
# ``consisting of`` identity proof remains auditable.
RULE_INSERT_NODE_AFTER_CONSISTING = "us_amend_insert_node_after_consisting"
# ``a new section N consisting of ... a text consisting of the text of
# subsections (a) through (f) of section M ... (Public Law X-Y)`` is a
# codification splice.  The enacted body lives in the cited underlying Act,
# not in the amending Public Law's quoted payload.  Keep the source-to-source
# body join explicit and strict-rejectable; a catchline-only candidate is not a
# faithful section insert.
RULE_CODIFICATION_TEXT_FROM_UNDERLYING_ACT = (
    "us_amend_codification_text_from_underlying_act"
)
CODIFICATION_TEXT_FROM_UNDERLYING_ACT_UNAVAILABLE_FINDING_RULE_ID = (
    "us_amendatory_codification_body_source_unavailable"
)
# A whole-title chapeau (``Title N, United States Code``) can own a typed
# section-sibling insertion when the enacted clause names its predecessor
# explicitly (``inserting after section M the following new section``).  The
# title-only address is placement scope, not a title-root mutation; the
# node-anchor parser below supplies the concrete predecessor and payload
# catchline before an INSERT crosses the legal-state waist.
RULE_TARGET_TITLE_SCOPE_INSERT_NODE_AFTER = (
    "us_amend_target_title_scope_insert_node_after"
)
# ``inserting at the end of clause (iii) the following new sentence`` is a
# typed child append. Keep it distinct from the generic add-at-end family so
# the source action (INSERT) and the explicit child anchor remain auditable.
RULE_INSERT_AT_END_SUBUNIT = "us_amend_insert_at_end_subunit"
# ``inserting at the end the following new subparagraph`` names the host only;
# the typed quotedContent child supplies the newly-created sub-unit identity.
# Keep this distinct from the explicit-child form above: the source does not
# authorize us to invent a child address from a label or from a live-tree scan.
# Source witness: PL 114-10 §516(a), 42 U.S.C. §1395y(b)(5).
RULE_INSERT_AT_END_NEW_SUBUNIT = "us_amend_insert_at_end_new_subunit"
# A structural node insert whose typed payload opens with the new sibling's
# label. The anchor names the predecessor; this rule records the additional
# target identity carried by the payload so the op cannot fall back to the host
# section and collide with another same-section insert.
RULE_INSERT_NODE_EXPLICIT_SUBUNIT_SCOPE = (
    "us_amend_insert_node_explicit_subunit_scope"
)
# 'inserting before section (N) / paragraph (N) the following: <block>' — the
# mirror of RULE_INSERT_NODE_AFTER for the BEFORE direction. The op shape is the
# same structural INSERT (anchor + payload + new-section target); the rule id
# keeps the directional intent visible in the audit trail. The dry-run's
# section-text materializer honors the direction for sub-section anchors, while
# higher planes retain the same explicit anchor for chapter/full-tree ordering.
RULE_INSERT_NODE_BEFORE = "us_amend_insert_node_before_unit"
# A source-order prefix variant: ``before subsection (b), as redesignated by
# paragraph (2), by inserting the following``.  The ordinary node recognizer
# owns ``inserting before ... the following``; keep this spelling separate so
# the source-order normalization remains auditable and strict-rejectable.
# Source witness: PL 114-255 §6004(c)(3), 42 U.S.C. §290aa–4.
RULE_INSERT_NODE_BEFORE_PREFIX = "us_amend_insert_node_before_prefix"
# 'inserting after the table of sections the following new section(s)' — the
# table is an editorial chapter aggregate, but the quoted payload carries an
# explicit section catchline. Keep the chapter as an evidence anchor while
# addressing the newly created section by that typed catchline.
RULE_INSERT_AFTER_TABLE_OF_SECTIONS = "us_amend_insert_after_table_of_sections"
# ``inserting after the heading the following new subsection`` is a structural
# splice at the start of an existing section body.  The heading is outside the
# section-text surface, so the typed section target remains the mutation boundary
# and the payload's leading subsection marker owns the newly created sibling.
RULE_INSERT_AFTER_SECTION_HEADING = "us_amend_insert_after_section_heading"
# USLM may serialize a structured quoted subsection with one opening smart quote
# on every child ``<num>`` marker (``information:“(A)`` / ``. “(B)``).  Those marks
# are transport wrappers, not enacted quotation characters.  Normalize only this
# proven structural-marker shape at extraction, before the operation crosses the
# typed payload waist; replay never rescans raw source text for it.
RULE_NORMALIZE_STRUCTURAL_QUOTE_MARKERS = (
    "us_amend_normalize_structural_quote_markers"
)
STRUCTURAL_QUOTE_MARKER_NORMALIZATION_FINDING_RULE_ID = (
    "us_amendatory_structural_quote_marker_normalized"
)
# ``inserting after the heading for subchapter III the following new section``
# uses a typed container anchor while the payload's section catchline owns the
# created section identity.  Keep this separate from the editorial table-of-
# sections family: a statutory container heading is a legal placement anchor.
RULE_INSERT_AFTER_CONTAINER_HEADING = "us_amend_insert_after_container_heading"
# A nested paragraph/subsection placement phrase can still create a distinct
# sibling section when the typed payload carries exactly one explicit catchline.
# The recovery keeps the host section as the placement anchor and is strict-
# rejectable through the finding emitted alongside the accepted candidate.
RULE_INSERT_NESTED_SECTION_AFTER_HOST = "us_amend_insert_nested_section_after_host"
# 'inserting a comma/semicolon/period/em dash/closing parenthesis after "X"' —
# a phrase-swap whose INSERTED operand is given as a punctuation WORD, not a
# quoted literal. The anchor is the quoted text; the replacement is the anchor
# with the punctuation char joined before/after it. Lowered to a TEXT_REPLACE
# targeting the quoted anchor (first occurrence unless "each place" applies).
RULE_INSERT_PUNCT_WORD_ANCHOR = "us_amend_insert_punct_word_anchor"
# Terminal punctuation edits where the struck anchor is described positionally:
# "striking the period at the end and inserting '; and'" / "inserting 'X' before
# the period at the end".  These are common list-conjunction amendments; they are
# lowered to a last-occurrence text_replace targeted at the target node rather than
# a first-occurrence string replace that could hit mid-text punctuation.
RULE_STRIKE_INSERT_END_PUNCT = "us_amend_strike_insert_end_punctuation"
RULE_INSERT_END_PUNCT = "us_amend_insert_end_punctuation"
# Source-order terminal punctuation variant: ``inserting at the end before the
# period the following: <quotedText>``.  Keep it distinct from the ordinary
# ``inserting before the period ...`` family so the inverted source order is
# explicit in the evidence ledger. Source witness: PL 114-92 §1105(c)(1).
RULE_INSERT_END_PUNCT_PREFIX = "us_amend_insert_end_punctuation_prefix"
# Source-order terminal punctuation variant whose operand is a typed
# ``quotedContent`` block: ``inserting before the semicolon at the end the
# following: ...``.  Keep this separate from the inline ``quotedText`` lane so
# nested structural markers cannot be admitted as a raw phrase operand.
RULE_INSERT_END_PUNCT_STRUCTURAL = "us_amend_insert_end_punctuation_structural"
# ``adding`` or ``inserting a period/semicolon/comma/colon at the end`` is a
# typed terminal append, not a structural child insertion.  The USLM corpus
# uses both verbs for this same punctuation-word construction (for example,
# PL 116-92 §1731(a)(34) says ``inserting a semicolon at the end``). Keep the
# source punctuation word and the explicit TEXT_END selector in the operation
# so replay does not have to infer an anchor from rendered text.
RULE_ADD_AT_END_PUNCT = "us_amend_add_at_end_punctuation"
# Pure quoted strike whose location is positional: "striking 'and' at the end".
# The quoted token is deleted from the target node's rightmost occurrence, not
# the first matching word in the node body.
RULE_STRIKE_QUOTED_AT_END = "us_amend_strike_quoted_at_end"
# A pure quoted strike whose source names the terminal child explicitly
# (``striking "and" at the end of paragraph (4)``).  The child scope is part of
# the source proof; it must not degrade to a last-occurrence delete on the
# enclosing subsection, where an unrelated ``and`` can be removed.
RULE_STRIKE_QUOTED_AT_END_SUBUNIT = "us_amend_strike_quoted_at_end_subunit"
# "striking '<old>' and inserting a semicolon/comma/period" — the insertion is
# given as a punctuation word, not a quoted literal.  Lowered to a last-occurrence
# text_replace of the old quoted text with the punctuation character.
RULE_STRIKE_INSERT_PUNCT_WORD = "us_amend_strike_insert_punctuation_word"
# "striking the comma that immediately follows another comma" — a duplicate
# punctuation typo correction. The recognizer requires the same punctuation word
# on both sides and the lowerer replaces exactly ``",,"`` (or the analogous
# repeated mark) with one mark inside the resolved target node.
RULE_STRIKE_DUPLICATE_PUNCT = "us_amend_strike_duplicate_punctuation"
# "striking the second period at the end" — a source-owned duplicate-period
# correction. The terminal selector removes exactly the rightmost ``..`` pair
# inside the resolved target node, preserving the first period.
RULE_STRIKE_SECOND_PERIOD_AT_END = "us_amend_strike_second_period_at_end"
# "striking the period after the dash" — the U.S. Code em-dash/full-stop pair
# is a precise text anchor, so the lowerer replaces ``—.`` with ``—`` in the
# resolved target node.
RULE_STRIKE_PUNCT_AFTER_DASH = "us_amend_strike_punct_after_dash"
# "striking the comma after 'X'" — the struck punctuation is described relative
# to a typed quoted anchor, so the patch matches ``X,`` and preserves ``X``.
RULE_STRIKE_PUNCT_AFTER_QUOTED = "us_amend_strike_punct_after_quoted"
# "striking the colon after 'X' and inserting a period" — the struck punctuation
# is described as a word relative to a quoted anchor, rather than as a quoted old
# operand or a terminal-position anchor.  The typed patch matches ``X:`` and
# replaces it with ``X.`` (or the corresponding punctuation pair).
RULE_STRIKE_PUNCT_WORD_ANCHOR = "us_amend_strike_punct_word_anchor"
# An open-ended tail strike combined with an insertion: "striking 'X' and all that
# follows and inserting 'Y'".  In the ordinary order the quoted match text is
# the start of the deletion; the inverted source order ("striking all that
# follows 'X' and inserting 'Y'") carries X into the replacement because the
# words "all that follows" exclude the anchor itself.
RULE_STRIKE_INSERT_TAIL = "us_amend_strike_insert_tail"
# A bounded spelling of the open-ended tail family: the source names the
# target subsection's own endpoint (``through the end of the subsection``) and
# carries the replacement in one typed quotedContent payload.  It is admitted
# only for an exact subsection target; a child target cannot widen to its host
# subsection merely because the prose names that endpoint.
RULE_STRIKE_INSERT_TAIL_SUBSECTION_END_PAYLOAD = (
    "us_amend_strike_insert_tail_subsection_end_payload"
)
# Same source-bounded endpoint with a plain quoted NEW operand rather than a
# structural ``quotedContent`` block.  Keep the witness separate so payload and
# quote channels remain auditable and cannot silently substitute for one another.
RULE_STRIKE_INSERT_TAIL_SUBSECTION_END_QUOTED = (
    "us_amend_strike_insert_tail_subsection_end_quoted"
)
# Open-ended tail variant whose replacement is a source-owned punctuation word
# (``striking “X” and all that follows and inserting a period``).  Keep this
# distinct from the ordinary quoted-replacement tail so the punctuation-word
# parse and its replay witness remain visible in the operation ledger.
RULE_STRIKE_INSERT_TAIL_PUNCT_WORD = (
    "us_amend_strike_insert_tail_punctuation_word"
)
# A BOUNDED tail strike: "striking 'OLD' and all that follows through 'END' and
# inserting 'NEW'". The first quoted text is the LEFT anchor; the second quoted
# text is the RIGHT bound (inclusive). The materializer deletes [OLD..END] then
# inserts NEW. Unlike RULE_STRIKE_INSERT_TAIL, the deletion stops at END instead
# of running to the end of the node, so the inventoried right-side text after END
# survives. Pure-strike form ("striking 'OLD' and all that follows through 'END'.")
# lowers to the same shape with replacement="".
RULE_STRIKE_INSERT_THROUGH_TAIL = "us_amend_strike_insert_through_tail"
# A published through-tail endpoint may repeat the fixed drafting phrase
# ``for the`` (PL 118-159 §806(b)(3)(B): ``for the for the engineering ...``).
# This is a source-owned historical-tolerance lane, not a generic text repair:
# the canonical operand parser proves exactly one adjacent duplicate, carries a
# strict-rejectable finding, and leaves all other endpoint wording untouched.
RULE_STRIKE_INSERT_THROUGH_TAIL_DUPLICATE_FOR_THE = (
    "us_amend_strike_insert_through_tail_duplicate_for_the"
)
# Bounded through-tail variant whose replacement is a typed ``quotedContent``
# block rather than a third ``quotedText`` operand. Both old/end anchors remain
# explicit, so the payload does not widen the deletion boundary.
RULE_STRIKE_INSERT_THROUGH_TAIL_PAYLOAD = (
    "us_amend_strike_insert_through_tail_payload"
)
# Bounded tail strike whose right edge is the source-named terminal punctuation
# (``... through the period at the end and inserting ...``).  The endpoint is
# typed as a terminal punctuation selector; it is not an open-ended tail cut.
RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT = (
    "us_amend_strike_insert_through_tail_end_punctuation"
)
# A structurally bounded tail strike whose right boundary is the typed end of a
# named child (``... through the end of paragraph (1) ... inserting ...``). The
# source-owned quotedContent tree must expose that child as the first member of
# a one-child payload or a contiguous numeric replacement prefix; this is
# distinct from the open-ended tail and from a quoted-text through-tail bound.
RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END = (
    "us_amend_strike_insert_through_structural_end"
)
# A structural-end payload may carry a contiguous replacement prefix that starts
# at the named endpoint and continues through additional direct paragraphs.  The
# source witness is PL 116-31 §2(1)(A): its paragraph (1) replacement also carries
# the newly introduced paragraph (2), while a following typed patch renumbers the
# preserved old paragraph (2) to paragraph (3).  Keep this provenance explicit so
# the dry-run index can defer child-level indexing during the transient duplicate
# label state rather than silently overwriting a sibling address.
RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END_MULTI_CHILD = (
    "us_amend_strike_insert_through_structural_end_multi_child"
)

UNLOWERED_FINDING_RULE_ID = "us_amendatory_unlowered"
TARGET_UNRESOLVED_FINDING_RULE_ID = "us_amendatory_target_unresolved"
# A named Act citation whose own Table III row is missing/uncodified is a typed
# target holdout.  It must not fall through to the amending Public Law's
# section→USC classification row, which can point at a different codified body
# (or a nearby editorial section) and would silently hijack the Act-note target.
NAMED_ACT_TARGET_UNRESOLVED_FINDING_RULE_ID = (
    "us_amendatory_named_act_target_unresolved"
)
# A named Act -> Table III row proves the Act section's codified section root,
# but it does not prove a separately stated child operand (for example,
# ``Section 351 of ... is amended by striking subsection (b)``).  Keep that
# boundary distinct from an unmapped Act target: the concrete repair is to add
# an exact Act-section/subunit crosswalk or a source-owned codification witness,
# never to let the amending Public Law's Table III row authorize the child.
NAMED_ACT_SUBUNIT_SCOPE_UNPROVEN_FINDING_RULE_ID = (
    "us_amendatory_named_act_subunit_scope_unproven"
)
NON_TITLE_TARGET_RULE_ID = "us_amendatory_target_non_us_code"
# A strike-and-insert that also splices a whole new structural node is a positional
# compound (multiple end-of-paragraph conjunction edits + a block add) that a single
# 2-operand text_replace cannot faithfully represent; held out as a typed residual.
COMPOUND_STRIKE_INSERT_FINDING_RULE_ID = "us_amendatory_compound_strike_insert_node"
# A contextual strike/insert surface matched, but its typed quoted operands did not
# line up with the source grammar.  Keep the instruction visible rather than
# falling through to the generic two-operand branch (§1.11 / §1.12).
CONTEXTUAL_STRIKE_INSERT_UNPARSED_FINDING_RULE_ID = (
    "us_amendatory_contextual_strike_insert_unparsed"
)
# A pure contextual strike matched the bounded surface grammar, but its two
# quoted operands did not match extraction-owned source operands.  Keep the
# candidate visible and strict-rejectable rather than letting the generic strike
# lane delete the first/every occurrence of the struck token.
CONTEXTUAL_STRIKE_UNPARSED_FINDING_RULE_ID = (
    "us_amendatory_contextual_strike_unparsed"
)
# A quoted terminal strike named a structural child, but the typed quote/target
# operands did not line up.  Keep the source instruction visible and strict-
# rejectable rather than falling through to the enclosing-node last occurrence.
STRIKE_QUOTED_AT_END_SUBUNIT_UNPARSED_FINDING_RULE_ID = (
    "us_amendatory_strike_quoted_at_end_subunit_unparsed"
)
# Witness on a member op that carries the purpose-built atomic ``group_id`` for a
# US compound instruction that lowers to >1 member op (a node-restructure
# "striking <unit> and inserting the following new <unit>s: <block>", or a
# list/range strike). The group is an ATOMIC legal act (Fable UNIVERSAL_ALGEBRA
# §5.5 / §7 delta #7): all members apply together or none do. This is a NEW,
# purpose-built group id — it is NOT a reused provenance stamp — so the shared
# ``enforce_group_atomicity`` kernel transform can adjudicate the members as one
# unit at the replay/dry-run seam.
RULE_COMPOUND_GROUP_ATOMIC = "us_amend_compound_group_atomic"


def _us_compound_group_id(instruction_id: str) -> str:
    """Mint the purpose-built atomic ``group_id`` for one compound instruction.

    A group id names an ATOMIC compound legal act: every member op of ONE
    amendatory instruction that lowers to more than one op shares this id so the
    :func:`lawvm.core.filter_result.enforce_group_atomicity` kernel transform can
    reject the WHOLE group when any single member cannot land (no half-applied
    compound instruction). Deliberately derived from the (unique) instruction id
    and prefixed ``us_compound_`` so it is a fresh key, never colliding with any
    existing provenance tag or effect-id stamp.
    """

    return f"us_compound_{instruction_id}"


def _lower_atomic_group(
    instruction_id: str,
    *,
    accepted_members: tuple[LegalOperation, ...],
    rejected_members: tuple[tuple[LegalOperation, str], ...] = (),
) -> tuple[LegalOperation, ...] | None:
    """Adjudicate a compound instruction's member ops via the kernel atomicity rule.

    Every member op of ONE compound instruction shares the purpose-built
    ``group_id`` :func:`_us_compound_group_id`. This routes them through the shared
    :func:`lawvm.core.filter_result.enforce_group_atomicity` transform (Fable
    UNIVERSAL_ALGEBRA §5.5 / §7 delta #7): the members are an ATOMIC legal act, so
    if ANY member is rejected (a member that could not be built/lowered) the WHOLE
    group is rejected — no half-applied compound instruction.

    Members are staged into a :class:`FilterResult` whose accepted lane holds the
    ops that lowered and whose rejected lane holds the ones that did not; the
    kernel then flips the accepted members to rejected iff the group has any
    failing member. Returns the accepted member ops (in source order) with the
    shared ``group_id`` stamped when the whole group survives, or ``None`` when the
    group collapsed (the caller keeps the typed hold finding). The ``group_id`` is
    stamped BEFORE the transform so the accepted lane already carries the atomic
    unit key the kernel keys on.
    """

    group_id = _us_compound_group_id(instruction_id)
    staged_accepted = tuple(
        _with_group_id(member, group_id) for member in accepted_members
    )
    staged_rejected = tuple(
        RejectedItem(item=_with_group_id(member, group_id), reason=reason)
        for member, reason in rejected_members
    )
    staged: FilterResult[LegalOperation] = filter_result_from_parts(
        accepted_items=staged_accepted,
        rejected_items=staged_rejected,
    )
    adjudicated = enforce_group_atomicity(
        staged,
        group_id_of=lambda op: op.group_id,
        member_label=lambda op: op.witness_rule_id or op.op_id,
    )
    if not adjudicated.accepted_items:
        # A failing member rejected the whole group — hold it (no half-apply).
        return None
    return tuple(adjudicated.accepted_items)


def _with_group_id(op: LegalOperation, group_id: str) -> LegalOperation:
    """Return ``op`` carrying ``group_id`` (LegalOperation is frozen)."""

    if op.group_id == group_id:
        return op
    return _dc_replace(op, group_id=group_id)


# An "add at the end the following: <block>" whose block opens with a NEW section /
# chapter head ("§ 2328. …", "CHAPTER 37—…") is a whole-new-section CREATE, not an
# append to the inherited section's body. It does not materialize from any before-
# node (the section/chapter does not yet exist), so forcing it onto the inherited
# section corrupts that sibling's text. Held out as a typed residual (an honest
# new-section insert), never appended to the wrong before-node.
NEW_SECTION_INSERT_FINDING_RULE_ID = "us_amendatory_new_section_insert"
# Structural-strike forms that cannot be represented as section-text operations yet.
# Emitting a named finding keeps the uncertainty visible rather than hiding it in
# the generic unlowered bucket.
SENTENCE_STRIKE_FINDING_RULE_ID = "us_amendatory_sentence_strike_not_section_representable"
# A ``flush sentence`` is an unlabeled continuation in the USLM source tree.
# The current operation waist can splice a typed child or patch an exact text
# anchor, but it cannot prove the identity/boundary of a new or struck flush
# continuation from the drafting descriptor alone. Keep the source-owned shape
# visible instead of widening a child-level target or erasing a sibling.
FLUSH_SENTENCE_FINDING_RULE_ID = (
    "us_amendatory_flush_sentence_not_section_representable"
)
# ``flush matter`` is an unlabeled continuation in the USLM source tree.  A
# strike that names only that continuation has no typed child identity or exact
# text selector at this waist, so retain it as a strict-rejectable residual
# instead of widening the paragraph target or deleting an adjacent sibling.
FLUSH_MATTER_FINDING_RULE_ID = "us_amendatory_flush_matter_not_section_representable"
# A pure terminal-punctuation strike names a rendered-text endpoint without an
# exact old literal or a typed child boundary.  Keep it out of the generic
# no-quoted lane; the strike-and-insert terminal-punctuation family is handled
# separately and is intentionally not routed through this residual.
TERMINAL_PUNCTUATION_STRIKE_FINDING_RULE_ID = (
    "us_amendatory_terminal_punctuation_strike_not_section_representable"
)
# Positional word strikes (``striking the first three words`` / ``the third
# word and the comma following``) name a rendered-text offset without carrying
# the old literal. The source may further qualify a heading or table item, but
# neither form proves a safe TEXT_PATCH selector at this waist.
POSITIONAL_WORD_STRIKE_FINDING_RULE_ID = (
    "us_amendatory_positional_word_strike_not_section_representable"
)
# A sentence-to-subparagraph redesignation names ordinal sentence positions,
# not stable legal-address labels. Keep the structural conversion held out until
# a source-span/identity carrier can prove each sentence without positional
# identity leakage. Source witness: PL 114-113 §527(1).
SENTENCE_REDESIGNATE_FINDING_RULE_ID = (
    "us_amendatory_sentence_redesignate_not_section_representable"
)
HEADING_STRIKE_FINDING_RULE_ID = "us_amendatory_heading_strike_not_section_representable"
HEADING_REPLACE_FINDING_RULE_ID = "us_amendatory_heading_replace_not_section_representable"
HEADING_INSERT_FINDING_RULE_ID = "us_amendatory_heading_insert_not_section_representable"
HEADING_CAPITALIZATION_FINDING_RULE_ID = (
    "us_amendatory_heading_capitalization_not_section_representable"
)
TAIL_STRIKE_FINDING_RULE_ID = "us_amendatory_tail_strike_not_section_representable"
DESIGNATION_STRIKE_FINDING_RULE_ID = "us_amendatory_designation_strike_not_section_representable"
# Inserting relative to a SENTENCE anchor ("after the first sentence",
# "before the last sentence") — a sentence's offset in the rendered text is
# editorial (per AGENTS.md §2.1), and LawVM cannot deterministically locate a
# sentence boundary from prose alone. Held out as a typed finding rather than
# guessed into a phrase-swap op.
SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID = "us_amendatory_sentence_anchor_insert_not_section_representable"
# A source may spell a sentence-relative insertion in a noncanonical order:
# ``inserting the following third sentence following such second sentence`` or
# ``inserting before the period at the end of the first sentence``.  Both still
# name an editorial sentence boundary, so they remain on the same typed
# residual rather than falling into the generic missing-operands bucket.
#
# A structural section anchor carrying an enacted dash (for example
# ``section 2799A–2``) needs a separate proof path: the current node-splice
# grammar accepts only its ordinary alphanumeric labels, and widening it
# without proving the host/created-section identities would authorize the
# wrong node.  The classifier below therefore only routes the source to a
# strict-rejectable finding.
#
# Likewise, ``striking all after the semicolon and inserting`` describes a
# punctuation-bounded tail mutation that is not the ordinary two-operand
# strike/insert patch.  Keep it visible until a typed tail operation owns its
# exact boundary.
DASHED_SECTION_INSERT_FINDING_RULE_ID = (
    "us_amendatory_dashed_section_insert_missing_proof"
)
STRIKE_AFTER_PUNCTUATION_TAIL_FINDING_RULE_ID = (
    "us_amendatory_strike_after_punctuation_tail_not_section_representable"
)
# "Inserting 'X' after the subsection/paragraph designation" — the anchor is
# a structural sub-unit's *designator* (the "(a)" / "(1)" label), not a
# substring of the node text. LawVM's TEXT_REPLACE matches against body text;
# the designator lives outside the running prose (it is the labelled
# enumerator). Inserting a heading/catchline "after the designation" is a
# node-structure edit, not a phrase swap. Held out as a typed residual.
DESIGNATION_ANCHOR_INSERT_FINDING_RULE_ID = "us_amendatory_designation_anchor_insert_not_section_representable"
# A tail strike whose deletion is explicitly bounded by a second quoted anchor
# ("striking 'unless—' and all that follows through 'the holder'") is not the same
# as an open-ended tail deletion: it deletes a defined span. We cannot materialize it
# as a simple TEXT_REPLACE without losing the bounded range semantics, and we must not
# let the generic quote parser grab arbitrary quoted fragments from the instruction.
THROUGH_TAIL_STRIKE_FINDING_RULE_ID = "us_amendatory_through_tail_strike_not_section_representable"
# Amend-to-read units with future-effective / sunset language ("On the date that is 1
# year after ..., section ... is amended to read as follows") are delayed-effect
# instructions. Lowering them as immediate REPLACE ops would corrupt the in-force text
# for any after-edition before the effective date. The temporal layer owns them.
DEFERRED_AMEND_TO_READ_FINDING_RULE_ID = "us_amendatory_deferred_amend_to_read"
# A section may tie its commencement to the effective date of amendments made by
# a named title of an earlier Public Law.  Resolve that condition only from an
# explicitly supplied cited-act/title witness; an absent or conflicting witness
# remains ``PENDING_CONDITION_STATUS``.
RULE_CROSS_ACT_EFFECTIVE_DATE_RESOLVED = (
    "us_amend_cross_act_effective_date_resolved"
)
CROSS_ACT_EFFECTIVE_DATE_RESOLUTION_FINDING_RULE_ID = (
    "us_amendatory_cross_act_effective_date_resolved"
)
# A sibling "Effective Date" paragraph may describe applicability to cases
# pending/on-or-after enactment without deferring the amendment's in-force text.
# This is a source-language observation, not a general "apply" shortcut: the
# parser only owns the narrow, date-of-enactment shape and keeps other
# applicability conditions pending.
APPLICABILITY_AT_ENACTMENT_RULE_ID = (
    "us_amendatory_applicability_at_enactment"
)
# A non-amendatory sibling may state that the enclosing paragraph has no force
# or effect until a future confirmation.  This is a typed temporal scope, not a
# guessed effective date; affected operations remain pending and carry the
# source condition as provenance/finding evidence.
CONDITIONAL_NO_FORCE_EFFECT_SCOPE_RULE_ID = (
    "us_amendatory_conditional_no_force_or_effect_scope"
)
# A non-amendatory sibling may state that the amendments made by its enclosing
# subsection take effect on a concrete date (for example, ``The amendments made
# by this subsection shall take effect on October 1, 2018``).  The scope is
# resolved structurally to amendatory descendants of that subsection; it never
# broadens to the whole PLAW section.
RULE_SIBLING_SUBSECTION_EFFECTIVE_SCOPE = (
    "us_amendatory_sibling_subsection_effective_scope"
)
# A non-amendatory sibling may state that the amendments made by its enclosing
# section/subsection ``shall apply ... beginning on`` a concrete date without
# using an ``Effective Date`` heading or the verb ``take effect``.  This is a
# commencement scope, not case-applicability prose: the typed source carrier is
# required before the date may reach an operation's temporal metadata.
RULE_APPLICATION_BEGINNING_SCOPE = (
    "us_amendatory_application_beginning_scope"
)
# A small drafting variant says ``effective as of the date that is N days after
# enactment`` rather than ``effective on the date ...``.  It is the same typed
# future-effective construction, but remains named evidence so the parser
# extension cannot silently turn a previously immediate operation into a
# different temporal state.
RULE_EFFECTIVE_AS_OF_AFTER_ENACTMENT = (
    "us_amendatory_effective_as_of_after_enactment"
)


@dataclass(frozen=True, slots=True)
class _ApplicabilityAtEnactmentScope:
    """Typed source witness for enactment-time case applicability.

    The classifier below is only a surface prefilter.  This carrier is the
    parser-owned result that may cross into lowering, so a later phase never
    treats a bare regex boolean as lifecycle authority.
    """

    source_text: str
    scope_kind: Literal["section", "Act"]

# Owned typed findings for families that are detected-but-held-out (not the
# generic UNLOWERED catch-all). Each names a concrete shape the parser
# recognized but cannot safely lower — keeping the uncertainty visible per
# AGENTS.md §2.1 (stable rule id, family tag) and §1.8 (residual stays in
# the accounting, never silently dropped).
UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID = "us_amendatory_unrecognized_redesignate_shape"
UNRECOGNIZED_AMENDATORY_FORM_FINDING_RULE_ID = "us_amendatory_unrecognized_form"
INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID = "us_amendatory_insert_after_missing_operands"
# A heading-anchored insert was recognized, but its typed target/payload proof did
# not hold.  Preserve the source-shape reason instead of widening it into a phrase
# swap or the generic missing-operands bucket.
INSERT_AFTER_HEADING_MISSING_PROOF_FINDING_RULE_ID = (
    "us_amendatory_insert_after_heading_missing_proof"
)
# The source names a chapter's table of sections as the placement anchor, while
# the quoted payload is a new statutory section. A typed section catchline is
# required to lower this safely; without it, preserve the residual instead of
# inventing a destination section.
INSERT_AFTER_TABLE_OF_SECTIONS_MISSING_CATCHLINE_FINDING_RULE_ID = (
    "us_amendatory_insert_after_table_of_sections_missing_catchline"
)
# A chapter-analysis / table-of-sections amendment: the enacted prose amends the
# chapter's TABLE OF SECTIONS (the analysis), not any section body. The drafting
# form is ``"...analysis for chapter N of title N... is amended by inserting after
# the item relating to section N the following [new item]: '<entry text>'"``.
# LawVM's IR has no chapter-analysis / table-of-sections node — the analysis is
# an editorial aggregate, not a section-text state element — so the instruction
# is correctly held out as a typed residual (NOT absorbed into the generic
# missing-operands fallback, where it erases the structural reason). Recognizing
# the shape lets the dry-run bucket it accurately. Source witness: PL 108-21
# §603 ("analysis for chapter 110... inserting after the item relating to
# section 2252A the following new item: '2252B. Misleading domain names…'").
CHAPTER_ANALYSIS_INSERT_FINDING_RULE_ID = "us_amendatory_chapter_analysis_insert"
# A chapter table-of-sections item may be relabelled without touching a
# statutory node (``redesignating the item relating to section N as relating to
# section M``). Keep this editorial aggregate lane distinct from executable
# section/unit RENUMBERs. Source witness: PL 114-94 §11306(b)(2)(A).
CHAPTER_ANALYSIS_REDESIGNATE_FINDING_RULE_ID = (
    "us_amendatory_chapter_analysis_redesignate"
)
# A table-of-chapters amendment is the parallel editorial aggregate form: the
# source changes the chapter-list apparatus at a title/subtitle head, not a
# statutory section body. Keep it distinct from the section-item analysis rule
# so residual accounting names the exact publisher surface.
CHAPTER_TABLE_INSERT_FINDING_RULE_ID = "us_amendatory_chapter_table_insert"
# Structural insertions anchored on a whole SUBCHAPTER or SUBPART are not
# section-text edits. The US frontend's node-splice IR has no representable
# placement for these container kinds, so preserve each source family as a
# typed residual instead of appending the payload to the enclosing chapter.
SUBCHAPTER_INSERT_FINDING_RULE_ID = "us_amendatory_subchapter_insert_not_section_representable"
SUBPART_INSERT_FINDING_RULE_ID = "us_amendatory_subpart_insert_not_section_representable"
# A range of new subsections without an explicit positional anchor cannot be
# safely treated as an append to the host section. Preserve the child-range
# placement question instead of escalating an unanchored payload to its parent.
SUBSECTION_RANGE_INSERT_FINDING_RULE_ID = (
    "us_amendatory_subsection_range_insert_not_section_representable"
)
# A nested paragraph/subsection anchor followed by a new section payload is
# admitted only through the proof-gated host-section recovery above. Shapes that
# lack one explicit catchline, disagree with the resolved host section, use a
# BEFORE direction, or otherwise fail the proof remain this typed residual.
NESTED_SECTION_INSERT_FINDING_RULE_ID = (
    "us_amendatory_nested_anchor_section_insert_not_representable"
)
# Mirror of CHAPTER_ANALYSIS_INSERT_FINDING_RULE_ID for the strike form: an
# amendment to a chapter's TABLE OF SECTIONS (an editorial aggregate), NOT to a
# section body. Drafting shapes:
# - "amended by striking the items relating to sections 1703, 1705..."
# - "amended by striking the item relating to section 1725"
# - "amended by striking the table of sections at the beginning of the chapter"
# - "amended by striking the matter relating to subchapter VI"
# LawVM's IR has no chapter-analysis entity (§2.3: don't promote a
# jurisdiction-local aggregate to a core node before the shape is shared), so
# the instruction is correctly held out as a typed residual rather than
# mis-routed as a section-body strike into the generic
# STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID bucket (which would erase the
# structural reason: there is no section body whose text to delete). Source
# witness: PL 108-136 §1073 ("the table of sections at the beginning of
# subchapter I is amended by striking the items relating to sections 1703,
# 1705, 1706, and 1707"); PL 108-375 §1034 ("by striking the table of
# sections at the beginning of the chapter ... and sections 2481, 2483,
# 2485, and 2487").
CHAPTER_ANALYSIS_STRIKE_FINDING_RULE_ID = "us_amendatory_chapter_analysis_strike"
# "Section X(...) is amended by striking section N" — a whole-section strike
# where the struck operand is named by a bare USC section NUMBER (no
# parens, no quoted text). Distinguished from a quoted-phrase strike (no
# <quotedText>) and from a named sub-unit strike (which carries a
# parenthesised label like "striking subsection (X)"). Recognizing the shape
# lets the dry-run bucket it accurately; the instruction stays held out as
# a typed finding (NOT lowered) because the struck section's target
# resolution from the inherited address is ambiguous (the inherited scope
# may be the chapter, but the chapter containing section N is not always
# determinable from the inheritance alone — cross-chapter risk). A future
# proper lowering requires additional chapter-scope resolution; for now
# hiding it as STRIKE_NO_QUOTED_ANCHOR would destroy the structural reason.
# Source witness: PL 108-136 §1073 ("(1) by striking section 1763; and");
# PL 109-155 §602 ("The Vision 100-Century of Aviation Reauthorization Act
# is amended by striking section 703 (42 U.S.C. 2473e)").
SECTION_NUMBER_STRIKE_FINDING_RULE_ID = "us_amendatory_section_number_strike"
STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID = "us_amendatory_strike_no_quoted_anchor"
# Strike-family compound: the leading ``striking <unit>`` clause lowered to a
# REPEAL but the trailing secondary-action clause (``and by redesignating
# ...`` / ``and by inserting ...`` / etc.) could not lower alongside it on this
# same op. The held-out portion is recorded as a typed finding so it stays
# visible in the accounting (§1.8) rather than being silently absorbed into the
# strike op.
STRIKE_COMPOUND_OTHER_ACTION_HELD_OUT_RULE_ID = "us_amendatory_strike_compound_other_action_held_out"
STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID = "us_amendatory_strike_insert_missing_operands"
STRIKE_INSERT_UNQUOTED_REFERENCE_UNPARSED_FINDING_RULE_ID = (
    "us_amendatory_strike_insert_unquoted_reference_unparsed"
)
STRIKE_INSERT_UNQUOTED_SECTION_LIST_UNPARSED_FINDING_RULE_ID = (
    "us_amendatory_strike_insert_unquoted_section_list_unparsed"
)
ADD_AT_END_MISSING_PAYLOAD_FINDING_RULE_ID = "us_amendatory_add_at_end_missing_payload"
AMEND_TO_READ_MISSING_PAYLOAD_FINDING_RULE_ID = "us_amendatory_amend_to_read_missing_payload"
TAIL_STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID = "us_amendatory_tail_strike_insert_missing_operands"
END_PUNCT_INSERT_NO_QUOTED_CAPTURE_FINDING_RULE_ID = "us_amendatory_end_punct_insert_no_quoted_capture"
END_PUNCT_STRIKE_INSERT_REGEX_MISS_FINDING_RULE_ID = "us_amendatory_end_punct_strike_insert_regex_miss"
PUNCT_WORD_UNRECOGNIZED_FINDING_RULE_ID = "us_amendatory_punct_word_unrecognized"
# A duplicate-punctuation classifier reached lowering but did not yield a typed
# pair of equal punctuation operands. Kept distinct from the generic strike
# residual so the source clause and concrete parser failure remain auditable.
STRIKE_DUPLICATE_PUNCT_UNRECOGNIZED_FINDING_RULE_ID = (
    "us_amendatory_strike_duplicate_punctuation_unrecognized"
)
# A terminal duplicate-period classifier reached lowering but its source-owned
# phrase did not carry a complete terminal suffix. Keep the clause as a typed
# residual instead of emitting a guessed ``..`` patch.
STRIKE_SECOND_PERIOD_AT_END_UNRECOGNIZED_FINDING_RULE_ID = (
    "us_amendatory_strike_second_period_at_end_unrecognized"
)
# A period-after-dash classifier reached lowering but its complete source-owned
# recognizer did not yield the expected terminal suffix. Keep the source clause
# as a typed residual rather than emitting a guessed punctuation patch.
STRIKE_PUNCT_AFTER_DASH_UNRECOGNIZED_FINDING_RULE_ID = (
    "us_amendatory_strike_punct_after_dash_unrecognized"
)
# A punctuation-after-quoted classifier reached lowering but did not yield a
# complete typed anchor/operand pair; keep the source clause as a distinct
# residual rather than deleting the quoted anchor itself.
STRIKE_PUNCT_AFTER_QUOTED_UNRECOGNIZED_FINDING_RULE_ID = (
    "us_amendatory_strike_punct_after_quoted_unrecognized"
)
# A structural strike carried an ordinal tiebreaker (``the first paragraph
# (1)``).  The labelled node can be lowered, but LegalAddress cannot encode the
# requested duplicate-label instance; keep the limitation as a distinct finding.
STRIKE_UNIT_ORDINAL_DROPPED_FINDING_RULE_ID = RULE_STRIKE_UNIT_ORDINAL_DROPPED
# A punctuation-word anchor prefix was followed by another action clause.  The
# single text patch cannot own the compound tail, so the candidate is held out
# instead of falling through to the generic two-quoted strike/insert swap.
STRIKE_PUNCT_WORD_ANCHOR_COMPOUND_FINDING_RULE_ID = "us_amendatory_strike_punct_word_anchor_compound"
TABLE_REDESIGNATE_AMBIGUOUS_TITLE_FINDING_RULE_ID = "us_amendatory_table_redesignate_ambiguous_title"

# A target whose title was inferred from the Act section's govinfo/OLRC classification
# refs (including sidenote refs) when the amendatory head omits "of title N". The
# section number is named in the head; the title comes from the publisher's own
# USC classification of that section. This is recorded, not guessed.
TARGET_TITLE_FROM_SECTION_CLASSIFICATION = "us_amend_target_title_from_section_classification"
# A target whose title was inferred from the Public Law's own short-title preamble
# (the dc:title metadata) when the instruction text names a section but omits the
# title. This is used only when the preamble names a SINGLE USC title and the unit
# otherwise has no resolved title; it is never allowed to override an explicit
# "of title N" reference or an inherited title.
TARGET_TITLE_FROM_PLAW_METADATA = "us_amend_target_title_from_plaw_metadata"
# A relative "Such section is further amended" branch may refer to the one
# explicitly targeted amendatory sibling immediately before it.  This is a source
# structure recovery, not a broad live-tree lookup: the branch is admitted only
# when the prior sibling set proves exactly one complete USC address.
RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING = (
    "us_amend_target_inherited_from_prior_sibling"
)
PRIOR_SIBLING_TARGET_AMBIGUOUS_FINDING_RULE_ID = (
    "us_amendatory_prior_sibling_target_ambiguous"
)
# Scope-conflict guard: when the PLAW preamble names one title but explicit refs in
# the act name a different title, the metadata fallback is withheld for the whole
# Public Law to avoid cross-title target hijacking.
PLAW_METADATA_SCOPE_CONFLICT_RULE_ID = "us_amend_plaw_metadata_scope_conflict"

# A target whose enclosing instruction explicitly names a structural sub-unit in
# prose (for example, ``Paragraph (5) of subsection (a) is amended``).  The
# source-language parser carries this witness onto every emitted operation so a
# target-granularity refinement is auditable and strict consumers can reject it
# independently of the action-family witness.  Source witness: PL 117-263 §553,
# which repeats this family for 10 U.S.C. §§7448, 8459, and 9448.  The same typed
# scope carrier also covers a direct singular operand (``amending subsection
# (b)`` / ``redesignating subsection (c)``) when the converter's href stops at
# the enclosing section; the operand is still source-owned scope, not a live-tree
# search.  It also covers a singular child qualified by the inherited parent
# (``Subsection (e) of such section, as redesignated by subsection (b)(2)``).
RULE_EXPLICIT_SUBUNIT_SCOPE = "us_amend_target_explicit_subunit_scope"

# A nested amendatory chapeau may qualify a text edit with a sentence-local
# parent, for example ``in the first sentence of paragraph (3)—``.  The
# sentence ordinal is a source witness for the rendered position; the typed
# structural parent is the part this frontend can safely carry into a
# LegalAddress.  Keep that refinement distinct from the ordinary leading
# ``in paragraph (3), ...`` scope so a sentence-position insert is never
# mistaken for a phrase-level replay operation.
RULE_SENTENCE_PARENT_SCOPE = "us_amend_target_sentence_parent_scope"

# A precise phrase patch normally drops a roman-form leading subsection from its
# replay target because the annual-edition source splitter can expose a phantom
# duplicate for labels such as ``(i)``.  When the enacted instruction itself
# carries one exact typed sub-unit scope (``in subsection (i)(7), ...``), that
# source scope is a stronger locator than the ambiguous bare subsection head and
# must remain on the operation.  The tag is an observation of the typed scope
# proof; it is not a replay permission carried by the author.
RULE_ROMAN_SUBUNIT_EXPLICIT_SCOPE = (
    "us_amend_roman_subunit_explicit_scope_preserved"
)

# A text-replace instruction whose enacted text says "each place it appears" /
# "each place appearing" or the equivalent "both places it appears" — a
# statutory instruction to apply the replacement to ALL occurrences, not just
# the first. This is the typed carrier for what was previously a raw substring
# check "each place" in raw_text (AGENTS.md §1.11: no surface predicate
# authorizes legal state — mutation scope is legal state).
# The regex is a named classifier compiled through compile_classifier_regex so the
# backtracking lint and required-literal prefilter are enforced (AGENTS.md §2.4).
EACH_PLACE_APPLIES_RULE_ID = "us_amend_text_replace_each_place"
_EACH_PLACE_RE = compile_classifier_regex(
    r"\beach\s+place\b",
    re.IGNORECASE,
    classifier_id="us_amendatory_each_place",
)
_BOTH_PLACES_RE = compile_classifier_regex(
    r"\bboth\s+places\b",
    re.IGNORECASE,
    classifier_id="us_amendatory_both_places",
)


def _is_each_place_instruction(raw_text: str) -> bool:
    """True when the enacted instruction directs an all-occurrence replacement.

    ``"each place it appears"`` / ``"each place appearing"`` and equivalent
    ``"both places it appears"`` wording are statutory instructions that the
    strike-and-insert applies to every occurrence of the match text, not just
    the first. This sets ``TextSelector.occurrence = -1`` (all occurrences).
    Without this, a single-occurrence replacement leaves later occurrences
    unmodified — a mutation-scope error.
    """
    return (
        _EACH_PLACE_RE.search(raw_text) is not None
        or _BOTH_PLACES_RE.search(raw_text) is not None
    )


# ---------------------------------------------------------------------------
# Whole-title each-place strike ("Title 35, United States Code, is amended by
# striking 'of this title' each place that term appears") + its structured
# exception list (#220, the AIA §20(j) family)
# ---------------------------------------------------------------------------

# The instruction head that scopes an each-place strike to a WHOLE USC title.
# Matched against the raw prose BEFORE the first quoted term so a quoted payload
# can never fake the form.
# Case-SENSITIVE "Title" + a not-preceded-by-"of" guard: the whole-title form is
# drafted "Title 35, United States Code, is amended ..." while a section-targeted
# head reads "Section 101(18) of title 11, United States Code, is amended ..." —
# the lowercase "of title" run must never re-scope a section-targeted strike.
_TITLE_SCOPE_EACH_PLACE_RE = compile_classifier_regex(
    r"(?<!of )\bTitle\s+(?P<title>\d+),\s+United\s+States\s+Code,\s+is\s+amended\s+by\s+striking\b",
    0,
    classifier_id="us.amendatory.title_scope_each_place_re",
)

#: ScopePredicate dimension carrying the strike's per-target exceptions. Values
#: (title-relative): ``s:<sec>`` (whole section exempt), ``s:<sec>:<lbl>...``
#: (named sub-unit exempt; labels descend the USC ladder), and the same with a
#: ``first:`` prefix (only the FIRST occurrence inside that unit is exempt).
#: ``unparsed`` poisons the op: the dry-run refuses it as typed rather than
#: striking sections an unreadable exception may protect.
US_EACH_PLACE_STRIKE_EXCEPTION_DIMENSION = "us_each_place_strike_exception"

# The exception chapeau ("The amendment made by paragraph (1) shall not apply
# to the use of such term in the following sections ...").
_EACH_PLACE_EXCEPTION_CHAPEAU_RE = compile_classifier_regex(
    r"shall\s+not\s+apply\s+to\s+the\s+use\s+of\s+such\s+term\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.each_place_exception_chapeau_re",
)
# One exception item, three drafting shapes (parsed per item, most specific first).
_EXCEPTION_FIRST_INSTANCE_RE = re.compile(
    r"first\s+instance\s+of\s+the\s+use\s+of\s+such\s+term\s+in\s+section\s+"
    r"(?P<ref>\d+[A-Za-z]?(?:\([^()\s]+\))*)",
    re.IGNORECASE,
)
_EXCEPTION_SUBSECTIONS_OF_RE = re.compile(
    r"Subsections?\s+(?P<labels>\([^()\s]+\)(?:\s*(?:,\s*|and\s+|or\s+)+\([^()\s]+\))*)"
    r"\s+of\s+section\s+(?P<sec>\d+[A-Za-z]?)",
    re.IGNORECASE,
)
_EXCEPTION_SECTION_RE = re.compile(
    r"Section\s+(?P<ref>\d+[A-Za-z]?(?:\([^()\s]+\))*)",
    re.IGNORECASE,
)


def _exception_entry_from_ref(ref: str, *, first_instance: bool) -> str:
    """``111(b)(8)`` → ``s:111:b:8`` (with ``first:`` prefix for first-instance)."""
    # lawvm-regex: owning_parser each-place exception item parse over the enacted exception list
    m = re.match(r"^(?P<sec>\d+[A-Za-z]?)(?P<subs>(?:\([^()\s]+\))*)$", ref)
    if m is None:
        return ""
    # lawvm-regex: owning_parser each-place exception item parse
    labels = re.findall(r"\(([^()\s]+)\)", m.group("subs") or "")
    entry = ":".join(["s", m.group("sec"), *labels])
    return f"first:{entry}" if first_instance else entry


def _collect_each_place_strike_exceptions(section: ET.Element) -> frozenset[str] | None:
    """Parse a sibling each-place-strike exception list into typed entries.

    Scans the PLAW section for the exception unit (its chapeau reads "The
    amendment made by paragraph (N) shall not apply to the use of such term in
    the following sections ...") and parses each listed item. Returns the entry
    set (possibly empty — no exception unit means the strike is unconditional),
    or ``None`` when an exception ITEM could not be parsed — the caller must
    then poison the op rather than strike text an unreadable exception protects.
    """
    for elem in section.iter():
        if _localname(elem.tag) not in ("subsection", "paragraph"):
            continue
        shallow = _shallow_text(elem, exclude=None)
        # lawvm-regex: owning_parser each-place exception chapeau recognizer
        if _EACH_PLACE_EXCEPTION_CHAPEAU_RE.search(shallow) is None:
            continue
        entries: set[str] = set()
        items = [
            _text_of(item)
            for item in elem.iter()
            if _localname(item.tag) in ("subparagraph", "clause")
        ]
        if not items:
            # Single-item exception carried in the chapeau's own prose.
            items = [shallow]
        for item_text in items:
            # lawvm-regex: owning_parser each-place exception item recognizer
            m = _EXCEPTION_FIRST_INSTANCE_RE.search(item_text)
            if m is not None:
                entry = _exception_entry_from_ref(m.group("ref"), first_instance=True)
                if not entry:
                    return None
                entries.add(entry)
                continue
            # lawvm-regex: owning_parser each-place exception item recognizer
            m = _EXCEPTION_SUBSECTIONS_OF_RE.search(item_text)
            if m is not None:
                # lawvm-regex: owning_parser each-place exception item parse
                labels = re.findall(r"\(([^()\s]+)\)", m.group("labels"))
                if not labels:
                    return None
                for label in labels:
                    entries.add(f"s:{m.group('sec')}:{label}")
                continue
            # lawvm-regex: owning_parser each-place exception item recognizer
            m = _EXCEPTION_SECTION_RE.search(item_text)
            if m is not None:
                entry = _exception_entry_from_ref(m.group("ref"), first_instance=False)
                if not entry:
                    return None
                entries.add(entry)
                continue
            return None
        return frozenset(entries)
    return frozenset()


# Multi-section instruction head: "Sections 134, 145, 146, 154, and 305 of
# title 35, United States Code, are each amended by striking ..." (also the
# single-item plural "Sections 111(b)(1)(A) ... is amended" drafting slip and
# the plural repeal "Sections 155 and 155A ... are repealed"). The enacted
# section LIST is the target set; the generic single-target resolution can only
# fail (target_unresolved) or latch onto the bare title. Lowered by fanning the
# ONE instruction into one instruction per named section (#220).
# Plain compile (not compile_classifier_regex): the lazy items window abuts the
# ``of title`` literal, which the classifier lint flags as adjacent variable
# repeats; the window is hard-bounded ({1,120}) so backtracking is bounded too.
# lawvm-regex: owning_parser bounded lazy window between two literals; classifier lint false-positive
_PLURAL_SECTION_LIST_HEAD_RE = re.compile(
    r"\bSections\s+(?P<items>[^“”\"]{1,120}?)\s+of\s+title\s+"
    r"(?P<title>\d+),\s+United\s+States\s+Code\b",
    re.IGNORECASE,
)
# One section item within the list ("154(b)(4)(A)", "155A"); the list is
# validated to consist ONLY of such items plus ,/and/or separators.
_PLURAL_SECTION_LIST_ITEM_RE = re.compile(r"\d+[A-Za-z]?(?:\([^()\s]+\))*")
# lawvm-regex: owning_parser two-word literal verb family; classifier lint flags the optional
# "each" as adjacent variable repeats — bounded and safe.
_PLURAL_SECTION_LIST_VERB_RE = re.compile(
    r"\b(?:is|are)\s+(?:each\s+)?(?:amended|repealed)\b",
    re.IGNORECASE,
)


def _multi_section_head_items(raw_text: str) -> tuple[str, tuple[str, ...]] | None:
    """Parse a plural multi-section instruction head into ``(title, items)``.

    Returns ``None`` unless the prose head (before any quoted matter) names a
    plural ``Sections <list> of title <N>, United States Code`` target followed
    by an amendatory verb (``is/are [each] amended/repealed``). Items keep their
    sub-unit parentheticals (``154(b)(4)(A)``) so the per-item re-lowering can
    resolve the full ladder address.
    """
    prose_head = re.split(r'["“]', raw_text, maxsplit=1)[0]
    # lawvm-regex: owning_parser plural multi-section head recognizer
    m = _PLURAL_SECTION_LIST_HEAD_RE.search(prose_head)
    if m is None:
        return None
    # lawvm-regex: owning_parser plural multi-section verb recognizer
    if _PLURAL_SECTION_LIST_VERB_RE.search(prose_head[m.end():]) is None:
        return None
    items_str = m.group("items")
    # lawvm-regex: owning_parser plural multi-section item list parse
    items = tuple(_PLURAL_SECTION_LIST_ITEM_RE.findall(items_str))
    if not items:
        return None
    # The list must consist ONLY of section items plus ,/and/or separators —
    # otherwise the head is prose ("Sections described in subsection (b) of
    # title ..."), not an enacted target list.
    leftover = _PLURAL_SECTION_LIST_ITEM_RE.sub("", items_str)
    leftover = re.sub(r"\b(?:and|or)\b", "", leftover)
    if leftover.strip(" ,–—-"):
        return None
    # A SINGLE bare number after a plural "Sections" is more likely a prose
    # artifact; accept a single item only when it carries a sub-unit ladder
    # ("Sections 111(b)(1)(A) ... is amended", the drafting-slip form).
    if len(items) == 1 and "(" not in items[0]:
        return None
    return m.group("title"), items


# A second, common multi-target drafting shape puts the enumerated section list
# AFTER the quoted replacement operands: ``The following sections of title 10 ...
# are amended by striking “old” and inserting “new”:(1) Section 2130a(a)(1), ...``.
# The ordinary ``_multi_section_head_items`` parser intentionally stops at the first
# quote, so this is a separate recognizer with a stricter numbered-run proof.  It
# never treats a bare title ref as a target and never admits a partial/non-consecutive
# list; those stay on the existing typed target-unresolved lane.
_FOLLOWING_SECTION_LIST_HEAD_RE = compile_classifier_regex(
    r"\bthe\s+following\s+sections\s+of\s+title\s+(?P<title>\d+),?\s+"
    r"United\s+States\s+Code\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.following_section_list_head",
)
_FOLLOWING_SECTION_LIST_ITEM_RE = compile_classifier_regex(
    r"\((?P<ordinal>\d{1,4})\)\s*[Ss]ection\s+"
    r"(?P<section>[0-9A-Za-z\-‐‑‒–]{1,40})",
    re.IGNORECASE,
    classifier_id="us.amendatory.following_section_list_item",
)
_FOLLOWING_SECTION_SEGMENT_RE = re.compile(r"\s*\([0-9A-Za-z]+\)")
_FOLLOWING_SECTION_LIST_VERB_RE = compile_classifier_regex(
    r"\b(?:is|are)\s+amended\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.following_section_list_verb",
)


def _following_section_list_items(raw_text: str) -> tuple[str, tuple[str, ...]] | None:
    """Parse a consecutive enumerated ``Section`` target list, or return ``None``.

    The list marker is deliberately independent of quote placement because the
    GovInfo USLM converter often emits the replacement operands before the list.
    A run must begin at ``(1)`` and continue without an ordinal gap; a malformed or
    partial list remains an unresolved typed residual instead of fanning a guessed
    subset of targets.
    """
    head = _FOLLOWING_SECTION_LIST_HEAD_RE.search(raw_text)
    if head is None:
        return None
    tail = raw_text[head.end() :]
    matches = tuple(_FOLLOWING_SECTION_LIST_ITEM_RE.finditer(tail))
    if not matches or matches[0].group("ordinal") != "1":
        return None
    # The amendment verb must precede the first enumerated target.  This keeps a
    # coincidental ``(1) Section ...`` in an unrelated trailing payload from
    # authorizing a target list.
    if _FOLLOWING_SECTION_LIST_VERB_RE.search(tail[: matches[0].start()]) is None:
        return None
    items: list[str] = []
    expected = 1
    for match in matches:
        ordinal = int(match.group("ordinal"))
        if ordinal != expected:
            # A later ordinal proves the run was not complete. Never fan the
            # valid-looking prefix: doing so would silently drop a listed target.
            return None
        item = match.group("section")
        cursor = match.end()
        while (segment := _FOLLOWING_SECTION_SEGMENT_RE.match(tail, cursor)) is not None:
            item += "".join(segment.group(0).split())
            cursor = segment.end()
        item = "".join(item.split())
        if item in items:
            return None
        items.append(item)
        expected += 1
    if len(items) < 2:
        return None
    return head.group("title"), tuple(items)


def _maybe_retarget_title_scope_each_place(
    instr: USAmendmentInstruction, section: ET.Element
) -> USAmendmentInstruction:
    """Re-scope a whole-title each-place strike onto its enacted TITLE target.

    "Title 35, United States Code, is amended by striking 'of this title' each
    place that term appears" names the WHOLE TITLE as its target; the generic
    per-unit resolution instead latched onto an incidental section ref (the
    sidenote classification or the sibling exception list — e.g. the AIA §20(j)
    strike lowered onto ``section:251/subsection:c``, one of its own EXCEPTIONS).
    This hook retargets the op to the bare title address and attaches the
    structured exception list as a typed ``ScopePredicate`` so the dry-run can
    fan the strike out per section (honoring the exceptions) instead of striking
    the wrong single node. An unparseable exception list poisons the op
    (``unparsed``) — refused downstream, never a wrong strike.
    """
    op = instr.operation
    if op is None or instr.extra_operations:
        return instr
    patch = op.text_patch
    if patch is None or patch.selector.occurrence != -1:
        return instr
    if patch.selector.occurrence_mode != "Auto":
        # occurrence=-1 with mode "Last" is the terminal-punct family, not an
        # each-place strike; never re-scope it.
        return instr
    prose_head = re.split(r'["“]', instr.raw_text, maxsplit=1)[0]
    # lawvm-regex: owning_parser whole-title each-place strike head recognizer
    m = _TITLE_SCOPE_EACH_PLACE_RE.search(prose_head)
    if m is None:
        return instr
    exceptions = _collect_each_place_strike_exceptions(section)
    includes: frozenset[str] = (
        frozenset({"unparsed"}) if exceptions is None else exceptions
    )
    new_op = _dc_replace(
        op,
        target=LegalAddress(path=(("title", m.group("title")),)),
        applicability=(
            ScopePredicate(
                dimension=US_EACH_PLACE_STRIKE_EXCEPTION_DIMENSION,
                includes=includes,
            ),
        ),
        provenance_tags=op.provenance_tags + ("us_title_scope_each_place",),
    )
    return _dc_replace(instr, operation=new_op, target_address=new_op.target)
# Effective-date phrase family (AGENTS.md §2.4: previously 7 overlapping
# regex variants of one phrase family; merged into 4 named patterns by
# unifying the "effective" / "take effect" trigger words, which are
# synonymous drafting verbs). These extract the date when the instruction
# is in force for the requested point-in-time.
_EFFECTIVE_OR_TAKE_EFFECT_AFTER_RE = re.compile(
    r"(?:effective|take\s+effect)\s+(?:(?:on|as\s+of)\s+)?"
    r"(?:the\s+date\s+that\s+is\s+)?"
    r"(?P<n>\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
    r"eighteen|nineteen|twenty)\s+(?P<unit>year|month|day)s?\s+after\s+"
    r"(?:the\s+date\s+of\s+(?:the\s+)?enactment\s+of\s+this\s+Act|\b(?P<base_month>[A-Z][a-z]+)\s+"
    r"(?P<base_day>\d{1,2}),?\s+(?P<base_year>\d{4}))",
    re.IGNORECASE,
)
_EFFECTIVE_OR_TAKE_EFFECT_ON_RE = re.compile(
    r"(?:effective|take\s+effect)\s+(?:(?:on|as\s+of)\s+)?(?:the\s+)?date\s+of\s+(?:the\s+)?enactment\s+of\s+this\s+Act",
    re.IGNORECASE,
)
# "shall take effect on, and shall apply beginning on, the date of enactment of
# this Act" — the enactment-date form with an interposed applicability clause
# (e.g. HERA, PL 110-289 §1163). Same resolved date as the plain ON form.
_EFFECTIVE_ON_ENACTMENT_WITH_APPLY_RE = re.compile(
    r"(?:effective|take\s+effect)\s+on,\s+and\s+shall\s+apply[\w\s,]{0,60}?,?\s+"
    r"the\s+date\s+of\s+(?:the\s+)?enactment\s+of\s+this\s+Act",
    re.IGNORECASE,
)
_EFFECTIVE_ABSOLUTE_RE = re.compile(
    r"(?:effective|take\s+effect)\s+(?:on\s+)?(?P<month>[A-Z][a-z]+)\s+(?P<day>\d{1,2}),?\s+(?P<year>\d{4})",
    re.IGNORECASE,
)
# ``The amendments made by this section shall apply with respect to ...
# beginning on January 1, 2018`` is a distinct commencement production.  The
# bounded non-punctuation spans keep this classifier from joining unrelated
# sentences; the structural sibling collector below remains the authority for
# which amendatory leaves it covers.  Source witness: PL 114-328 §701(k).
_APPLICATION_BEGINNING_SCOPE_RE = compile_classifier_regex(
    r"\b(?:amendments|provisions)\s+made\s+by\s+this\s+"
    r"(?P<kind>section|subsection|Act)\b"
    r"[^.;]{0,240}?\bshall\s+apply\b[^.;]{0,240}?\bbeginning\s+on\s+"
    r"(?P<month>[A-Z][a-z]+)\s+(?P<day>\d{1,2}),?\s+(?P<year>\d{4})",
    re.IGNORECASE,
    classifier_id="us.amendatory.application_beginning_scope",
)
# Applicability-only effective-date headings are common in bankruptcy and tax
# amendments: ``The amendments made by this section shall apply to ... cases
# pending on the date of enactment ...``.  The heading is temporal metadata, but
# it does not postpone the statutory text.  Keep the recognizer bounded and
# module-scoped; the owning parser below adds the structural guards that prevent
# a future ``take effect``/``effective on`` clause from entering this lane.
_APPLICABILITY_AT_ENACTMENT_HEAD_RE = compile_classifier_regex(
    r"\b(?:amendments\s+made\s+by|provisions\s+of)\s+this\s+"
    r"(?P<scope_kind>section|Act)\s+shall\s+apply\s+to\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.applicability_at_enactment_head",
)
_APPLICABILITY_AT_ENACTMENT_DATE_RE = compile_classifier_regex(
    r"\b(?:date\s+of\s+the\s+enactment\s+of\s+this\s+Act|"
    r"date\s+of\s+enactment\s+of\s+this\s+Act)\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.applicability_at_enactment_date",
)
# Some amendatory branches defer to a date declared by a sibling provision:
# ``effective on the effective date specified in subsection (a)(1)``.  The
# referenced declaration is a separate source unit, so this parser can preserve
# the condition as pending when it cannot resolve the sibling date at this waist;
# it must never default the branch to enactment.  This is a scope predicate only,
# not replay authority (§1.11).
LOCAL_EFFECTIVE_DATE_REFERENCE_RULE_ID = (
    "us_amend_local_effective_date_reference"
)
_LOCAL_EFFECTIVE_DATE_REFERENCE_RE = compile_classifier_regex(
    r"\b(?:effective|take\s+effect)\s+"
    r"(?:effective\s+date|on (?:the )?effective\s+date)\s+"
    r"(?:specified|set\s+forth)\s+in\s+"
    r"(?:subsection|paragraph|subparagraph|clause|subclause)\s+"
    # The atomic, bounded segment chain keeps the classifier's repeated body
    # from re-entering the inner label quantifier (regex-safety gate §2.4).
    r"(?>(?:\([0-9A-Za-z]{1,16}\))){1,8}",
    re.IGNORECASE,
    classifier_id="us.amendatory.local_effective_date_reference",
)
# "shall take effect upon the expiration of the 1-year period beginning on the
# date of the enactment of this Act" — the drafting sibling of the "N years
# after enactment" form (same resolved date: enactment + N units). Pervasive in
# modern acts (e.g. Pub. L. 112-29 (AIA) uses it as the default in §35 and in
# most per-section effective-date subsections). Without this pattern the scope
# text is recognized (an "Effective Date" paragraph) but unparseable, so every
# covered op was mis-marked PENDING_CONDITION and wrongly deferred by the
# dry-run temporal guard (#220: the title35 2010→2012 systematic class).
_EFFECTIVE_UPON_EXPIRATION_RE = re.compile(
    r"(?:effective|take\s+effect)\s+upon\s+the\s+expiration\s+of\s+the\s+"
    r"(?P<n>\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
    r"eighteen|nineteen|twenty)[-\s](?P<unit>year|month|day)\s+period\s+beginning\s+on\s+"
    r"(?:the\s+date\s+of\s+(?:the\s+)?enactment\s+of\s+this\s+Act|(?P<base_month>[A-Z][a-z]+)\s+"
    r"(?P<base_day>\d{1,2}),?\s+(?P<base_year>\d{4}))",
    re.IGNORECASE,
)

# Cross-act commencement condition. This is a bounded, parser-owned citation
# recognizer: the Public Law/title pair is carried as a typed key and can only
# resolve through an explicit cited-act effective-date witness supplied by the
# acquisition layer. The prefix and citation are separate safe predicates; the
# small bounded join below is the grammar production and avoids overlapping
# variable-width regex repeats.
_CROSS_ACT_EFFECTIVE_DATE_PREFIX_RE = compile_classifier_regex(
    r"immediately\s+after\s+the\s+effective\s+date\s+of\s+the\s+"
    r"amendments\s+made\s+by\s+title\s+(?P<title>[A-Za-z0-9]+)\s+of\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.cross_act_effective_date_prefix",
)
_CROSS_ACT_CITATION_RE = compile_classifier_regex(
    r"(?:Public\s+Law|Pub\.\s*L\.)\s*(?P<congress>\d+)\s*"
    r"[\-\u2010\u2011\u2012\u2013\u2014]\s*(?P<number>\d+)"
    r"(?=[)\s.,;:]|$)",
    re.IGNORECASE,
    classifier_id="us.amendatory.cross_act_citation",
)

# A codification clause may source a newly created USC section's body from a
# range of subsections in an earlier Public Law.  These are routing predicates
# only: the lowerer admits a payload only after the cited artifact, section, and
# complete typed subsection range are supplied by the acquisition seam.
_CODIFICATION_TEXT_RANGE_RE = compile_classifier_regex(
    r"\btext\s+consisting\s+of\s+the\s+text\s+of\s+subsections?\s+"
    r"\((?P<start>[A-Za-z0-9]{1,8})\)\s+through\s+"
    r"\((?P<end>[A-Za-z0-9]{1,8})\)\s+of\s+section\s+"
    r"(?P<section>[0-9A-Za-z-‐‑–]{1,40})\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.codification_text_range",
)
_CODIFICATION_TEXT_CITATION_RE = compile_classifier_regex(
    r"\(\s*(?:Public\s+Law|Pub\.\s*L\.)\s*(?P<congress>\d+)\s*"
    r"[\-\u2010\u2011\u2012\u2013\u2014]\s*(?P<number>\d+)\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.codification_text_citation",
)
_CODIFICATION_NEW_SECTION_RE = compile_classifier_regex(
    r"\ba\s+new\s+section\s+(?P<section>[0-9A-Za-z-‐‑–]{1,40})\s+"
    r"consisting\s+of\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.codification_new_section",
)
_CODIFICATION_HEADING_RE = compile_classifier_regex(
    r"\bheading\s+as\s+follows\s*:\s*[\"\u201c][ \t]{0,8}"
    r"(?P<heading>§{1,4}[ \t]{0,8}[0-9A-Za-z-‐‑–]{1,40}\."
    r"[^\"\u201d]{0,240})[\"\u201d]",
    re.IGNORECASE,
    classifier_id="us.amendatory.codification_new_section_heading",
)


@dataclass(frozen=True, slots=True)
class USCodificationTextReference:
    """Typed source citation for a body copied from an underlying Public Law."""

    source_instruction_id: str
    source_text: str
    new_section: str
    underlying_statute_id: str
    underlying_section: str
    first_subsection: str
    last_subsection: str
    heading: str

    def __post_init__(self) -> None:
        for field_name in (
            "source_instruction_id",
            "source_text",
            "new_section",
            "underlying_statute_id",
            "underlying_section",
            "first_subsection",
            "last_subsection",
            "heading",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise TypeError(
                    f"USCodificationTextReference.{field_name} must be a non-blank str"
                )


@dataclass(frozen=True, slots=True)
class USCodificationBodyPayload:
    """Source-proven typed payload for a codification body splice.

    The payload is built from the cited Public Law's typed section tree.  The
    carrier is evidence-bearing; it does not itself grant authority outside the
    exact amending instruction identified by ``source_instruction_id``.
    """

    source_instruction_id: str
    source_statute_id: str
    underlying_statute_id: str
    underlying_section: str
    first_subsection: str
    last_subsection: str
    source_witness: str
    underlying_source_witness: str
    payload: IRNode
    rule_id: str = RULE_CODIFICATION_TEXT_FROM_UNDERLYING_ACT

    def __post_init__(self) -> None:
        for field_name in (
            "source_instruction_id",
            "source_statute_id",
            "underlying_statute_id",
            "underlying_section",
            "first_subsection",
            "last_subsection",
            "source_witness",
            "underlying_source_witness",
            "rule_id",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise TypeError(
                    f"USCodificationBodyPayload.{field_name} must be a non-blank str"
                )
        if type(self.payload) is not IRNode or self.payload.kind is not IRNodeKind.CONTENT:
            raise TypeError(
                "USCodificationBodyPayload.payload must be a CONTENT IRNode"
            )
        if len(self.payload.children) != 1:
            raise ValueError(
                "USCodificationBodyPayload.payload must carry one SECTION child"
            )
        section = self.payload.children[0]
        if section.kind is not IRNodeKind.SECTION or not section.label or not section.text:
            raise ValueError(
                "USCodificationBodyPayload.payload SECTION child must carry a label and body"
            )
        if section.label.casefold() != self.payload_section.casefold():
            raise ValueError(
                "USCodificationBodyPayload payload section does not match source witness"
            )

    @property
    def payload_section(self) -> str:
        """The created USC section label carried by the typed payload."""

        return self.payload.children[0].label or ""

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "source_instruction_id": self.source_instruction_id,
            "source_statute_id": self.source_statute_id,
            "underlying_statute_id": self.underlying_statute_id,
            "underlying_section": self.underlying_section,
            "first_subsection": self.first_subsection,
            "last_subsection": self.last_subsection,
            "source_witness": self.source_witness,
            "underlying_source_witness": self.underlying_source_witness,
            "payload": self.payload.to_jsonable_dict(),
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


def _parse_codification_text_reference(
    text: str,
    *,
    source_instruction_id: str,
) -> USCodificationTextReference | None:
    """Parse one bounded source-to-source codification production."""

    range_match = _CODIFICATION_TEXT_RANGE_RE.search(text)
    new_section_match = _CODIFICATION_NEW_SECTION_RE.search(text)
    if range_match is None or new_section_match is None:
        return None
    citation = _CODIFICATION_TEXT_CITATION_RE.search(
        text,
        range_match.end(),
        min(len(text), range_match.end() + 500),
    )
    heading_match = _CODIFICATION_HEADING_RE.search(
        text,
        new_section_match.start(),
        min(len(text), new_section_match.end() + 500),
    )
    if citation is None or heading_match is None:
        return None
    heading = " ".join((heading_match.group("heading") or "").split())
    heading_section = _SECTION_CATCHLINE_PREFIX_RE.match(heading)
    new_section = new_section_match.group("section") or ""
    if heading_section is None or heading_section.group("num").casefold() != new_section.casefold():
        return None
    return USCodificationTextReference(
        source_instruction_id=source_instruction_id,
        source_text=text,
        new_section=new_section,
        underlying_statute_id=(
            f"PL {citation.group('congress')}-{citation.group('number')}"
        ),
        underlying_section=range_match.group("section") or "",
        first_subsection=range_match.group("start") or "",
        last_subsection=range_match.group("end") or "",
        heading=heading,
    )


def extract_codification_text_references(
    data: bytes,
) -> tuple[USCodificationTextReference, ...]:
    """Extract source-owned codification body references from one Public Law."""

    root = _parse_uslm_xml(data)
    main = root.find(".//u:main", _NS)
    if main is None:
        return ()
    references: list[USCodificationTextReference] = []
    seen: set[tuple[str, str, str, str]] = set()
    for section in main.iter():
        if _localname(section.tag) != "section":
            continue
        for unit_id, unit, *_rest in _iter_instruction_units(section):
            raw_text = _text_of(unit)
            instruction_id = unit_id or unit.get("identifier") or unit.get("id") or ""
            if not instruction_id:
                continue
            reference = _parse_codification_text_reference(
                raw_text,
                source_instruction_id=instruction_id,
            )
            if reference is None:
                continue
            key = (
                instruction_id,
                reference.new_section,
                reference.underlying_statute_id,
                reference.underlying_section,
            )
            if key in seen:
                continue
            seen.add(key)
            references.append(reference)
    return tuple(references)


def build_codification_body_payload(
    reference: USCodificationTextReference,
    *,
    source_statute_id: str,
    underlying_data: bytes,
) -> USCodificationBodyPayload | None:
    """Build one exact typed payload from a cited underlying Act section."""

    root = _parse_uslm_xml(underlying_data)
    candidates: list[ET.Element] = []
    for section in root.iter():
        if _localname(section.tag) != "section":
            continue
        num = next(
            (child for child in section if _localname(child.tag) == "num"),
            None,
        )
        if num is not None and (num.get("value") or "").strip().casefold() == reference.underlying_section.casefold():
            candidates.append(section)
    if len(candidates) != 1:
        return None
    section = candidates[0]
    direct_subsections = tuple(
        child
        for child in section
        if _localname(child.tag) == "subsection"
    )
    label_elements: list[ET.Element] = []
    for subsection in direct_subsections:
        label = next(
            (child for child in subsection if _localname(child.tag) == "num"),
            None,
        )
        if label is None:
            return None
        label_elements.append(label)
    label_values = tuple((label.get("value") or "").strip() for label in label_elements)
    if any(not label for label in label_values):
        return None
    start = reference.first_subsection.casefold()
    end = reference.last_subsection.casefold()
    try:
        start_index = next(i for i, label in enumerate(label_values) if label.casefold() == start)
        end_index = next(i for i, label in enumerate(label_values) if label.casefold() == end)
    except StopIteration:
        return None
    if start_index > end_index:
        return None
    selected_elements = direct_subsections[start_index : end_index + 1]
    selected_nodes: list[IRNode] = []
    for subsection in selected_elements:
        node = _quoted_structural_payload_node(
            subsection,
            prune_unclassified_sidenotes=True,
        )
        if node is None or not node.label or not node.text:
            return None
        selected_nodes.append(node)
    body_text = " ".join(node.text for node in selected_nodes).strip()
    if not body_text:
        return None
    section_node = IRNode(
        kind=IRNodeKind.SECTION,
        label=reference.new_section,
        text=body_text,
        children=tuple(selected_nodes),
    )
    payload = IRNode(
        kind=IRNodeKind.CONTENT,
        text=f"{reference.heading} {body_text}",
        children=(section_node,),
    )
    underlying_witness = " ".join("".join(section.itertext()).split())[:400]
    return USCodificationBodyPayload(
        source_instruction_id=reference.source_instruction_id,
        source_statute_id=source_statute_id,
        underlying_statute_id=reference.underlying_statute_id,
        underlying_section=reference.underlying_section,
        first_subsection=reference.first_subsection,
        last_subsection=reference.last_subsection,
        source_witness=reference.source_text,
        underlying_source_witness=underlying_witness,
        payload=payload,
    )


def _cross_act_effective_date_matches(
    text: str,
) -> tuple[tuple[str, str, str], ...]:
    """Parse one bounded cross-act commencement production at a time."""
    matches: list[tuple[str, str, str]] = []
    for prefix in _CROSS_ACT_EFFECTIVE_DATE_PREFIX_RE.finditer(text):
        citation = _CROSS_ACT_CITATION_RE.search(text, prefix.end(), prefix.end() + 300)
        if citation is None:
            continue
        matches.append(
            (
                prefix.group("title"),
                citation.group("congress"),
                citation.group("number"),
            )
        )
    return tuple(matches)


def cross_act_effective_date_references(text: str) -> tuple[tuple[str, str], ...]:
    """Return cited ``(Public Law id, title token)`` temporal dependencies.

    This is a source-language parser helper, not replay authority. Callers must
    prove each returned key with the cited Public Law's own title-level effective
    date before passing it to :func:`lower_plaw_amendatory`.
    """
    seen: set[tuple[str, str]] = set()
    for title, congress, number in _cross_act_effective_date_matches(text):
        seen.add(
            (
                f"PL {congress}-{number}",
                title.upper(),
            )
        )
    return tuple(sorted(seen))


def extract_cross_act_effective_date_references(data: bytes) -> tuple[tuple[str, str], ...]:
    """Parse cross-act commencement citations from amendatory source sections.

    Quoted statutory payloads are excluded from the scan, so a phrase inside new
    law text cannot become a temporal scope for the enclosing amendment.
    """
    root = _parse_uslm_xml(data)
    main = root.find(".//u:main", _NS)
    if main is None:
        return ()
    parent_of: dict[ET.Element, ET.Element | None] = {main: None}
    for parent in main.iter():
        for child in parent:
            parent_of[child] = parent
    refs: set[tuple[str, str]] = set()
    for section in main.iter():
        if _localname(section.tag) != "section":
            continue
        if _is_inside_quoted_content(section, parent_of):
            continue
        refs.update(cross_act_effective_date_references(_text_of(section)))
    return tuple(sorted(refs))


def extract_public_law_title_effective_date(data: bytes, *, title_token: str) -> str:
    """Return one explicit title-level effective date from a cited Public Law.

    The witness must be inside the named ``<title>`` and state that the title (or
    its amendments) ``shall take effect`` on a concrete date. Multiple distinct
    dates are treated as ambiguous and return ``""`` rather than being ordered by
    XML position.
    """
    root = _parse_uslm_xml(data)
    wanted = title_token.strip().upper()
    dates: set[str] = set()
    for title in root.findall(".//u:title", _NS):
        num_node = title.find("u:num", _NS)
        number = (
            num_node.get("value", "")
            if num_node is not None
            else ""
        ).strip().upper()
        if not number and num_node is not None:
            number = "".join(num_node.itertext()).strip().upper()
        if number != wanted:
            continue
        for section in title.iter():
            if _localname(section.tag) != "section":
                continue
            text = _text_of(section)
            lowered = text.lower()
            if "this title" not in lowered or "take effect" not in lowered:
                continue
            parsed = _parse_effective_date(text, "")
            if parsed:
                dates.add(parsed)
    return next(iter(dates)) if len(dates) == 1 else ""

_LEGAL_PERIOD_NUMBER_WORDS = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
}

# An ancestor "Effective Date; Sunset" paragraph may describe an expiry for a set
# of sibling amendatory subsections.  We capture the prose "effective on the date
# that is N year(s)/month(s)/day(s) after the date of enactment of this Act" as
# the *expires* value.
_SUNSET_AFTER_ENACTMENT_RE = re.compile(
    r"effective\s+(?:(?:on|as\s+of)\s+)?(?:the\s+date\s+that\s+is\s+)?"
    r"(?P<n>\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
    r"eighteen|nineteen|twenty)\s+(?P<unit>year|month|day)s?\s+after\s+"
    r"(?:the\s+date\s+of\s+(?:the\s+)?enactment\s+of\s+this\s+Act)",
    re.IGNORECASE,
)
_SUNSET_ABSOLUTE_RE = re.compile(
    r"effective\s+(?:on\s+)?(?P<month>[A-Z][a-z]+)\s+(?P<day>\d{1,2}),?\s+(?P<year>\d{4})",
    re.IGNORECASE,
)

_MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}


def _add_calendar_delta(start: date, n: int, unit: str) -> date:
    """Add a calendar delta (year/month/day) without dateutil."""
    if unit == "day":
        return start + timedelta(days=n)
    if unit == "month":
        total_months = (start.month - 1) + n
        new_year = start.year + total_months // 12
        new_month = total_months % 12 + 1
        last_day = calendar.monthrange(new_year, new_month)[1]
        return date(new_year, new_month, min(start.day, last_day))
    if unit == "year":
        new_year = start.year + n
        try:
            return date(new_year, start.month, start.day)
        except ValueError:
            return date(new_year, start.month, start.day - 1)
    return start


def _build_date_or_none(year: int, month: int, day: int) -> date | None:
    """Build a ``date`` from year/month/day components or return ``None`` when invalid.

    Three effective/sunset parsers build a date from regex-captured year/month/day
    components that may over-match (Feb 30, day 0, month 13). Returning ``None`` is
    the parsers' "regex-over-matched, no real date" signal that callers translate
    into ``""`` themselves; this helper owns that single recovery shape instead of
    triplicating the ``try/except`` (AGENTS.md §2.6).
    """
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _parse_iso_date_or_none(enacted: str) -> date | None:
    """Parse ``YYYY-MM-DD`` to ``date`` or return ``None`` when malformed.

    Same rule-of-three collapse as :func:`_build_date_or_none` for the enacted-
    date-anchored effective/sunset parsers (AGENTS.md §2.6).
    """
    try:
        return datetime.strptime(enacted, "%Y-%m-%d").date()
    except ValueError:
        return None


def _parse_legal_period_count(raw: str) -> int | None:
    """Parse a bounded cardinal period count from enacted drafting prose.

    Effective-date clauses use both digits (``2 years``) and ordinary cardinal
    words (``two years`` / ``a year``).  The closed vocabulary is deliberate:
    an unrecognised phrase remains an unresolved pending condition instead of
    being guessed or silently treated as an immediate date.
    """
    stripped = raw.strip().lower()
    if stripped.isdigit():
        return int(stripped)
    return _LEGAL_PERIOD_NUMBER_WORDS.get(stripped)


# ---------------------------------------------------------------------------
# PLAW short-title metadata scope
# ---------------------------------------------------------------------------

# "To amend title 11, United States Code, ...", "to amend titles 11, 13, and 15 ..."
_PLAW_TITLE_SCOPE_RE = re.compile(
    r"\btitles?\s+(?P<items>\d+(?:[,\s]+(?:and\s+)?\d+)*)\b"
    r"(?:\s*,?\s+United\s+States\s+Code)?",
    re.IGNORECASE,
)


def _plaw_usc_title_scope(root: ET.Element) -> str:
    """Return a single USC title number named in the PLAW's dc:title preamble.

    The enacted short-title preamble is an authoritative source lane: "To amend
    title 38, United States Code, ...".  When it names exactly one title, that title
    can complete a bare "Section N(...)" amendatory target that lacks an explicit
    "of title N" or sidenote classification ref.  Multiple titles or no title makes
    the scope ambiguous and returns "", refusing the fallback.

    Accepts the already-parsed PLAW root (``lower_plaw_amendatory`` parses the data
    once via ``_parse_uslm_xml`` before this helper is reached).  Re-parsing ``data``
    here would re-raise the same ``ET.ParseError`` and mask it behind a silent ``""``
    return — an invariant-masking broad catch (AGENTS.md §1.10).  By taking the
    parsed root we never reach the catch path: malformed XML fails loudly at the
    caller's parse, propagating the typed ``ET.ParseError`` instead of silently
    disabling the metadata-title fallback behind an empty string.
    """
    ns = {"dc": "http://purl.org/dc/elements/1.1/"}
    title_text = root.findtext(".//dc:title", namespaces=ns) or ""
    seen: set[int] = set()
    for m in _PLAW_TITLE_SCOPE_RE.finditer(title_text):
        items = re.split(r"[,\s]+(?:and\s+)?", m.group("items"))
        for token in items:
            token = token.strip()
            if token.isdigit():
                seen.add(int(token))
    if len(seen) == 1:
        return str(seen.pop())
    return ""


# ---------------------------------------------------------------------------
# Effective-date extraction
# ---------------------------------------------------------------------------


def _has_effective_date_phrase(text: str) -> bool:
    """True when ``text`` contains a recognizable effective-date drafting phrase."""
    lowered = text.lower()
    if "effective" not in lowered and "take effect" not in lowered:
        return False
    return (
        _EFFECTIVE_OR_TAKE_EFFECT_AFTER_RE.search(text) is not None
        # lawvm-regex: owning_parser amendatory effective-date drafting-form recognizer (this module is the PL amendatory owning parser)
        or _EFFECTIVE_UPON_EXPIRATION_RE.search(text) is not None
        or _EFFECTIVE_OR_TAKE_EFFECT_ON_RE.search(text) is not None
        # lawvm-regex: owning_parser amendatory effective-date drafting-form recognizer
        or _EFFECTIVE_ON_ENACTMENT_WITH_APPLY_RE.search(text) is not None
        or _EFFECTIVE_ABSOLUTE_RE.search(text) is not None
        or _LOCAL_EFFECTIVE_DATE_REFERENCE_RE.search(text) is not None
        or _APPLICATION_BEGINNING_SCOPE_RE.search(text) is not None
    )


def _parse_applicability_at_enactment_scope(
    text: str,
) -> _ApplicabilityAtEnactmentScope | None:
    """Parse a typed applicability clause that leaves text in force at enactment.

    ``Effective Date`` is often only a heading for a case/application rule.  A
    clause that says the amendments ``shall apply`` to matters keyed to the
    enactment date does not establish a later text-effective date.  This helper
    is deliberately conservative: an explicit ``take effect`` or parseable
    future-effective phrase wins and the caller retains the existing pending
    condition instead of guessing.
    """
    lowered = text.lower()
    if "shall apply" not in lowered:
        return None
    if "take effect" in lowered or _has_effective_date_phrase(text):
        return None
    head_match = _APPLICABILITY_AT_ENACTMENT_HEAD_RE.search(text)
    if head_match is None or _APPLICABILITY_AT_ENACTMENT_DATE_RE.search(text) is None:
        return None
    scope_kind = head_match.group("scope_kind").lower()
    if scope_kind == "section":
        normalized_scope_kind: Literal["section", "Act"] = "section"
    elif scope_kind == "act":
        normalized_scope_kind = "Act"
    else:
        return None
    return _ApplicabilityAtEnactmentScope(
        source_text=text,
        scope_kind=normalized_scope_kind,
    )


def _parse_after_enactment_match(m: re.Match[str], enacted: str) -> str:
    """Return ISO date for a "N unit(s) after (base/enactment)" regex match."""
    n = _parse_legal_period_count(m.group("n"))
    if n is None:
        return ""
    unit = m.group("unit").lower()
    if m.group("base_year") is not None:
        month = _MONTHS.get(m.group("base_month").lower())
        if month is None:
            return ""
        base_date = _build_date_or_none(
            int(m.group("base_year")), month, int(m.group("base_day"))
        )
        if base_date is None:
            return ""
        return _add_calendar_delta(base_date, n, unit).isoformat()
    if not enacted:
        return ""
    base_date = _parse_iso_date_or_none(enacted)
    if base_date is None:
        return ""
    return _add_calendar_delta(base_date, n, unit).isoformat()


def _cross_act_effective_date(
    text: str,
    cross_act_effective_dates: Mapping[tuple[str, str], str] | None,
) -> str:
    if not cross_act_effective_dates:
        return ""
    matches = _cross_act_effective_date_matches(text)
    if not matches:
        return ""
    resolved = tuple(
        cross_act_effective_dates.get(
            (f"PL {congress}-{number}", title.upper()), ""
        )
        for title, congress, number in matches
    )
    if not resolved or any(not value for value in resolved):
        return ""
    unique = set(resolved)
    return next(iter(unique)) if len(unique) == 1 else ""


def _parse_effective_date(
    text: str,
    enacted: str,
    cross_act_effective_dates: Mapping[tuple[str, str], str] | None = None,
) -> str:
    """Return an ISO effective date if ``text`` carries a future-effective prefix.

    Recognises "Effective on the date that is N year(s)/month(s)/day(s) after the
    date of enactment of this Act" plus a fixed absolute date. Returns "" when no
    date phrase is found.
    """
    application_beginning_match = _APPLICATION_BEGINNING_SCOPE_RE.search(text)
    if application_beginning_match is not None:
        month = _MONTHS.get(application_beginning_match.group("month").lower())
        if month is None:
            return ""
        parsed = _build_date_or_none(
            int(application_beginning_match.group("year")),
            month,
            int(application_beginning_match.group("day")),
        )
        return parsed.isoformat() if parsed else ""
    lowered = text.lower()
    if "effective" not in lowered and "take effect" not in lowered:
        return ""
    cross_act_date = _cross_act_effective_date(text, cross_act_effective_dates)
    if cross_act_date:
        return cross_act_date
    m = _EFFECTIVE_OR_TAKE_EFFECT_AFTER_RE.search(text)
    if m is not None:
        return _parse_after_enactment_match(m, enacted)
    # lawvm-regex: owning_parser amendatory effective-date drafting-form recognizer
    m = _EFFECTIVE_UPON_EXPIRATION_RE.search(text)
    if m is not None:
        # "upon the expiration of the N-unit period beginning on X" resolves to
        # the same date as "N units after X" (the period's last day is the day
        # before, and the amendment is in force upon its expiration — i.e. X+N).
        return _parse_after_enactment_match(m, enacted)
    if (
        # lawvm-regex: owning_parser amendatory effective-date drafting-form recognizer
        _EFFECTIVE_OR_TAKE_EFFECT_ON_RE.search(text) is not None
        or _EFFECTIVE_ON_ENACTMENT_WITH_APPLY_RE.search(text) is not None
    ):
        if not enacted:
            return ""
        parsed = _parse_iso_date_or_none(enacted)
        return parsed.isoformat() if parsed else ""
    m = _EFFECTIVE_ABSOLUTE_RE.search(text)
    if m is not None:
        month = _MONTHS.get(m.group("month").lower())
        if month is None:
            return ""
        parsed = _build_date_or_none(
            int(m.group("year")), month, int(m.group("day"))
        )
        return parsed.isoformat() if parsed else ""
    return ""


def _is_sunset_language(text: str) -> bool:
    """True when ``text`` resolves an expiry/sunset rather than a mere effective date."""
    lowered = text.lower()
    return any(
        term in lowered
        for term in (
            "sunset",
            "expir",
            "repeal",
            "cease",
            "terminate",
        )
    )


def _has_sunset_expiry_phrase(text: str) -> bool:
    """True when ``text`` contains a recognizable sunset/expiry date phrase."""
    lowered = text.lower()
    if "sunset" not in lowered and "effective" not in lowered:
        return False
    if not _is_sunset_language(text):
        return False
    return (
        _SUNSET_AFTER_ENACTMENT_RE.search(text) is not None
        or _SUNSET_ABSOLUTE_RE.search(text) is not None
    )


def _parse_sunset_expiry(text: str, enacted: str) -> str:
    """Return the sunset date prose describes, as ISO, or "".

    Recognises "effective on the date that is N year(s)/month(s)/day(s) after the
    date of enactment of this Act" and absolute forms.
    """
    if not _is_sunset_language(text):
        return ""
    m = _SUNSET_AFTER_ENACTMENT_RE.search(text)
    if m is not None:
        n = _parse_legal_period_count(m.group("n"))
        if n is None:
            return ""
        unit = m.group("unit").lower()
        if not enacted:
            return ""
        base_date = _parse_iso_date_or_none(enacted)
        if base_date is None:
            return ""
        return _add_calendar_delta(base_date, n, unit).isoformat()
    m = _SUNSET_ABSOLUTE_RE.search(text)
    if m is not None:
        month = _MONTHS.get(m.group("month").lower())
        if month is None:
            return ""
        parsed = _build_date_or_none(
            int(m.group("year")), month, int(m.group("day"))
        )
        return parsed.isoformat() if parsed else ""
    return ""


def _paragraph_label(elem: ET.Element) -> str | None:
    """Return the printed num label of a paragraph/subsection (e.g. ``(a)``), or None."""
    num = elem.find("u:num", _NS)
    if num is not None and num.text:
        return num.text.strip()
    return None


def _ancestor_of_kind(
    elem: ET.Element, kind: str, xml_parent_of: dict[ET.Element, ET.Element | None]
) -> ET.Element | None:
    """Nearest ancestor of ``elem`` (including ``elem`` itself) whose tag is ``kind``."""
    current: ET.Element | None = elem
    while current is not None:
        if _localname(current.tag) == kind:
            return current
        current = xml_parent_of.get(current)
    return None


def _label_key(label: str) -> tuple[str, ...]:
    """Sortable token key for paragraph labels."""
    return tuple(label.lower())


def _label_token(label: str) -> str:
    """Strip surrounding parentheses/dashes from a printed label (e.g. ``(a)`` -> ``a``)."""
    return label.strip("().- \t")


# Module-scope regex for the "subsections (a) through (e)" range form used by
# sibling sunset/effective-scope collectors. Hoisted per AGENTS.md §2.4
# backtracking discipline — the two scope collectors are called per PLAW section
# and the pattern was duplicated at both call sites.
_SIBLING_SCOPE_RANGE_RE = re.compile(
    r"(?P<kind>subsections?|paragraphs?|subparagraphs?|clauses?)\s+"
    r"\((?P<start>[0-9A-Za-z]+)\)(?:\s+through\s+\((?P<end>[0-9A-Za-z]+)\))?",
    re.IGNORECASE,
)


def _collect_sibling_sunset_scopes(
    section: ET.Element,
    parent_of: dict[ET.Element, ET.Element | None],
    xml_parent_of: dict[ET.Element, ET.Element | None],
) -> dict[ET.Element, str]:
    """Map amendatory leaf units to any sibling 'Effective Date; Sunset' expiry text.

    Some PLAW sections contain one paragraph that says "the amendments made by
    subsections (a) through (e) ... sunset on <date>" while the actual amendatory
    leaves sit in subsections (a)-(e). This helper scans for such meta paragraphs,
    parses the expiry phrase, and stores the raw expiry text against the sibling
    leaf units that fall within the named range.

    The range is resolved at the named kind level: a temporal subparagraph that
    names "subsections (a) through (e)" covers subsections that are siblings of
    the nearest subsection ancestor, not every container labelled "a" elsewhere
    in the section (#83).
    """
    scopes: dict[ET.Element, str] = {}
    unit_tags = {"subsection", "paragraph", "subparagraph", "clause"}

    for sibling in section.iter():
        if _localname(sibling.tag) not in unit_tags:
            continue
        # Skip statutory text being inserted via <quotedContent>/<quotedText>:
        # those are the new law's text, not a PLAW provision (effective date,
        # sunset, application). Their use of "this section" / "effective date"
        # is statutory, not a temporal scope of the amending instruction.
        if _is_inside_quoted_content(sibling, xml_parent_of):
            continue
        shallow = _shallow_text(sibling, exclude=_amendatory_unit_children(sibling))
        if not _has_sunset_expiry_phrase(shallow):
            continue
        # Only consider units that themselves contain no amendingAction — true
        # temporal/meta paragraphs like "(f)(1) Effective date".
        if any(_localname(a.tag) == "amendingAction" for a in sibling.iter()):
            continue
        expiry_text = shallow
        range_match = _SIBLING_SCOPE_RANGE_RE.search(shallow)
        if range_match is None:
            continue
        kind = range_match.group("kind").rstrip("s").lower()
        start_label = range_match.group("start")
        end_label = range_match.group("end") or start_label
        start_key = _label_key(start_label)
        end_key = _label_key(end_label)
        ancestor = _ancestor_of_kind(sibling, kind, xml_parent_of)
        if ancestor is None:
            continue
        scope_parent = xml_parent_of.get(ancestor)

        for leaf, _ in list(parent_of.items()):
            leaf_ancestor = _ancestor_of_kind(leaf, kind, xml_parent_of)
            if leaf_ancestor is None or leaf_ancestor is ancestor:
                continue
            if xml_parent_of.get(leaf_ancestor) != scope_parent:
                continue
            label = _paragraph_label(leaf_ancestor)
            if label is None:
                continue
            clean = _label_token(label)
            if not clean:
                continue
            key = _label_key(clean)
            if start_key <= key <= end_key:
                scopes[leaf] = expiry_text
    return scopes


# Section-level effective-date scope ("The amendments made by this section ...") applies
# to every amendatory unit in the same PLAW section, even when no named kind/range is
# given. "This Act" scopes are treated the same way when the paragraph is a sibling of
# the amendatory leaves within one section.
#
# Routed through ``compile_classifier_regex`` (Wave 5 migration, regex review M4) so
# the backtracking lint and required-literal prefilter are enforced (AGENTS.md §2.4).
_SECTION_EFFECTIVE_SCOPE_RE = compile_classifier_regex(
    r"\bthis\s+(?:section|Act)\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.section_effective_scope_re",
)
# Route the narrow ``this subsection`` temporal-scope production through the
# classifier safety gate.  The enclosing-subsection walk below is the typed
# structural proof; this regex is only a bounded prefilter (§1.11/§2.4).
_SUBSECTION_EFFECTIVE_SCOPE_RE = compile_classifier_regex(
    r"\bamendments?\s+made\s+by\s+this\s+subsection\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.subsection_effective_scope_re",
)
# A paragraph-level conditional note can defer otherwise ordinary amendatory
# leaves without using the ``Effective Date`` heading vocabulary.  The phrase
# is admitted only as a structural scope witness; the operation remains pending
# until a later temporal phase proves commencement.
_NO_FORCE_EFFECT_SCOPE_RE = compile_classifier_regex(
    r"\bthis\s+paragraph\s+shall\s+have\s+no\s+force\s+or\s+effect\s+until\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.no_force_or_effect_scope",
)

# USLM tags that wrap statutory text being inserted/amended by an amendatory
# instruction.  A ``<subsection>`` inside one of these is the new law's text,
# not a PLAW-section provision (effective date, sunset, etc.); collecting it as
# an effective/sunset scope would mis-attribute the statutory text's "this
# section" / "effective date" phrases to the amendment instruction.
_QUOTED_TEXT_TAGS = frozenset({"quotedContent", "quotedText"})


def _is_inside_quoted_content(
    elem: ET.Element,
    xml_parent_of: dict[ET.Element, ET.Element | None],
) -> bool:
    """True when ``elem`` is a descendant of a ``quotedContent``/``quotedText`` element.

    Such elements contain the statutory text the amendment inserts — not the
    PLAW's own provisions (effective date, sunset, application). Their text may
    use "this section" and "effective date" in the *statutory* sense, which
    must not be read as the PLAW's temporal scope.
    """
    ancestor = xml_parent_of.get(elem)
    while ancestor is not None:
        if _localname(ancestor.tag) in _QUOTED_TEXT_TAGS:
            return True
        ancestor = xml_parent_of.get(ancestor)
    return False


def _collect_sibling_effective_scopes(
    section: ET.Element,
    parent_of: dict[ET.Element, ET.Element | None],
    xml_parent_of: dict[ET.Element, ET.Element | None],
) -> dict[ET.Element, str]:
    """Map amendatory leaf units to sibling 'Effective Date' scope text.

    Temporary acts often place one "Effective Date" paragraph next to the
    amendatory leaves (e.g. "The amendments made by subsections (a) through (e)
    shall take effect on the date on which ...").  When that paragraph does not
    reduce to a concrete ISO date, the leaves inherit the raw scope text so the
    temporal layer can mark the operation as pending a condition instead of
    guessing an immediate effective date.

    The range is resolved at the named kind level, so a temporal subparagraph that
    names "subsections (a) through (e)" covers subsection siblings of the nearest
    subsection ancestor rather than every container labelled "a" elsewhere in
    the section (#83).

    Falls back to section-level scopes: an "Effective Date" paragraph that says
    "The amendments made by this section ..." (or "... this Act ...") without a
    named range covers all amendatory leaf units in the same section.
    """
    scopes: dict[ET.Element, str] = {}
    unit_tags = {"subsection", "paragraph", "subparagraph", "clause"}

    for sibling in section.iter():
        if _localname(sibling.tag) not in unit_tags:
            continue
        # Skip statutory text being inserted via <quotedContent>/<quotedText>:
        # those are the new law's text, not a PLAW provision (effective date,
        # sunset, application). Their use of "this section" / "effective date"
        # is statutory, not a temporal scope of the amending instruction.
        if _is_inside_quoted_content(sibling, xml_parent_of):
            continue
        shallow = _shallow_text(sibling, exclude=_amendatory_unit_children(sibling))
        lowered = shallow.lower()
        no_force_match = _NO_FORCE_EFFECT_SCOPE_RE.search(shallow)
        application_beginning_match = _APPLICATION_BEGINNING_SCOPE_RE.search(shallow)
        if (
            "effective date" not in lowered
            and no_force_match is None
            and application_beginning_match is None
        ):
            continue
        # ``Effective Date`` can be an applicability heading rather than a
        # delayed commencement rule.  When the typed source says the section's
        # amendments apply to matters keyed to enactment, leave the amendatory
        # leaves at their ordinary enacted status.  Other applicability prose
        # remains on the existing pending path until its date is proven.
        if _parse_applicability_at_enactment_scope(_text_of(sibling)) is not None:
            continue
        # Only consider units that themselves contain no amendingAction — true
        # temporal/meta paragraphs like "(f)(1) Effective date".
        if any(_localname(a.tag) == "amendingAction" for a in sibling.iter()):
            continue
        if no_force_match is not None:
            scope_ancestor = _ancestor_of_kind(sibling, "paragraph", xml_parent_of)
            if scope_ancestor is None:
                continue
            for leaf, _ in list(parent_of.items()):
                if leaf in scopes:
                    continue
                if (
                    _ancestor_of_kind(leaf, "paragraph", xml_parent_of)
                    is scope_ancestor
                ):
                    scopes[leaf] = shallow
            continue
        range_match = _SIBLING_SCOPE_RANGE_RE.search(shallow)
        if range_match is not None:
            kind = range_match.group("kind").rstrip("s").lower()
            start_label = range_match.group("start")
            end_label = range_match.group("end") or start_label
            start_key = _label_key(start_label)
            end_key = _label_key(end_label)
            ancestor = _ancestor_of_kind(sibling, kind, xml_parent_of)
            if ancestor is None:
                continue
            scope_parent = xml_parent_of.get(ancestor)

            for leaf, _ in list(parent_of.items()):
                if leaf in scopes:
                    continue
                leaf_ancestor = _ancestor_of_kind(leaf, kind, xml_parent_of)
                if leaf_ancestor is None or leaf_ancestor is ancestor:
                    continue
                if xml_parent_of.get(leaf_ancestor) != scope_parent:
                    continue
                label = _paragraph_label(leaf_ancestor)
                if label is None:
                    continue
                clean = _label_token(label)
                if not clean:
                    continue
                key = _label_key(clean)
                if start_key <= key <= end_key:
                    scopes[leaf] = shallow
            continue

        # A subsection-local effective-date paragraph may use the singular
        # ``this subsection`` form instead of naming a range.  Resolve it to
        # amendatory units whose nearest subsection ancestor is the paragraph's
        # own enclosing subsection.  This preserves the source's structural
        # boundary and avoids treating the phrase as a section-wide scope.
        if _SUBSECTION_EFFECTIVE_SCOPE_RE.search(shallow) is not None:
            scope_ancestor = _ancestor_of_kind(sibling, "subsection", xml_parent_of)
            if scope_ancestor is None:
                continue
            for leaf, _ in list(parent_of.items()):
                if leaf in scopes:
                    continue
                if _ancestor_of_kind(leaf, "subsection", xml_parent_of) is scope_ancestor:
                    scopes[leaf] = shallow
            continue

        # Section-level fallback: "amendments made by this section" or
        # "amendments made by this Act" covers every amendatory unit in this section.
        if _SECTION_EFFECTIVE_SCOPE_RE.search(shallow) is not None:
            for leaf, _ in list(parent_of.items()):
                if leaf not in scopes:
                    scopes[leaf] = shallow
    return scopes


def _section_applicability_at_enactment_scope(
    section: ET.Element,
    xml_parent_of: dict[ET.Element, ET.Element | None] | None = None,
) -> _ApplicabilityAtEnactmentScope | None:
    """Return whether one non-amendatory sibling owns the enactment applicability rule.

    The section-level form names ``this section``/``this Act`` and therefore
    covers every amendatory leaf in this PLAW section.  Range-limited clauses
    are intentionally not admitted here; they stay on the conservative pending
    path until a typed range carrier is available.
    """
    unit_tags = {"subsection", "paragraph", "subparagraph", "clause"}
    if xml_parent_of is None:
        xml_parent_of = {section: None}
        for parent in section.iter():
            for child in parent:
                xml_parent_of[child] = parent
    for sibling in section.iter():
        if _localname(sibling.tag) not in unit_tags:
            continue
        if _is_inside_quoted_content(sibling, xml_parent_of):
            continue
        if any(_localname(a.tag) == "amendingAction" for a in sibling.iter()):
            continue
        applicability_scope = _parse_applicability_at_enactment_scope(
            _text_of(sibling)
        )
        if applicability_scope is not None:
            return applicability_scope
    return None


# Act-structural effective-date scope ("SEC. 103. EFFECTIVE DATE.—The amendments
# made by this title shall take effect ..."): the scope phrase names an ACT
# container (title/subtitle/division/part/Act), not a sub-unit range. A ``part``
# container matters in military-justice subtitles where an effective-date section
# governs only one part (for example PL 117-81 §539C governs the §801 amendments
# in part 1). Routed through ``compile_classifier_regex`` like the sibling scope
# classifier (AGENTS.md §2.4).
_ACT_LEVEL_EFFECTIVE_SCOPE_RE = compile_classifier_regex(
    r"(?:amendments\s+made\s+by|provisions\s+of)\s+this\s+"
    r"(?P<kind>title|subtitle|division|part|Act)\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.act_level_effective_scope_re",
)


def _collect_act_level_effective_scopes(
    main: ET.Element,
    xml_parent_of: dict[ET.Element, ET.Element | None],
) -> dict[ET.Element, str]:
    """Map act-structure containers to their dedicated effective-date scope text.

    A modern act frequently carries a NON-amendatory section — "SEC. 103. EFFECTIVE
    DATE." — declaring when "the amendments made by this title" (or subtitle /
    division / Act) take effect. That scope lives OUTSIDE the amendatory sections, so
    the per-section chapeau/sibling collectors can never see it; without this lane
    the covered ops carry no effective date at all and are applied at enactment
    (#220: PL 112-211's titles I/II — statutorily effective a year+ after enactment —
    were replayed into the 2012 edition, the title35:2010→2012 premature-application
    class; PL 112-29 §35 is the same shape as an act-wide default).

    Returns ``{container_element: scope_text}`` where the container is the enclosing
    ``<title>``/``<subtitle>``/``<division>`` for "this title/subtitle/division", and
    ``main`` for "this Act" (scoped to the nearest ``<division>`` when the section
    sits inside one — in an omnibus act "this Act" denotes the division-act). A
    container claimed by MORE THAN ONE distinct scope section is dropped as ambiguous
    — never guess between competing effective-date declarations.
    """
    claims: dict[ET.Element, list[str]] = {}
    for section in main.iter():
        if _localname(section.tag) != "section":
            continue
        # Statutory text being inserted (quotedContent) may itself contain an
        # "effective date" section — that is the NEW LAW's text, not this act's
        # temporal scope.
        if _is_inside_quoted_content(section, xml_parent_of):
            continue
        # A true effective-date scope section performs no amendment itself.
        if any(_localname(a.tag) == "amendingAction" for a in section.iter()):
            continue
        text = _text_of(section)
        lowered = text.lower()
        # Require an actual TAKE-EFFECT declaration (or a parseable effective
        # phrase), not merely an "EFFECTIVE DATE"-titled APPLICABILITY section
        # ("The amendments made by this Act shall apply to any injury ...",
        # e.g. JASTA §7): applicability-only scopes do not defer the amendment.
        if "take effect" not in lowered and not _has_effective_date_phrase(text):
            continue
        # The scope phrase and the take-effect declaration must share a
        # SENTENCE: an implementation section whose text happens to contain
        # both "the provisions of this subtitle" and, sentences later, an
        # unrelated "shall take effect" (HERA §2132's notice-issuance clause)
        # is not a temporal scope over the container's amendments.
        m = None
        for sentence in re.split(r"(?<=[.;])\s+", text):
            sentence_lowered = sentence.lower()
            if (
                "take effect" not in sentence_lowered
                and not _has_effective_date_phrase(sentence)
            ):
                continue
            # lawvm-regex: owning_parser act-level effective scope-phrase recognizer
            m = _ACT_LEVEL_EFFECTIVE_SCOPE_RE.search(sentence)
            if m is not None:
                break
        if m is None:
            continue
        kind = m.group("kind").lower()
        container: ET.Element | None = None
        if kind == "act":
            container = main
            walk = xml_parent_of.get(section)
            while walk is not None:
                if _localname(walk.tag) == "division":
                    container = walk
                    break
                walk = xml_parent_of.get(walk)
        else:
            walk = xml_parent_of.get(section)
            while walk is not None:
                if _localname(walk.tag) == kind:
                    container = walk
                    break
                walk = xml_parent_of.get(walk)
        if container is None:
            continue
        claims.setdefault(container, []).append(text)
    return {
        container: texts[0]
        for container, texts in claims.items()
        if len(texts) == 1
    }


# ref href / prose chain into the pinned LegalAddress segment kinds. This MUST stay
# aligned with ``source_tree._USC_LADDER`` (the split convention a target path is
# located against): subsection→paragraph→subparagraph→clause→subclause→item→sub-item.
_USC_LEVELS = (
    "subsection",
    "paragraph",
    "subparagraph",
    "clause",
    "subclause",
    "item",
    "sub-item",
)
_LEVEL_SUBSECTION = 0
_LEVEL_PARAGRAPH = 1
_LEVEL_SUBPARAGRAPH = 2
_LEVEL_CLAUSE = 3
_LEVEL_SUBCLAUSE = 4
_LEVEL_ITEM = 5
_LEVEL_SUBITEM = 6

# Strict canonical roman numeral (lowercase), used to tell an ambiguous single
# letter (``i``/``v``/``x``/``l``/``c``/``d``/``m`` are BOTH subsection letters and
# roman clause numerals) apart by position rather than by isolated token form. The
# round-trip canonicality (only ``i``/``ii``/``iv``... accepted, not ``iiii``) MUST
# match ``source_tree._ROMAN_RE`` so a target path types a token by the SAME roman
# convention the subsection split uses to type the node it locates against.
_CANON_ROMAN_RE = re.compile(r"^m{0,4}(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})$")
_LOWER_ALPHA_RE = re.compile(r"^[a-z]+$")
_UPPER_ALPHA_RE = re.compile(r"^[A-Z]+$")


def _segment_level_candidates(label: str) -> tuple[int, ...]:
    """All USC ladder levels a bare positional ``label`` token can denote.

    Mirrors ``source_tree._marker_interpretations`` so a target-path segment is
    typed by the SAME convention the subsection split uses to type the node it is
    located against. A token is ambiguous when it can denote more than one level
    (``i`` = subsection-letter OR lowercase-roman clause); the descent walk in
    :func:`_type_usc_segment_chain` disambiguates by ladder position.
    """
    stripped = label.strip()
    # Digit-led (incl. compound "10A"/"51D") is always paragraph-level in USC.
    if stripped[:1].isdigit():
        return (_LEVEL_PARAGRAPH,)
    out: list[int] = []
    if _LOWER_ALPHA_RE.match(stripped) is not None:
        single = len(stripped) == 1
        doubled = len(stripped) == 2 and stripped[0] == stripped[1]
        is_roman = _CANON_ROMAN_RE.match(stripped) is not None
        if single:
            out.append(_LEVEL_SUBSECTION)
        if is_roman:
            out.append(_LEVEL_CLAUSE)
        if doubled:
            out.append(_LEVEL_ITEM)
    elif _UPPER_ALPHA_RE.match(stripped) is not None:
        single = len(stripped) == 1
        doubled = len(stripped) == 2 and stripped[0] == stripped[1]
        is_roman = _CANON_ROMAN_RE.match(stripped.lower()) is not None
        if single:
            out.append(_LEVEL_SUBPARAGRAPH)
        if is_roman:
            out.append(_LEVEL_SUBCLAUSE)
        if doubled:
            out.append(_LEVEL_SUBITEM)
    return tuple(out)


def _type_usc_segment_chain(labels: list[str], *, start_frontier: int = -1) -> list[tuple[str, str]]:
    """Type a run of bare positional ``labels`` as one strict USC ladder descent.

    A target address (and the ``in subsection (X)(Y)…`` anchor chain) is a single
    monotonic descent: each named sub-unit sits exactly one-or-more levels DEEPER
    than the one before it. So the level of each token is resolved against the
    running frontier (the deepest level placed so far), not by its isolated form —
    this is what fixes (1) leading single-roman letters (``983/i`` is subsection
    ``i``, NOT clause ``i``) and (2) out-of-ladder-order kinds (``i/2/D`` typed
    ``clause/paragraph/subparagraph`` instead of ``subsection/paragraph/subparagraph``).

    ``start_frontier`` is the deepest level already established by an inherited
    address prefix (``-1`` = only the section is fixed, so the first token may be a
    subsection). Tokens whose form does not name any known level are placed one
    level below the frontier WITHOUT inventing a label that is not present — the
    label text is preserved verbatim, only its (kind) is positional.
    """
    out: list[tuple[str, str]] = []
    frontier = start_frontier
    for label in labels:
        candidates = _segment_level_candidates(label)
        deeper = [lvl for lvl in candidates if lvl > frontier]
        if deeper:
            # Cleanest descent = the shallowest interpretation still below frontier.
            level = min(deeper)
        elif candidates:
            # No interpretation is below the frontier (the chain descended past this
            # token's natural level): keep descending by one rather than emit a path
            # that re-ascends, which could never match a split node.
            level = max(min(candidates), frontier + 1)
        else:
            # Unrecognised token form: one level deeper than the frontier.
            level = frontier + 1
        level = min(level, len(_USC_LEVELS) - 1)
        out.append((_USC_LEVELS[level], label.strip()))
        frontier = level
    return out


def _has_roman_ambiguous_subsection_head(address: LegalAddress) -> bool:
    """True when the address's FIRST sub-section segment is a roman-form letter.

    The source-tree subsection split flags a single roman-form subsection letter
    (``(i)``/``(v)``/``(x)``/...) as ambiguous between a new subsection and a clause
    and can mis-nest it, leaving a PHANTOM duplicate node at the same
    ``subsection:<roman>/...`` address (e.g. ``10 U.S.C. 284`` carries two
    ``subsection:i/...`` nodes after the split). Typing the target's leading ``(i)``
    as a subsection is correct for the real law, but a sub-section-scoped locate
    against the split would land on the phantom (first) node. This predicate lets a
    *precise-text* strike fall back to its match-text anchor (the strike's real
    locator) rather than risk that mislocation — it does NOT relax the path for
    whole-node ops, which genuinely need the located node.
    """
    for kind, label in address.path:
        if kind in ("title", "section"):
            continue
        # The first below-section segment decides the subsection identity.
        if kind != "subsection":
            return False
        clean = label.strip().lower()
        # Single letters that happen to be valid Roman numerals (c=100, d=500,
        # m=1000) are ordinary subsection labels in the USC; they are never the
        # small Roman clause numerals (i, v, x, ...) that trigger the phantom-
        # duplicate ambiguity. Keep the full ladder for d/c/m so the strike lands
        # in the right subsection instead of degrading to a whole-section match.
        if clean in ("c", "d", "m"):
            return False
        return _CANON_ROMAN_RE.match(clean) is not None
    return False


def _section_scoped(address: LegalAddress) -> LegalAddress:
    """Drop every below-section segment, leaving the bare ``title/section`` address."""
    head: list[tuple[str, str]] = []
    for kind, label in address.path:
        head.append((kind, label))
        if kind == "section":
            break
    return LegalAddress(path=tuple(head))


# ---------------------------------------------------------------------------
# Typed instruction + finding carriers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class USAmendatoryFinding:
    """Typed finding for an amendatory instruction we could not fully lower."""

    rule_id: str
    message: str
    statute_id: str
    instruction_id: str = ""
    target_phrase: str = ""
    target_href: str = ""
    raw_text: str = ""

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "message": self.message,
            "statute_id": self.statute_id,
            "instruction_id": self.instruction_id,
            "target_phrase": self.target_phrase,
            "target_href": self.target_href,
            "raw_text": self.raw_text,
        }


class USInstructionStatus(StrEnum):
    """Closed set of lowered-instruction outcomes.

    A ``StrEnum`` so existing string consumers (JSON dict keys, ``Counter``
    aggregation, test ``== "..."`` comparisons) keep working byte-for-byte while
    the value set is closed and dispatch can be made exhaustive.
    """

    ACCEPTED = "accepted"
    """Op present and target resolved on the proof title."""

    UNSUPPORTED = "unsupported"
    """Form not lowerable, or target unresolved (see ``finding``)."""

    NEEDS_REVIEW = "needs_review"
    """Lowered but the target/payload is partial, off-title, or corroboration-only."""


@dataclass(frozen=True)
class USAmendmentInstruction:
    """One lowered (or unlowered) amendatory instruction.

    ``instruction_status`` is a :class:`USInstructionStatus`: ``accepted`` (op
    present and target resolved), ``unsupported`` (form not lowerable; see
    ``finding``), or ``needs_review`` (lowered but the target or payload is
    partial / corroboration-only).
    """

    instruction_id: str
    instruction_status: USInstructionStatus
    witness_rule_id: str
    action: str = ""
    target_phrase: str = ""
    target_href: str = ""
    target_address: LegalAddress | None = None
    operation: LegalOperation | None = None
    # Additional ops a single instruction lowers to (a range redesignation lowers
    # to one RENUMBER per member). ``operation`` is the first/primary op; these are
    # the rest, materialized in the same source order.
    extra_operations: tuple[LegalOperation, ...] = ()
    finding: USAmendatoryFinding | None = None
    parse_witness: ParseWitness | None = None
    raw_text: str = ""

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "instruction_id": self.instruction_id,
            "instruction_status": self.instruction_status,
            "witness_rule_id": self.witness_rule_id,
            "action": self.action,
            "target_phrase": self.target_phrase,
            "target_href": self.target_href,
            "target_address": str(self.target_address) if self.target_address else "",
            "operation": _operation_jsonable(self.operation),
            # A single source instruction may lower to an atomic group or a
            # range/list of operations. Keep every member in the projection;
            # serializing only ``operation`` would make the emitted account
            # disagree with ``USAmendatoryReport.operations()`` (§1.8).
            "extra_operations": [
                _operation_jsonable(operation)
                for operation in self.extra_operations
            ],
            "finding": self.finding.to_jsonable() if self.finding else None,
            "parse_witness_rule_id": self.parse_witness.rule_id if self.parse_witness else "",
            "raw_text": self.raw_text,
        }


@dataclass(frozen=True, slots=True)
class USActSectionReferenceMapping:
    """Typed source mapping from an Act section label to its USC section.

    Public Law chapeaux sometimes say ``Section 6 of such Act`` while the
    codification ref on that same chapeau proves ``50 U.S.C. 98e``.  The
    lowerer carries this source-owned mapping to the dry-run comparison waist so
    an OLRC codification projection can be proved without asking a later phase
    to re-parse a leaf operation's raw text.
    """

    source_statute_id: str
    source_instruction_id: str
    source_text: str
    act_section: str
    target: LegalAddress
    # Source-owned association to the typed operations emitted from the same
    # amendatory unit.  The association is populated only when the instruction
    # identity is explicit and survives lowering; an empty tuple is an honest
    # projection-only mapping rather than permission to guess which sibling op
    # it describes.
    operation_ids: tuple[str, ...] = ()
    rule_id: str = RULE_ACT_SECTION_REFERENCE_MAPPING

    def __post_init__(self) -> None:
        for field_name, value in (
            ("source_statute_id", self.source_statute_id),
            ("source_instruction_id", self.source_instruction_id),
            ("source_text", self.source_text),
            ("act_section", self.act_section),
            ("rule_id", self.rule_id),
        ):
            if type(value) is not str or not value.strip() or value != value.strip():
                raise TypeError(
                    f"USActSectionReferenceMapping.{field_name} must be an exact "
                    "non-blank str"
                )
        if type(self.target) is not LegalAddress:
            raise TypeError(
                "USActSectionReferenceMapping.target must be an exact LegalAddress"
            )
        if self.target.leaf_kind() != "section":
            raise ValueError(
                "USActSectionReferenceMapping.target must end at a USC section"
            )
        operation_ids = tuple(dict.fromkeys(self.operation_ids))
        if any(
            type(operation_id) is not str or not operation_id.strip()
            for operation_id in operation_ids
        ):
            raise TypeError(
                "USActSectionReferenceMapping.operation_ids must contain non-blank strings"
            )
        object.__setattr__(self, "operation_ids", operation_ids)

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "source_statute_id": self.source_statute_id,
            "source_instruction_id": self.source_instruction_id,
            "source_text": self.source_text,
            "act_section": self.act_section,
            "target": str(self.target),
            "operation_ids": list(self.operation_ids),
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True)
class USAmendatoryReport:
    """Lowered candidate ops + typed findings + witness-anchored coverage for one law."""

    statute_id: str
    enacted: str
    title_targets: tuple[str, ...]
    instructions: tuple[USAmendmentInstruction, ...]
    findings: tuple[USAmendatoryFinding, ...] = ()
    reference_mappings: tuple[USActSectionReferenceMapping, ...] = ()
    technical_overrides: tuple[USAmendatoryTechnicalOverride, ...] = ()

    def operations(self) -> tuple[LegalOperation, ...]:
        out: list[LegalOperation] = []
        for i in self.instructions:
            if i.operation is not None:
                out.append(i.operation)
            out.extend(i.extra_operations)
        return tuple(out)

    def coverage(self) -> dict[str, Any]:
        total = len(self.instructions)
        lowered = sum(1 for i in self.instructions if i.operation is not None)
        candidate_operations = len(self.operations())
        accepted = unsupported = needs_review = 0
        for i in self.instructions:
            match i.instruction_status:
                case USInstructionStatus.ACCEPTED:
                    accepted += 1
                case USInstructionStatus.UNSUPPORTED:
                    unsupported += 1
                case USInstructionStatus.NEEDS_REVIEW:
                    needs_review += 1
                case _ as unreachable:
                    assert_never(unreachable)
        action_counts = Counter(i.action or "__none__" for i in self.instructions)
        witness_rule_counts = Counter(i.witness_rule_id for i in self.instructions)
        finding_rule_counts = Counter(f.rule_id for f in self.findings)
        return {
            "statute_id": self.statute_id,
            "enacted": self.enacted,
            "title_targets": sorted(self.title_targets),
            "instructions_total": total,
            "instructions_lowered": lowered,
            "instructions_accepted": accepted,
            "instructions_unsupported": unsupported,
            "instructions_needs_review": needs_review,
            "candidate_operations": candidate_operations,
            "action_counts": dict(sorted(action_counts.items())),
            "witness_rule_counts": dict(sorted(witness_rule_counts.items())),
            "finding_rule_counts": dict(sorted(finding_rule_counts.items())),
            "findings_total": len(self.findings),
            "reference_mappings_total": len(self.reference_mappings),
            "reference_mapping_operation_edge_count": sum(
                len(mapping.operation_ids) for mapping in self.reference_mappings
            ),
            "technical_overrides_total": len(self.technical_overrides),
            "replay_claims": False,
            "candidate_claims": True,
        }

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "jurisdiction": "us_federal",
            "report_kind": "amendatory_candidates",
            "truth_claim": "candidate_legal_operations_not_replayed",
            "replay_claims": False,
            "candidate_claims": True,
            "coverage": self.coverage(),
            "instructions": [i.to_jsonable() for i in self.instructions],
            "findings": [f.to_jsonable() for f in self.findings],
            "reference_mappings": [
                mapping.to_jsonable() for mapping in self.reference_mappings
            ],
            "technical_overrides": [
                override.to_jsonable() for override in self.technical_overrides
            ],
        }


def _stamp_instruction_provenance(
    instruction: USAmendmentInstruction, tag: str
) -> USAmendmentInstruction:
    """Carry a fan-out recognizer's rule onto every emitted member operation."""

    def stamp(op: LegalOperation | None) -> LegalOperation | None:
        if op is None:
            return None
        return _dc_replace(op, provenance_tags=(*op.provenance_tags, tag))

    return _dc_replace(
        instruction,
        operation=stamp(instruction.operation),
        extra_operations=tuple(stamp(op) for op in instruction.extra_operations),
    )


# ---------------------------------------------------------------------------
# Target address parsing (pinned USC LegalAddress convention)
# ---------------------------------------------------------------------------

# Container targets amend a whole chapter, subchapter or part (not an individual
# section). They are the parent chapeau for section-level structural inserts such
# as "inserting after section 7300 the following new section".
_CONTAINER_TARGET_RE = re.compile(
    r"(?:^|\b)(?P<kind>chapter|subchapter|part)\s+(?P<label>[0-9A-Za-z]+)"
    r"(?:\s+of\s+(?:chapter|subchapter|part)\s+[0-9A-Za-z]+)*"
    r"\s+of\s+title\s+(?P<title>\d+)",
    re.IGNORECASE,
)
# ref variants: /us/usc/t11/c6  /us/usc/t11/c6/schI  /us/usc/t11/ptI
_CONTAINER_HREF_RE = re.compile(
    r"^/us/usc/t(?P<title>\d+)(?:/(?P<container1>c[0-9A-Za-z]+|sch[0-9A-Za-z]+|pt[0-9A-Za-z]+))"
    r"(?:/(?P<container2>c[0-9A-Za-z]+|sch[0-9A-Za-z]+|pt[0-9A-Za-z]+))?$"
)


# "Section 362(c)(1) of title 11, United States Code" / "section 1325(b)(4) of
# title 11". Labels are bare tokens; segments after the section are parenthesized.
_PROSE_TARGET_RE = re.compile(
    r"(?:^|\b)[Ss]ection\s+"
    r"(?P<section>\d+[A-Za-z]*(?:[-‐‑‒–]\d+)?)"
    r"(?P<segments>(?:\s*\([0-9A-Za-z]+\))*)"
    r"\s+of\s+title\s+(?P<title>\d+)",
)
_SEGMENT_RE = re.compile(r"\(([0-9A-Za-z]+)\)")
# Source chapeaux sometimes disambiguate duplicate child labels with a bounded
# ordinal: ``in the second subparagraph (W)—``.  The ordinal is a source witness
# for target selection, not another LegalAddress level; the redesignation lane
# carries the existing strict-rejectable ordinal-dropped finding when it cannot
# preserve that positional discriminator in the operation address.
_SUBUNIT_ORDINAL_WORDS = (
    r"first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth"
)
_SUBUNIT_ORDINAL_SCOPE_RE = re.compile(
    rf"\bin\s+(?:the\s+)?(?:{_SUBUNIT_ORDINAL_WORDS})\s+"
    rf"(?:subsection|paragraph|subparagraph|clause|subclause)\s+"
    r"\([0-9A-Za-z]+\)",
    re.IGNORECASE,
)
# ref href: /us/usc/t11/s101/10A  or  /us/usc/t11/s362/c/1
_HREF_TARGET_RE = re.compile(
    r"^/us/usc/t(?P<title>\d+)/s(?P<section>\d+[A-Za-z]*(?:[-‐‑‒–]\d+)?)"
    r"(?P<rest>(?:/[^/]+)*)$"
)
# A RELATIVE prose target: "Section 3680(a)(3) of such title", "Section
# 9502(d)(1) of the Internal Revenue Code", "in section 3672(b)(2)(C)", "in
# subsection (d)". The title is NOT named — it is inherited
# from the enclosing instruction (a parent unit / the section ref). The leaf may
# be a bare "section X(...)" anchored mid-instruction ("in section X, by ...") or
# the head of the instruction ("Section X of such title is amended"). We capture
# the section number and any parenthesized sub-section segments. The match must be
# anchored at a word boundary so a stray "section 116 of title 18" cross-reference
# inside the inserted text is never mistaken for the amendment target — those
# carry the explicit "of title N" form handled by the absolute parser.
_RELATIVE_PROSE_TARGET_RE = re.compile(
    r"(?:^|\b)(?:in\s+)?(?P<section_word>[Ss]ections?)\s+"
    r"(?P<section>\d+[A-Za-z]*(?:[-‐‑‒–]\d+)?)"
    r"(?P<segments>(?:\s*\([0-9A-Za-z]+\))*)"
    r"(?:\s+of\s+such\s+(?:title|Code)\b|"
    r"\s+of\s+the\s+(?:Code|Internal\s+Revenue\s+Code(?:\s+of\s+\d{4})?)\b|"
    r"\s+is\s+amended\b|\s*,|\s*[—–-])"
)


# A leading sub-section anchor in an instruction unit: "(1) in subsection (a),
# by inserting …", "in paragraph (3), by striking …". This refines an inherited
# section/sub-section address by ONE more level: the edit applies inside the named
# sub-unit, not the whole inherited node. Anchored at the unit head so a mid-prose
# cross-reference ("in paragraph (1) of section 1322") is not mistaken for the
# edit's own scope. Only the first such anchor is consumed.
#
# Case-insensitive because USLM chapeaux after an enumerator can be title-case
# ("(2) In subsection (b)—"); the captured kind is normalised to lowercase.
_LEADING_SUBUNIT_ANCHOR_RE = re.compile(
    r"^\s*(?:\([0-9A-Za-z]+\)\s*)?"
    r"in\s+(?:(?:the\s+)?heading\s+(?:of|for)\s+)?"
    rf"(?:(?:the\s+)?(?:{_SUBUNIT_ORDINAL_WORDS})\s+)?"
    r"(?P<kind>subsection|paragraph|subparagraph|clause|subclause)\s+"
    r"\((?P<label>[0-9A-Za-z]+)\)"
    r"(?P<more>(?:\s*\([0-9A-Za-z]+\))*)"
    r"(?:\s*\(as\s+so\s+redesignated\))*"
    # The anchor is terminated by a comma ("(i) in clause (ii), by striking …") OR a
    # list dash ("(A) in paragraph (1)(A)—(i) …" — an intermediate scope ancestor
    # whose own anchor heads a nested sub-instruction list). Both forms scope the
    # edit; the dash terminator is required so an intermediate ancestor's anchor is
    # accumulated, not dropped. A trailing terminator (not just "of …") still
    # prevents a mid-prose cross-reference ("in paragraph (1) of section 1322") from
    # being mistaken for the edit's own scope.
    # Some enacted units omit the comma before the action connector:
    # ``in paragraph (9) by inserting ...``.  ``by`` is a typed amendatory
    # boundary here, not a free-text search fallback.
    r"\s*(?:,|[—–-]|by\b)",
    re.IGNORECASE,
)

# ``in the first sentence of paragraph (3)—`` / ``in the second sentence of
# subsection (b), by ...``.  This is a scope carrier on a typed source chapeau,
# not a surface predicate that authorizes replay.  The caller supplies the
# unquoted chapeau and admits the resulting parent only when it descends from
# the already-resolved section target.  The ordinal is deliberately captured
# only as a witness; sentence offsets are not positional LegalAddress identity.
_SENTENCE_PARENT_SCOPE_RE = compile_classifier_regex(
    r"\bin[ \t]+(?:the[ ])?"
    rf"(?P<ordinal>{_SUBUNIT_ORDINAL_WORDS})[ \t]+sentence[ \t]+of[ \t]+"
    r"(?:the[ ])?(?P<kind>subsection|paragraph|subparagraph|clause|subclause)[ \t]+"
    r"\((?P<label>[0-9A-Za-z]+)\)[ \t]*(?:,|[—–-]|by\b|$)",
    re.IGNORECASE,
    classifier_id="us.amendatory.sentence_parent_scope",
)


# A trailing structural scope in an add-at-end chapeau: ``by adding at the end
# of subsection (b) ...``.  This is distinct from the leading ``in subsection
# (b), by ...`` family because the source verb owns the placement phrase rather
# than an enclosing target chapeau.  The classifier only routes the source
# prefix into the typed sub-unit anchor applicator below; it never authorizes a
# replay mutation on its own (§1.11).
_ADD_AT_END_SUBUNIT_ANCHOR_RE = compile_classifier_regex(
    r"\badd(?:ing)?\s+at\s+the\s+end\s+(?:of\s+the\s+|of\s+)"
    r"(?P<kind>subsection|paragraph|subparagraph|clause|subclause)\s+"
    r"\((?P<label>[0-9A-Za-z]{1,16})\)"
    r"(?P<more>(?>(?:\s*\([0-9A-Za-z]{1,16}\))){0,8})",
    re.IGNORECASE,
    classifier_id="us.amendatory.add_at_end_subunit_anchor",
)
# ``inserting at the end of clause (iii) the following new sentence`` owns a
# typed child anchor but carries an inline quotedText payload rather than a
# quotedContent node. The lowerer applies the same structural INSERT seam as a
# node-level after-insert; this prefilter only routes the exact source shape.
_INSERT_AT_END_SUBUNIT_RE = compile_classifier_regex(
    r"\binserting[ \t]{1,40}at[ \t]{1,40}the[ \t]{1,40}end[ \t]{1,40}"
    r"of[ \t]{1,40}(?:the )?"
    r"(?P<kind>subsection|paragraph|subparagraph|clause|subclause)"
    r"[ \t]{1,40}\((?P<label>[0-9A-Za-z]{1,16})\)"
    r"[ \t]{1,40}the[ \t]{1,40}following",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_at_end_subunit",
)
# The host-only append spelling omits ``of <typed child>`` and instead carries
# one labelled child in the typed quotedContent payload.  This is a classifier
# prefilter only; the lowering branch below requires the payload child kind and
# label before emitting an INSERT.
_INSERT_AT_END_NEW_SUBUNIT_RE = compile_classifier_regex(
    r"\binserting[ \t]{1,40}at[ \t]{1,40}the[ \t]{1,40}end[ \t]{1,40}"
    r"the[ \t]{1,40}following[ \t]{1,40}new[ \t]{1,40}"
    r"(?P<kind>subsection|paragraph|subparagraph|clause|subclause)\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_at_end_new_subunit",
)
_ADD_AT_END_ACTION_PREFIX_RE = compile_classifier_regex(
    r"\badd(?:ing)?[ \t]{1,40}at[ \t]{1,40}the[ \t]{1,40}end\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.add_at_end_action_prefix",
)
_ADD_AT_END_PUNCT_RE = compile_classifier_regex(
    r"\b(?:adding|inserting)[ \t]+(?:a[ \t]|an[ \t])?"
    r"(?P<punct>period|semicolon|comma|colon)[ \t]+at[ \t]+the[ \t]+end\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.add_at_end_punctuation",
)
# The punctuation word may name a typed child endpoint after the terminal
# boundary (``adding a period at the end of subsection (b)(2)``). This routes
# the endpoint into the existing typed sub-unit anchor resolver; it does not
# itself authorize a replay mutation.
_ADD_AT_END_PUNCT_SUBUNIT_RE = compile_classifier_regex(
    r"\b(?:adding|inserting)[ \t]+(?:a[ \t]|an[ \t])?"
    r"(?P<punct>period|semicolon|comma|colon)[ \t]+at[ \t]+the[ \t]+end[ \t]+of\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.add_at_end_punctuation_subunit",
)
# Typed endpoint companion for the scope resolver. The source's punctuation
# word is required to carry an article here so this recognizer cannot broaden
# ordinary ``adding at the end of subsection`` structural inserts.
_ADD_AT_END_PUNCT_SUBUNIT_SCOPE_RE = compile_classifier_regex(
    r"\b(?:adding|inserting)\s+(?:a|an)\s+"
    r"(?:period|semicolon|comma|colon)\s+at\s+the\s+end\s+(?:of\s+the\s+|of\s+)"
    r"(?P<kind>subsection|paragraph|subparagraph|clause|subclause)\s+"
    r"\((?P<label>[0-9A-Za-z]{1,16})\)"
    r"(?P<more>(?>(?:\s*\([0-9A-Za-z]{1,16}\))){0,8})",
    re.IGNORECASE,
    classifier_id="us.amendatory.add_at_end_punctuation_subunit_scope",
)


# Same shape as ``_LEADING_SUBUNIT_ANCHOR_RE`` but not anchored to the start of
# the string, used when an ancestor unit's chapeau carries the section target and
# a scope anchor later in the same prose ("Section X ... is amended, in subsection
# (a)—"), or when a direct singular action owns its operand ("amending subsection
# (b) to read ..."). The terminator guard still keeps the match specific; we
# intentionally do not require a leading word boundary because the match is
# applied to typed source chapeau text, not arbitrary mid-prose.
_ANY_SUBUNIT_ANCHOR_RE = re.compile(
    r"(?P<verb>in|amending|redesignating)\s+(?:(?:the\s+)?heading\s+(?:of|for)\s+)?"
    rf"(?:(?:the\s+)?(?:{_SUBUNIT_ORDINAL_WORDS})\s+)?"
    r"(?P<kind>subsection|paragraph|subparagraph|clause|subclause)\s+"
    r"\((?P<label>[0-9A-Za-z]+)\)"
    r"(?P<more>(?:\s*\([0-9A-Za-z]+\))*)"
    r"(?:\s*\(as\s+so\s+redesignated\))*"
    r"\s*(?:,|[—–-]|by\b|to\b|is\b|as\b)",
    re.IGNORECASE,
)

# In a compound action, ``redesignating`` may introduce a secondary operand
# after the primary action (for example, ``by striking paragraphs (4) and (6)
# and redesignating paragraph (5) as paragraph (4)``).  The secondary action is
# held out by the primary-family lowerer; it must not become an inherited target
# scope merely because the broad anchor recognizer sees its structural noun.
# The connector is a source-language witness, not replay authority (§1.11).
_SECONDARY_REDESIGNATION_CONNECTOR_RE = re.compile(
    r"\band(?:\s+by)?$", re.IGNORECASE
)


def _is_held_out_secondary_redesignation(
    raw_text: str, match: re.Match[str]
) -> bool:
    """Whether an anchor match belongs to a held-out secondary redesignation."""
    if match.group("verb").casefold() != "redesignating":
        return False
    prefix = raw_text[: match.start()].rstrip()
    return _SECONDARY_REDESIGNATION_CONNECTOR_RE.search(prefix) is not None


# Explicit structural scope in an amendatory chapeau: ``Subsection (b) is
# amended`` or ``Paragraph (5) of subsection (a) is amended``.  This is a
# source-language recognizer, not a replay predicate: it only returns a typed
# scope carrier after the complete singular chain and the terminating amendatory
# verb are proven.  Plural forms (``paragraphs (2) and (3)``) deliberately do not
# match; those are operand lists owned by the redesignation/strike parsers.
_EXPLICIT_SUBUNIT_KINDS = frozenset(_USC_LEVELS)

# A singular child may be named relative to an inherited section after a
# redesignation clause: ``Subsection (e) of such section, as redesignated by
# subsection (b)(2), is amended``.  The lineage citation is evidence about the
# parent's history, not another target level.  Keep the suffix recognizer
# narrow so arbitrary prose cannot be stripped from a scope chapeau.
_EXPLICIT_SCOPE_REDESIGNATION_SUFFIX_RE = compile_classifier_regex(
    r", as (?:so )?redesignated by [^,;]+(?:,|$)",
    re.IGNORECASE,
    classifier_id="us.amendatory.explicit_scope_redesignation_suffix",
)
# Terminal action owned by the singular explicit-scope grammar.  Hoist this
# reused recognizer so large Public Laws do not compile it once per instruction.
_EXPLICIT_SCOPE_ACTION_RE = re.compile(r"\s+is\s+(?:amended|repealed)\b")
_HEADING_FOR_SCOPE_PREFIX_RE = re.compile(
    r"(?:^|[—–-]\s*)(?:the\s+)?heading\s+for\s+",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class _ExplicitSubunitScope:
    """Typed singular sub-unit chain carried by an amendatory chapeau."""

    # Stored in canonical shallow-to-deep USC ladder order, regardless of the
    # source's ``child of parent`` wording.
    segments: tuple[tuple[str, str], ...]
    # When the chapeau names its parent explicitly (``Subsection (a) of
    # section 1501 ...``), retain that section label as a witness.  The section
    # is already resolved by the citation parser; this field only authorizes the
    # child refinement when both source lanes name the same section.
    parent_section: str | None = None


def _parse_explicit_subunit_scope(raw_text: str) -> _ExplicitSubunitScope | None:
    """Recognize a singular ``<child> of <parent> is amended`` scope chain.

    The recognizer is intentionally anchored to the unit head and accepts only
    the exact ``of`` separators between typed structural nouns.  This prevents a
    cross-reference or a quoted payload from supplying a target scope.
    """
    if not raw_text:
        return None
    normalized = " ".join(raw_text.strip().split())
    # A unit enumerator is presentation, not scope.  Remove one leading
    # ``(1)``/``(A)`` only when its contents are a simple alphanumeric label.
    if normalized.startswith("("):
        close = normalized.find(")")
        if close <= 1 or not normalized[1:close].isalnum():
            return None
        normalized = normalized[close + 1 :].lstrip()
    lower = normalized.casefold()
    # A singular structural scope owns the child for every action family whose
    # target is expressed as ``<unit> ... is <action>``.  Repeals are especially
    # important here: ``Subsection (g) of such section is repealed`` must not
    # inherit the enclosing section and let replay escalate a child repeal into
    # whole-section deletion.  Keep the verb set narrow and typed; arbitrary
    # historical prose (for example ``as amended by``) remains outside this
    # scope grammar and is therefore not allowed to refine the target.
    marker_match = _EXPLICIT_SCOPE_ACTION_RE.search(lower)
    if marker_match is None:
        return None
    chain = normalized[: marker_match.start()].strip()
    # Converter-flattened units may prepend a local catchline before the
    # operative scope (``Modifications ... .—Subsection (e) ...``).  Admit only
    # the typed structural noun immediately after a dash; arbitrary prose is
    # never allowed to become a target by searching for a later word.
    lower_chain = chain.casefold()
    candidate_starts = [
        position
        for kind in _EXPLICIT_SUBUNIT_KINDS
        for position in (lower_chain.find(f"{kind} ("),)
        if position > 0
    ]
    for candidate_start in sorted(candidate_starts):
        preceding = chain[:candidate_start].rstrip()
        if preceding and preceding[-1] in "—–-":
            chain = chain[candidate_start:]
            break
    heading_prefix = _HEADING_FOR_SCOPE_PREFIX_RE.search(chain)
    if heading_prefix is not None:
        # ``The heading for subsection (c) of such section ...`` owns the
        # subsection as a typed target scope even though the amendatory verb
        # applies to the heading surface rather than the body.
        chain = chain[heading_prefix.end() :].lstrip()
    lineage_match = _EXPLICIT_SCOPE_REDESIGNATION_SUFFIX_RE.search(chain)
    if lineage_match is not None:
        lineage_suffix = chain[lineage_match.start() :]
        lineage_lower = lineage_suffix.casefold()
        prefix = ", as so redesignated by "
        if lineage_lower.startswith(prefix):
            citation = lineage_suffix[len(prefix) :].strip().rstrip(",").rstrip()
        else:
            prefix = ", as redesignated by "
            if not lineage_lower.startswith(prefix):
                return None
            citation = lineage_suffix[len(prefix) :].strip().rstrip(",").rstrip()
        citation_fields = citation.split()
        if len(citation_fields) != 2:
            return None
        citation_kind, citation_labels = citation_fields
        if citation_kind.casefold() not in _EXPLICIT_SUBUNIT_KINDS:
            return None
        cursor = 0
        while cursor < len(citation_labels):
            if citation_labels[cursor] != "(":
                return None
            close = citation_labels.find(")", cursor + 1)
            if close <= cursor + 1:
                return None
            if not citation_labels[cursor + 1 : close].isalnum():
                return None
            cursor = close + 1
        chain = chain[: lineage_match.start()].rstrip()
    # Absolute singular scopes may carry the fully qualified parent section:
    # ``Subsection (a) of section 1501 of title 10, United States Code``.  The
    # title/citation suffix is evidence for the already-resolved section, not a
    # second legal-address level.  A publisher may append one bounded article
    # parenthetical (``United States Code (article 49 ...)``); keep that citation
    # attached to the same typed tail rather than hiding the explicit child.
    chain = re.sub(
        r"\s+of\s+title\s+[0-9A-Za-z]+\s*,\s*United States Code"
        r"(?:\s*\([^()]{1,240}\))?\s*,?\s*$",
        "",
        chain,
        flags=re.IGNORECASE,
    ).strip()
    parts_list = list(chain.casefold().split(" of "))
    # ``such section`` is a typed alias for the inherited section target, not a
    # structural level that LegalAddress should materialize.  It is accepted
    # only as the terminal parent phrase; an alias in any other position remains
    # unresolved rather than widening the scope.
    parent_section: str | None = None
    compact_parent_segments: tuple[tuple[str, str], ...] = ()
    if parts_list and parts_list[-1].strip() == "such section":
        parts_list.pop()
        if not parts_list:
            return None
    elif parts_list and parts_list[-1].strip().startswith("section "):
        section_text = parts_list.pop().strip()
        section_match = re.fullmatch(
            r"section\s+(?P<section>[0-9A-Za-z]+)"
            r"(?P<segments>(?:\([0-9A-Za-z]+\))*)",
            section_text,
            flags=re.IGNORECASE,
        )
        if section_match is None:
            return None
        parent_section = section_match.group("section")
        compact_labels = _SEGMENT_RE.findall(section_match.group("segments"))
        compact_parent_segments = tuple(
            _type_usc_segment_chain(compact_labels, start_frontier=-1)
        )
        if not parts_list:
            return None
    if any(part.strip() == "such section" for part in parts_list):
        return None
    parts = tuple(parts_list)
    if not parts or len(parts) > len(_USC_LEVELS):
        return None
    # A source may compact a child chain into one noun phrase, for example
    # ``Subsection (e)(2) of such section``.  The first label is typed by the
    # named noun; subsequent labels descend from that frontier.  Keep each
    # phrase's internal order, then reverse only the ``of``-separated phrases
    # (``Paragraph (5) of subsection (a)`` is written deepest-to-shallowest).
    part_segments: list[tuple[tuple[str, str], ...]] = []
    for part in parts:
        fields = part.split()
        if len(fields) != 2:
            return None
        kind = fields[0].casefold()
        label_token = fields[1]
        if kind not in _EXPLICIT_SUBUNIT_KINDS:
            return None
        labels = _SEGMENT_RE.findall(label_token)
        if not labels or "".join(f"({label})" for label in labels) != label_token:
            return None
        head_level = _USC_LEVELS.index(kind)
        part_segments.append(
            (
                (kind, labels[0]),
                *tuple(_type_usc_segment_chain(labels[1:], start_frontier=head_level)),
            )
        )

    ordered = (
        *compact_parent_segments,
        *tuple(segment for group in reversed(part_segments) for segment in group),
    )
    levels = tuple(_USC_LEVELS.index(kind) for kind, _ in ordered)
    if any(
        previous >= current
        for previous, current in zip(levels, levels[1:], strict=False)
    ):
        # An explicit source chain that re-ascends or repeats a ladder level is
        # not a safe refinement; leave it for the existing unresolved/residual
        # accounting instead of inventing an address.
        return None
    return _ExplicitSubunitScope(
        segments=ordered,
        parent_section=parent_section,
    )


def _refine_with_explicit_subunit_scope(
    address: LegalAddress, raw_text: str
) -> tuple[LegalAddress, bool]:
    """Apply a typed explicit sub-unit scope below an inherited section target."""
    scope = _parse_explicit_subunit_scope(raw_text)
    if scope is None:
        return address, False
    if not any(kind == "section" for kind, _ in address.path):
        # A title/container target does not authorize inventing a section parent.
        return address, False
    if scope.parent_section is not None:
        resolved_section = next(
            (label for kind, label in address.path if kind == "section"),
            None,
        )
        if resolved_section != scope.parent_section:
            # The explicit source parent and the citation parser disagree.  Do
            # not refine a different section; the existing target-resolution
            # lane keeps the disagreement visible instead of hijacking scope.
            return address, False

    path = list(address.path)
    existing_start = next(
        (index for index, (kind, _label) in enumerate(path) if kind in _USC_LEVELS),
        len(path),
    )
    existing = path[existing_start:]
    frontier = _USC_LEVELS.index(existing[-1][0]) if existing else -1
    existing_index = 0
    changed = False
    for kind, label in scope.segments:
        level = _USC_LEVELS.index(kind)
        if existing_index < len(existing) and existing[existing_index] == (
            kind,
            label,
        ):
            existing_index += 1
            frontier = level
            continue
        if (
            existing_index < len(existing)
            and existing[existing_index][0] == kind
            and existing[existing_index][1] != label
        ):
            # A same-level, different-label scope conflicts with the already
            # resolved target; never overwrite the inherited node.
            return address, False
        if level <= frontier:
            # A same-level, different-label scope conflicts with the already
            # resolved target; never overwrite the inherited node.
            return address, False
        path.append((kind, label))
        frontier = level
        changed = True
    return LegalAddress(path=tuple(path)), changed


def _refine_with_subunit_scope_anchor(
    address: LegalAddress, raw_text: str
) -> LegalAddress:
    """Apply explicit scope, leading ``in X``, or ``amending X`` scope."""
    refined, applied = _refine_with_explicit_subunit_scope(address, raw_text)
    if applied:
        return refined
    add_at_end_match = _ADD_AT_END_SUBUNIT_ANCHOR_RE.search(raw_text)
    if add_at_end_match is not None:
        return _apply_subunit_anchor_match(address, add_at_end_match)
    punctuation_scope_match = _ADD_AT_END_PUNCT_SUBUNIT_SCOPE_RE.search(raw_text)
    if punctuation_scope_match is not None:
        return _apply_subunit_anchor_match(address, punctuation_scope_match)
    refined = _refine_with_leading_subunit_anchor(address, raw_text)
    if refined != address:
        return refined
    return _refine_with_any_subunit_anchor(address, raw_text)


# A positional tail anchor: "in paragraph (9), in the matter following
# subparagraph (B), by striking 'or'".  The edit applies to the text after the
# named sub-unit inside the inherited container.  When that sub-unit is the last
# child, the target is effectively that sub-unit's trailing conjunction.
#
# Routed through ``compile_classifier_regex`` (Wave 5 migration, regex review M4)
# so the backtracking lint and required-literal prefilter are enforced (AGENTS.md
# §2.4). The ``matter following`` literal anchors the prefilter; the trailing
# kind/label alternations are bounded.
_MATTER_FOLLOWING_ANCHOR_RE = compile_classifier_regex(
    r"in\s+the\s+matter\s+following\s+"
    r"(?P<kind>subsection|paragraph|subparagraph|clause|subclause)\s+"
    r"\((?P<label>[0-9A-Za-z]+)\)"
    r"\s*(?:,|—)",
    re.IGNORECASE,
    classifier_id="us.amendatory.matter_following_anchor_re",
)


def _apply_subunit_anchor_match(
    address: LegalAddress, match: re.Match[str]
) -> LegalAddress:
    """Apply a parsed ``in <kind> (label)[(Y)...]`` anchor to ``address``."""
    head_kind = match.group("kind").lower()
    head_label = match.group("label")
    segments: list[tuple[str, str]] = [(head_kind, head_label)]
    # Any further parenthesised tokens ("(a)(1)(A)") descend BELOW the prose verb's
    # level: thread the frontier from the named kind so they type by position.
    more = _SEGMENT_RE.findall(match.group("more") or "")
    if more:
        head_level = _USC_LEVELS.index(head_kind) if head_kind in _USC_LEVELS else 0
        segments.extend(_type_usc_segment_chain(more, start_frontier=head_level))
    # If target resolution already applied this exact nested chain, the source
    # anchor is a restatement rather than a second descent.  This matters for
    # endpoint phrases such as ``at the end of subsection (b)(2)``: the resolver
    # and the lowering branch both inspect the same typed witness, and must not
    # manufacture ``.../subsection:b/paragraph:2/subsection:b/paragraph:2``.
    if len(address.path) >= len(segments) and tuple(address.path[-len(segments) :]) == tuple(segments):
        return address
    refined = LegalAddress(path=(*address.path, *segments))

    # Handle positional tail anchor: "in the matter following subparagraph (B)".
    matter = _MATTER_FOLLOWING_ANCHOR_RE.search(match.string)
    if matter is not None:
        kind = matter.group("kind").lower()
        label = matter.group("label")
        if refined.path and refined.path[-1] != (kind, label):
            refined = LegalAddress(path=(*refined.path, (kind, label)))

    return refined


def _refine_with_leading_subunit_anchor(address: LegalAddress, raw_text: str) -> LegalAddress:
    """Append a leading "in subsection (X)[(Y)...]" anchor to ``address``.

    Returns ``address`` unchanged when the unit has no leading sub-unit anchor (the
    edit applies directly to the inherited node). This is what disambiguates two
    sibling ops "(1) in subsection (a), by inserting …" / "(2) in subsection (b),
    …" that otherwise collapse to the same section address (and double-apply at the
    section-text surface). The named sub-unit's USC kind is taken from the prose
    verb ("subsection"/"paragraph"/...) — the enacted language is authoritative.

    Also handles "in the matter following subparagraph (B)" positional tail
    scopes, refining the target to that sub-unit so a token-strike hits the right
    location instead of the first match in the parent container.

    When the address already ends at the anchor's level and label (a parent unit's
    prose resolved to that same node, and the intermediate ancestor merely restates
    it, e.g. "(A) in subsection (a), by inserting ..." under an inherited
    ``section:322/subsection:a``), the anchor does not descend further. This avoids
    the phantom path ``.../subsection:a/subsection:a``.
    """
    match = _LEADING_SUBUNIT_ANCHOR_RE.match(raw_text)
    if match is None:
        return address
    return _apply_subunit_anchor_match(address, match)


def _refine_with_sentence_parent_scope(
    address: LegalAddress, raw_text: str
) -> tuple[LegalAddress, bool]:
    """Refine an inherited target to a source-named sentence parent.

    A nested source unit such as PL 114-92 §512(2)(B) carries the target section
    on its enclosing ``<ref>`` but says ``in the first sentence of paragraph
    (3)—`` in the typed parent chapeau.  The ordinary leading-anchor grammar
    cannot consume the intervening sentence ordinal, so without this seam the
    operation remains at subsection scope and its first matching phrase may be
    taken from an earlier paragraph.  We retain the ordinal as source evidence
    (in the operation provenance) but only admit the structural parent into the
    LegalAddress; sentence offsets are not a stable identity in the USC tree.

    The recognizer is run on the unquoted source prefix.  A quoted operand that
    happens to contain the same words is therefore never allowed to refine the
    target.  Multiple or conflicting parent scopes remain unresolved rather than
    choosing one by text order.
    """
    if not raw_text:
        return address, False
    unquoted = re.split(r'["“‘]', raw_text, maxsplit=1)[0]
    matches = tuple(_SENTENCE_PARENT_SCOPE_RE.finditer(unquoted))
    if len(matches) != 1:
        return address, False
    match = matches[0]
    if not any(kind == "section" for kind, _label in address.path):
        return address, False
    kind = match.group("kind").casefold()
    label = match.group("label")
    level = _USC_LEVELS.index(kind)
    path = list(address.path)
    existing_start = next(
        (index for index, (existing_kind, _label) in enumerate(path)
         if existing_kind in _USC_LEVELS),
        len(path),
    )
    existing = path[existing_start:]
    if existing:
        existing_level = _USC_LEVELS.index(existing[-1][0])
        if existing_level > level:
            return address, False
        if existing_level == level:
            if existing[-1] != (kind, label):
                return address, False
            return address, True
    path.append((kind, label))
    return LegalAddress(path=tuple(path)), True


def _refine_with_any_subunit_anchor(address: LegalAddress, raw_text: str) -> LegalAddress:
    """Append the last "in subsection (X)[(Y)...]" anchor found anywhere in text.

    This is for ancestor chapeaux that carry the section target before the scope
    anchor ("Section X ... is amended, in subsection (a)—"). The last match is used
    so any earlier cross-reference ("except as provided in paragraph (1), ...")
    does not take precedence over the final list-introducing anchor.
    """
    last_match: re.Match[str] | None = None
    for match in _ANY_SUBUNIT_ANCHOR_RE.finditer(raw_text):
        if _is_held_out_secondary_redesignation(raw_text, match):
            # The primary action's typed parser owns the target; the secondary
            # redesignation remains on its existing held-out finding lane.
            continue
        last_match = match
    if last_match is None:
        return address
    return _apply_subunit_anchor_match(address, last_match)


def _has_explicit_subunit_scope_witness(
    address: LegalAddress,
    scope_texts: tuple[str, ...],
) -> bool:
    """Return whether one typed source scope proves ``address`` below section.

    The roman-subsection section-scope fallback is a safety measure for an
    *unqualified* precise patch: the source tree may contain two possible
    ``subsection:(i)`` nodes.  A source-owned singular/leading scope is different:
    the canonical scope parser can refine the bare title/section address to one
    exact ladder path.  Re-run that parser from the section head and require the
    resulting path to equal the already-resolved address.  A merely similar or
    conflicting phrase therefore cannot disable the ambiguity guard.
    """
    if not _has_roman_ambiguous_subsection_head(address):
        return False
    section_address = _section_scoped(address)
    if section_address == address:
        return False
    for scope_text in scope_texts:
        if not scope_text:
            continue
        refined = _refine_with_subunit_scope_anchor(section_address, scope_text)
        if refined == address:
            return True
    return False


def _direct_singular_subunit_anchor(
    address: LegalAddress, raw_text: str
) -> tuple[LegalAddress, bool]:
    """Refine a direct section target only for an own singular action operand.

    A direct ``in subsection (b), <ref>Section ...</ref>`` phrase scopes the
    surrounding conforming-amendment list, not the separately named href.  The
    ``amending``/``redesignating`` verbs, by contrast, own the singular child
    operand and may refine a converter-truncated section href.  Keep this seam
    distinct from the broader ``in ...`` recovery used for inherited targets.
    """
    refined, applied = _refine_with_explicit_subunit_scope(address, raw_text)
    if applied:
        return refined, True
    add_at_end_match = _ADD_AT_END_SUBUNIT_ANCHOR_RE.search(raw_text)
    if add_at_end_match is not None:
        return _apply_subunit_anchor_match(address, add_at_end_match), True
    punctuation_scope_match = _ADD_AT_END_PUNCT_SUBUNIT_SCOPE_RE.search(raw_text)
    if punctuation_scope_match is not None:
        return _apply_subunit_anchor_match(address, punctuation_scope_match), True
    leading_match = _LEADING_SUBUNIT_ANCHOR_RE.match(raw_text)
    leading_tail = (
        raw_text[leading_match.end() :].lstrip().casefold()
        if leading_match is not None
        else ""
    )
    leading_is_separate_citation = bool(
        re.match(r"^(?:section|sections|chapter|subchapter|title)\b", leading_tail)
    )
    if leading_match is not None and not leading_is_separate_citation:
        return _apply_subunit_anchor_match(address, leading_match), True
    last_match: re.Match[str] | None = None
    for match in _ANY_SUBUNIT_ANCHOR_RE.finditer(raw_text):
        if _is_held_out_secondary_redesignation(raw_text, match):
            # In a compound such as ``by striking paragraphs (4) and (6) and
            # redesignating paragraph (5) ...``, the redesignation operand is
            # the held-out secondary action, not the current target scope.
            continue
        # ``in <unit> by <action>`` is an own scope even when a leading
        # section citation/enumerator precedes it.  Other ``in <unit>``
        # mentions remain cross-reference evidence and are not target scope.
        if (
            match.group("verb").casefold() != "in"
            or match.group(0).rstrip().casefold().endswith("by")
        ):
            last_match = match
    if last_match is None:
        return address, False
    return _apply_subunit_anchor_match(address, last_match), True


def _has_direct_singular_subunit_anchor(raw_text: str) -> bool:
    """Whether unquoted source text carries an owning singular action operand."""
    return any(
        match.group("verb").casefold() != "in"
        for match in _ANY_SUBUNIT_ANCHOR_RE.finditer(raw_text)
    )


def _label_level(label: str, index: int) -> str:
    """Infer the USC segment kind for a positional label at ladder position ``index``.

    USC labels are positional (subsection (a), paragraph (1), subparagraph (A),
    clause (i), subclause (I)). The label *form* alone is ambiguous — a single
    letter ``i``/``l``/``v``/``x`` is both a subsection letter AND a roman clause
    numeral — so the kind is resolved by ladder POSITION: a token at ``index`` sits
    one level below ``index - 1`` (the frontier). This is the single-token entry
    point onto the same descent typer the multi-segment parsers use, so a bare
    redesignation/anchor label types identically to a full target chain.
    """
    return _type_usc_segment_chain([label], start_frontier=index - 1)[0][0]


def parse_usc_container_target(phrase: str, href: str = "") -> LegalAddress | None:
    """Parse a container-level target phrase or href into a USC LegalAddress.

    Handles "Chapter 6 of title 11, United States Code",
    "Subchapter I of chapter 74 of such title", and href forms such as
    ``/us/usc/t11/c6`` or ``/us/usc/t11/c6/schI``. Returns ``None`` for
    section-level or unrecognized targets.
    """
    if phrase:
        m = _CONTAINER_TARGET_RE.search(phrase)
        if m is not None:
            title = m.group("title") or ""
            kind = m.group("kind").lower()
            if title:
                return LegalAddress(path=(("title", title), (kind, m.group("label"))))
    if href:
        m = _CONTAINER_HREF_RE.match(href.strip())
        if m is not None:
            title = m.group("title")
            path: list[tuple[str, str]] = [("title", title)]
            for raw in (m.group("container1"), m.group("container2")):
                if not raw:
                    continue
                if raw.startswith("c"):
                    path.append(("chapter", raw[1:]))
                elif raw.startswith("sch"):
                    path.append(("subchapter", raw[3:]))
                elif raw.startswith("pt"):
                    path.append(("part", raw[2:]))
            return LegalAddress(path=tuple(path))
    return None


def parse_usc_target_phrase(phrase: str) -> LegalAddress | None:
    """Parse a prose amendment target phrase into the pinned USC LegalAddress.

    Returns ``None`` when the phrase is not a "Section X(...) of title N" form.
    """
    match = _PROSE_TARGET_RE.search(phrase)
    if match is None:
        return None
    title = match.group("title")
    section = match.group("section")
    path: list[tuple[str, str]] = [("title", title), ("section", section)]
    segments = _SEGMENT_RE.findall(match.group("segments") or "")
    path.extend(_type_usc_segment_chain(segments))
    return LegalAddress(path=tuple(path))


def parse_relative_usc_target(phrase: str, *, inherited_title: str) -> LegalAddress | None:
    """Parse a relative target ("section X(...) of such title") under ``inherited_title``.

    Returns ``None`` when the phrase carries no bare "section X" head and no
    inherited title is known. Used for the nested-instruction-list threading: a
    leaf unit ("(B) in section 3675(b)(3), by striking ...") names its USC section
    in prose but inherits the title from the enclosing instruction. Never invents a
    title — if ``inherited_title`` is empty the relative target is unresolved.
    """
    if not inherited_title:
        return None
    match = _RELATIVE_PROSE_TARGET_RE.search(phrase)
    if match is None:
        return None
    section = match.group("section")
    path: list[tuple[str, str]] = [("title", inherited_title), ("section", section)]
    segments = _SEGMENT_RE.findall(match.group("segments") or "")
    path.extend(_type_usc_segment_chain(segments))
    return LegalAddress(path=tuple(path))


def _parse_bare_section_strike_target(
    phrase: str,
    *,
    inherited_title: str,
) -> LegalAddress | None:
    """Parse a typed 'striking section N' target under one known title.

    The normal relative-target grammar deliberately requires a section head to
    be followed by 'of such title', 'is amended', a comma, or a dash. A
    whole-section repeal is also enacted as 'by striking section N; and';
    that semicolon-terminated construction is a distinct, source-owned target
    grammar. This helper only supplies the title already proven by an enclosing
    target/sibling or a unique PLAW metadata title. It never searches the live
    tree or infers a chapter.
    """
    if not inherited_title:
        return None
    match = _SECTION_NUMBER_STRIKE_RE.search(phrase)
    if match is None or match.group("kind").casefold() != "section":
        return None
    return LegalAddress(
        path=(
            ("title", inherited_title),
            ("section", match.group("label")),
        )
    )


def _address_title(address: LegalAddress | None) -> str:
    if address is None:
        return ""
    for kind, label in address.path:
        if kind == "title":
            return label
    return ""


def parse_usc_target_href(href: str) -> LegalAddress | None:
    """Parse a ``/us/usc/t{N}/s{section}/...`` ref href into a USC LegalAddress.

    Trailing ``/note``, ``/etseq`` and similar non-structural carriers are dropped
    (they are citation facets, not addressable sub-structure).
    """
    match = _HREF_TARGET_RE.match(href.strip())
    if match is None:
        return None
    path: list[tuple[str, str]] = [
        ("title", match.group("title")),
        ("section", match.group("section")),
    ]
    rest = match.group("rest") or ""
    segments = [seg for seg in (s for s in rest.split("/") if s) if seg not in ("note", "etseq", "et_seq")]
    # The href path order IS the USC ladder order: build the FULL chain (never drop
    # an intervening level) and type each segment by its descent position, not by
    # the isolated token form (so ``/s2261A/b/1/A/ii`` keeps every level and a
    # leading ``/s983/i`` is subsection ``i``, not a roman clause).
    path.extend(_type_usc_segment_chain(segments))
    return LegalAddress(path=tuple(path))


# ---------------------------------------------------------------------------
# Lowering an instruction section
# ---------------------------------------------------------------------------


@lru_cache(maxsize=4096)
def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


# USLM elements that carry an inline AMENDATORY OPERAND literal — the struck /
# inserted / replacement string — not the instruction's own target locator. A
# ``<ref>`` or "section X of title N" prose that lives INSIDE one of these is part
# of the quoted operand (a cross-reference being struck or inserted as text), NOT
# the amendment target. Resolving the target off such a buried ref silently
# hijacks the unit onto the wrong section (the operand's cited section instead of
# the section actually being amended): e.g. ``inserting "...section 2313(a)(2) of
# title 10..." before "..."`` is an edit to a *free-standing Act* whose inserted
# literal merely cites title-10 §2313 — lowering it as a title-10 §2313 edit is a
# misextraction. Target scanning must skip these subtrees.
_NON_TARGET_REF_CONTAINER_TAGS = frozenset({"quotedText", "quotedContent", "sidenote"})

# Parenthetical sidenote refs (e.g. "<sidenote><p><ref href="/us/usc/t38/s117">38 USC
# 117</ref>.</p></sidenote>") are publisher cross-references, not amendatory targets.
# Treating them as the unit's own USC target would hijack "Section 117(c) is amended"
# onto the bare section 117 and drop the subsection/paragraph scope named in the text.
# They are excluded from ``_first_usc_ref`` but remain available to
# ``_section_classification_pairs`` for title inference.


def _text_of(elem: ET.Element) -> str:
    """Concatenated descendant text of ``elem`` with editorial marginalia pruned.

    Mirrors :meth:`Element.itertext` but skips the subtree of any element that is
    editorial-only — USLM ``<page>`` Statutes-at-Large page-break stamps
    (``"117 STAT. 1613"``) and the ``fontsize8`` legislative-counsel marginal
    sidenotes (``"Time period."``, ``"Definitions."``). Those are not enacted
    statutory text and must not leak into the instruction's raw_text, where they
    would break structural-action recognizers whose ``$``-anchored trailing
    suffix can't follow the appended stamp (e.g.
    ``"by striking paragraph (1); and117 STAT. 1613"`` failed to match
    ``_STRIKE_UNIT_RE`` even though the enacted clause is a clean
    ``"by striking paragraph (1); and"``). The statutory prose flows through the
    pruned elements' ``tail`` text intact.

    The discipline is the same one :func:`_quoted_texts` and
    :func:`_quoted_content_node` already apply to ``<quotedText>`` /
    ``<quotedContent>`` operands: editorial pagination and marginal notes are
    never enacted text and are pruned at every extraction waist, not only
    inside the quoted operands.
    """
    cache = _US_TEXT_OF_CACHE_CTX.get()
    if cache is None:
        return _collapse_ws_strip(_itertext_excluding_sidenotes(elem))
    key = id(elem)
    cached = cache.get(key)
    if cached is not None:
        return cached
    text = _collapse_ws_strip(_itertext_excluding_sidenotes(elem))
    cache[key] = text
    return text


def _unquoted_instruction_text(
    elem: ET.Element | None, fallback: str
) -> str:
    """Return source prose with typed quoted operands omitted.

    Action-family classification needs the unquoted chapeau even when a source
    places a quoted Act title before the action verb.  Reconstruct that chapeau
    from the parsed XML boundary (dropping ``quotedText``/``quotedContent`` and
    retaining their tails) rather than rescanning a flattened payload for legal
    meaning.  The fallback is used only for malformed/direct callers with no
    source element.
    """
    if elem is None:
        return fallback
    parts: list[str] = []

    def walk(node: ET.Element) -> None:
        if node.text:
            parts.append(node.text)
        for child in node:
            if _localname(child.tag) in _NON_TARGET_REF_CONTAINER_TAGS:
                if child.tail:
                    parts.append(child.tail)
                continue
            walk(child)
            if child.tail:
                parts.append(child.tail)

    walk(elem)
    prose = _collapse_ws_strip("".join(parts))
    return prose or fallback


# Curly/straight quote marks the USLM wraps around an inline literal in the
# *prose* (siblings of <quotedText>, never inside it). Only an enclosing matched
# pair is peeled — never edge punctuation that is part of the literal.
_ENCLOSING_QUOTE_PAIRS = (("“", "”"), ('"', '"'))


def _collapse_ws_strip(text: str) -> str:
    """Collapse all whitespace runs and trim edge whitespace."""
    if not text:
        return ""
    if (
        text.isascii()
        and "\n" not in text
        and "\t" not in text
        and "\r" not in text
        and "\f" not in text
        and "\v" not in text
    ):
        if " " not in text:
            return text
        if text[0] != " " and text[-1] != " " and "  " not in text:
            return text
    return " ".join(text.split())


def _collapse_inner_ws(text: str) -> str:
    """Collapse runs of insignificant formatting whitespace WITHOUT touching edges.

    USLM serializes block payloads with newline/indentation whitespace between
    child elements. We collapse internal runs to a single space so the materialized
    literal reads as one line, but we never strip the literal's own leading/trailing
    characters — those are whitespace- and punctuation-significant (F1/F4).
    """
    # Preserve a single leading / trailing whitespace char (a significant space),
    # collapse everything internal. Edge whitespace beyond one char is XML
    # serialization noise (e.g. trailing "\n\n" after a block) and is trimmed.
    lead = " " if text[:1].isspace() else ""
    trail = " " if text[-1:].isspace() and len(text) > 1 else ""
    return lead + re.sub(r"\s+", " ", text.strip()) + trail


def _peel_enclosing_quotes(text: str) -> str:
    """Remove a single matched enclosing quote pair, preserving inner edge chars.

    ``“(d) … becomes due.”`` -> ``(d) … becomes due.`` (the terminal period stays
    INSIDE; only the wrapping curly quotes are peeled). A literal with no enclosing
    pair is returned unchanged.
    """
    for open_q, close_q in _ENCLOSING_QUOTE_PAIRS:
        if text.startswith(open_q) and text.endswith(close_q) and len(text) >= len(open_q) + len(close_q):
            return text[len(open_q) : len(text) - len(close_q)]
    return text


# USC structural units whose leading token is meaningful at the law-text surface.
# When a whole-node REPLACE payload omits the token of the unit it targets, we
# reconstitute it from the address. The token is not "guessed": the source itself
# named the unit (e.g. "subparagraph (B)"), and the quotedContent merely supplies
# the body without repeating the label. This is the SBRA §101(51D)(B) form, and
# keeping the label preserves address continuity with the live tree.
_STRUCTURAL_UNIT_KINDS = frozenset(
    {"subsection", "paragraph", "subparagraph", "clause", "subclause", "item", "sub-item"}
)
RULE_RECONSTITUTED_TARGET_LABEL = "us_amend_reconstituted_target_label"


def _target_unit_label(address: LegalAddress) -> str | None:
    """Return the label of the deepest structural unit in ``address``.

    Returns ``None`` for a section-level or unresolved address.
    """
    for kind, label in reversed(address.path):
        if kind in _STRUCTURAL_UNIT_KINDS:
            return label
    return None


def _reconstitute_target_label(
    payload_text: str | None,
    target_address: LegalAddress,
) -> tuple[str, bool]:
    """Ensure a whole-node REPLACE payload carries the target unit's leading token.

    Some structural strike-insert instructions frame the quotedContent as the body
    of the target unit only, omitting the repeated ``(B)``/``(i)`` token (e.g. SBRA
    §101(51D)(B): "does not include— (i) any member"). The unit's identity is fixed
    by the source target address, so we prepend the token when it is missing. The
    original payload text is returned unchanged when it already opens with the token
    or when the target is not a structural unit below the section.

    Returns ``(normalized_text, normalized)``.
    """
    if not payload_text:
        return payload_text or "", False
    label = _target_unit_label(target_address)
    if not label:
        return payload_text, False
    stripped = payload_text.lstrip()
    body = _peel_enclosing_quotes(stripped)
    expected = f"({label})"
    if body.lstrip().startswith(expected):
        return payload_text, False
    return f"{expected} {stripped.lstrip()}", True


# Characters that BEGIN a fresh token when they open an inserted phrase. Inserting
# a phrase "after" a word splices it into the running prose, so a new token must be
# whitespace-separated from the anchor word: a letter, digit, or an opening bracket
# all start a new word/clause.
_INSERT_TOKEN_START = "([{"
# Characters that END a fresh token at the boundary when the inserted phrase is
# placed BEFORE an anchor word. A closing parenthesis/bracket/brace (as in a label
# like "(i)") separates from the following word just as a word character does.
_INSERT_TOKEN_END = ")]}"
# Terminal punctuation on the LEFT side of an "insert X after Y" boundary also
# ends a fresh element: e.g. "...Service," followed by "Members..." materializes as
# "...Service, Members..." because the comma terminates the anchor clause and the
# inserted clause begins a new element.
_INSERT_TOKEN_TERMINAL = ",.;:!?)]}"


def _join_insert_after(anchor: str, insert: str) -> str:
    """Assemble the "insert ``insert`` after ``anchor``" replacement faithfully.

    Legislative "inserting 'X' after 'Y'" places X immediately after the anchor word
    Y in the consolidated body. When Y ends in a word character and X opens a fresh
    token (letter/digit/opening bracket), the OLRC body renders a single separating
    space at the junction — ``President`` + ``or the Secretary…`` materializes as
    ``President or the Secretary…`` (the enacted result, not an invented space). The
    space is added ONLY at a genuine word↔word (or word↔open-bracket) junction:

    - if either operand already supplies edge whitespace, nothing is added (the
      enacted text already carries the boundary — never double it);
    - if the insert opens with attaching punctuation (``,`` ``.`` ``)`` …) it binds
      to the anchor word with NO space (``trade or business`` + ``, and`` →
      ``…business, and``);
    - if the anchor ends in a non-word char (e.g. ``(``) no space is forced either.

    This reflects what the slip-law instruction means for the consolidated surface;
    it never inserts a separator the enacted text would not contain.
    """
    if not anchor or not insert:
        return anchor + insert
    a, b = anchor[-1], insert[0]
    if a.isspace() or b.isspace():
        return anchor + insert
    left_ends_token = a.isalnum() or a in _INSERT_TOKEN_TERMINAL
    right_starts_token = b.isalnum() or b in _INSERT_TOKEN_START
    if left_ends_token and right_starts_token:
        return anchor + " " + insert
    return anchor + insert


_PUNCTUATION_WORD_MAP: dict[str, str] = {
    "semicolon": ";",
    "semi-colon": ";",
    "semi colon": ";",
    "comma": ",",
    "period": ".",
    "colon": ":",
    "em dash": "\u2014",
    "em-dash": "\u2014",
}


# Routed through ``compile_classifier_regex`` (Wave 5 migration, regex review M4)
# so the backtracking lint and required-literal prefilter are enforced (AGENTS.md
# §2.4). The ``inserting`` literal and bounded ``[^quote]{0,400}`` capture cap
# per-position work, so the prefilter dispatches only on real insertion heads.
_INSERT_WORD_ANCHOR_DIRECTION_RE = compile_classifier_regex(
    r"inserting\s+["
    "\"\u201c\u201d"
    r"][^\"\u201d]{0,400}[\"\u201d]\s*"
    # The closing/opening quote may be the text boundary of adjacent USLM
    # ``<quotedText>`` elements, so publisher serialization can omit the
    # presentational spaces around the direction word.  ``\s*`` is safe here:
    # the typed quoted operands still have to be extracted and matched before
    # the lowerer emits replay authority.
    r"(?P<where>before|after)\s*"
    r"[\"\u201c][^\"\u201d]{0,400}[\"\u201d]",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_word_anchor_direction_re",
)


def _insert_word_anchor_direction(raw_text: str) -> str:
    """Return ``before`` or ``after`` for an "inserting 'X' before/after 'Y'" formula."""
    m = _INSERT_WORD_ANCHOR_DIRECTION_RE.search(raw_text)
    if m is None:
        return "after"
    return m.group("where").lower().strip()


def _join_insert_before(anchor: str, insert: str) -> str:
    """Assemble the "insert ``insert`` before ``anchor``" replacement faithfully.

    Legislative "inserting 'X' before 'Y'" places X immediately before the anchor word
    Y.  The boundary between X and Y needs a separating space when the inserted phrase
    ends in a word/label token and the anchor begins a fresh token; attaching
    punctuation and pre-supplied edge whitespace take none.
    """
    if not anchor or not insert:
        return insert + anchor
    a, b = insert[-1], anchor[0]
    if a.isspace() or b.isspace():
        return insert + anchor
    if (a.isalnum() or a in _INSERT_TOKEN_END) and (b.isalnum() or b in _INSERT_TOKEN_START):
        return insert + " " + anchor
    return insert + anchor


def _join_insert_before_list_item(anchor: str, insert: str) -> str:
    """Join a new statutory list item before its unquoted item description.

    A quoted new item commonly carries its terminal period (``New item.``),
    while the existing list description begins with a word.  Preserve the
    enacted item boundary as ``New item. Existing item``; the generic before
    joiner intentionally keeps terminal punctuation attached and therefore
    cannot supply this list-item separator on its own.
    """
    if (
        anchor
        and insert
        and not insert[-1].isspace()
        and not anchor[0].isspace()
        and insert[-1] in _INSERT_TOKEN_TERMINAL
        and anchor[0].isalnum()
    ):
        return insert + " " + anchor
    return _join_insert_before(anchor, insert)


def _punctuation_word_to_char(word: str | None) -> str | None:
    """Map the prose punctuation word to its character, or None."""
    if word is None:
        return None
    return _PUNCTUATION_WORD_MAP.get(word.strip().lower())


def _punct_word_to_operand_char(word: str | None) -> str | None:
    """Map the punct-word operand (a comma/semicolon/period/em dash/closing
    parenthesis/closing quotation mark/hyphen) of an
    ``inserting <word> after/before '<X>'`` instruction to its enacted character.

    Differs from :func:`_punctuation_word_to_char` by accepting the broader
    operand vocabulary (``em dash`` / ``closing parenthesis`` /
    ``closing quotation mark``) that the insert-punct-word recognizer admits.
    Returns ``None`` for an unmapped word so the caller can emit a typed
    diagnostic rather than guess.
    """
    if word is None:
        return None
    return _PUNCT_WORD_OPERAND_MAP.get(word.strip().lower())


def _end_punctuation_char(name: str | None) -> str | None:
    """Map a positional punctuation name to its enacted character."""
    if name is None:
        return None
    return _PUNCTUATION_WORD_MAP.get(name.strip().lower())


def _quoted_texts(elem: ET.Element) -> list[str]:
    out: list[str] = []
    for q in elem.iter():
        if _localname(q.tag) == "quotedText":
            # Significant leading/trailing whitespace and punctuation INSIDE the
            # <quotedText> literal must survive (F1 leading space, F4 terminal
            # period). Editorial page-break/sidenote stamps embedded inside the
            # quoted literal are not enacted text and are pruned.
            text = _itertext_excluding_sidenotes(q)
            out.append(_collapse_inner_ws(text))
    return out


def _amending_actions(elem: ET.Element) -> list[str]:
    out: list[str] = []
    for a in elem.iter():
        if _localname(a.tag) == "amendingAction":
            out.append((a.get("type") or "").strip())
    return out


# govinfo PLAW USLM interleaves the legislative-counsel marginal sidenotes
# (the topical/effective-date markers "Time period.", "Definitions.", "Deadline.",
# "Effective date.", page-break "134 STAT. ..." stamps) as small-font ``<p>``
# elements inside ``<quotedContent>``. These are EDITORIAL marginalia, not enacted
# statutory text — the OLRC consolidated USC body never renders them. Most records
# expose a ``fontsize8`` paragraph class (the small marginal-note font; real
# enacted body is ``fontsize10``/``fontsize12``), while some records wrap the same
# material in an unclassified ``<sidenote>`` container directly under a payload
# ``<content>`` at the end of the payload (PL 118-78 §2(b)(1)'s terminal
# ``Evaluation.`` marker). Excluding both source-owned forms from the materialized
# payload is a faithfulness fix, not a comparison hack: a quoted block that pulls
# ``(2) Time period.A plan ...`` or ``section.Evaluation.`` into the body is
# materializing sidenote text the statute does not contain. Other unclassified
# sidenotes remain available as source structure; their shape is not yet proven
# editorial.
_EDITORIAL_SIDENOTE_CLASS = "fontsize8"
# USLM ``<page>`` elements are the Statutes-at-Large page-break stamps
# ("134 STAT. 3219") govinfo injects between body runs. Like the sidenotes they
# are editorial pagination, never enacted statutory text, and are pruned.
_EDITORIAL_PRUNE_TAGS = frozenset({"page"})


def _is_editorial_sidenote(
    elem: ET.Element,
    *,
    inside_quoted_content: bool = False,
    parent_localname: str | None = None,
    prune_unclassified_sidenotes: bool = False,
) -> bool:
    local = _localname(elem.tag)
    if local in _EDITORIAL_PRUNE_TAGS:
        return True
    if local == "sidenote":
        cls = elem.get("class", "")
        if _EDITORIAL_SIDENOTE_CLASS in cls.split():
            return True
        # A small source lane exposes the marginal marker as an unclassified
        # container (PL 118-78 §2(b)(1)'s terminal ``Evaluation.``). It is
        # admissible only inside a single-section quoted payload, directly under
        # its body ``content`` node, with no reference or following tail. Other
        # unclassified sidenotes remain parser/source witnesses.
        return (
            prune_unclassified_sidenotes
            and inside_quoted_content
            and parent_localname == "content"
            and not any(
                _localname(descendant.tag) == "ref" for descendant in elem.iter()
            )
            and _collapse_ws_strip("".join(elem.itertext())) == "Evaluation."
            and not (elem.tail or "").strip()
        )
    cls = elem.get("class", "")
    if not cls or _EDITORIAL_SIDENOTE_CLASS not in cls:
        return False
    return _EDITORIAL_SIDENOTE_CLASS in cls.split()


def _itertext_excluding_sidenotes(
    elem: ET.Element,
    *,
    prune_unclassified_sidenotes: bool = False,
    inside_quoted_content: bool = False,
) -> str:
    """Concatenated descendant text of ``elem`` with editorial sidenotes pruned.

    Mirrors :meth:`Element.itertext` but skips the subtree of any element that is a
    legislative-counsel marginal sidenote (``fontsize8`` ``<p>``), and skips that
    element's *text* while keeping its *tail* (the tail belongs to the parent's
    text flow, not the sidenote). When ``prune_unclassified_sidenotes`` is true,
    the single-section quoted-payload guard also admits the terminal unclassified
    marker lane; parser callers leave that flag false so routing witnesses remain
    visible. The statutory body text is preserved verbatim.
    """
    cache = _US_ITER_TEXT_CACHE_CTX.get()
    # The quoted-payload context is semantic input for the narrowly admitted
    # unclassified ``Evaluation.`` sidenote lane.  Keep it in the cache key so a
    # call made from a section-body projection cannot reuse a non-quoted result
    # for the same element (or vice versa).
    cache_key = (id(elem), prune_unclassified_sidenotes, inside_quoted_content)
    if cache is not None and cache_key in cache:
        return cache[cache_key]
    if len(elem) == 0:
        text = elem.text or ""
        if cache is not None:
            cache[cache_key] = text
        return text
    parts: list[str] = []

    def _walk(
        node: ET.Element,
        *,
        emit_own_text: bool,
        inside_quoted_content: bool,
    ) -> None:
        if emit_own_text and node.text:
            parts.append(node.text)
        node_inside_quoted_content = inside_quoted_content or (
            _localname(node.tag) == "quotedContent"
        )
        for child in node:
            if _is_editorial_sidenote(
                child,
                inside_quoted_content=node_inside_quoted_content,
                parent_localname=_localname(node.tag),
                prune_unclassified_sidenotes=prune_unclassified_sidenotes,
            ):
                # Drop the sidenote subtree entirely, but keep its tail text (which
                # is the surrounding statutory flow that follows the marginal note).
                if child.tail:
                    parts.append(child.tail)
                continue
            _walk(
                child,
                emit_own_text=True,
                inside_quoted_content=node_inside_quoted_content,
            )
            if child.tail:
                parts.append(child.tail)

    _walk(
        elem,
        emit_own_text=True,
        inside_quoted_content=inside_quoted_content,
    )
    text = "".join(parts)
    if cache is not None:
        cache[cache_key] = text
    return text


_QUOTED_STRUCTURAL_PAYLOAD_KINDS: dict[str, IRNodeKind] = {
    "section": IRNodeKind.SECTION,
    "subsection": IRNodeKind.SUBSECTION,
    "paragraph": IRNodeKind.PARAGRAPH,
    "subparagraph": IRNodeKind.SUBPARAGRAPH,
    "clause": IRNodeKind.BLOCK,
    "subclause": IRNodeKind.BLOCK,
    "item": IRNodeKind.ITEM,
    "sub-item": IRNodeKind.ITEM,
}


def _quoted_structural_payload_node(
    elem: ET.Element,
    *,
    text_override: str | None = None,
    prune_unclassified_sidenotes: bool = False,
) -> IRNode | None:
    """Carry one quoted USLM structural node and its typed descendants.

    USLM ``quotedContent`` often contains a real subsection/paragraph tree even
    though the flattened payload text is later used at the section-text waist.
    Preserve that source-owned structure in the IR payload so follow-on edits can
    resolve descendants without re-parsing prose markers (AGENTS.md §1.12).
    ``text_override`` is used only for the existing section-body carrier, whose
    text intentionally excludes its catchline/heading projection.
    """
    local = _localname(elem.tag).casefold()
    kind = _QUOTED_STRUCTURAL_PAYLOAD_KINDS.get(local)
    if kind is None:
        return None
    num = next(
        (child for child in elem if _localname(child.tag).casefold() == "num"),
        None,
    )
    label = (num.get("value") or "").strip() if num is not None else ""
    if not label:
        return None
    children: list[IRNode] = []
    for child in elem:
        if _localname(child.tag).casefold() not in _QUOTED_STRUCTURAL_PAYLOAD_KINDS:
            continue
        nested = _quoted_structural_payload_node(
            child,
            prune_unclassified_sidenotes=prune_unclassified_sidenotes,
        )
        if nested is None:
            return None
        children.append(nested)
    text = (
        _collapse_ws_strip(
            _itertext_excluding_sidenotes(
                elem,
                prune_unclassified_sidenotes=prune_unclassified_sidenotes,
            )
        )
        if text_override is None
        else text_override
    )
    attrs = (
        {"source_kind": local}
        if kind.value != local
        else {}
    )
    return IRNode(
        kind=kind,
        label=label,
        text=text,
        attrs=attrs,
        children=tuple(children),
    )


def _quoted_section_body_text(
    elem: ET.Element, *, prune_unclassified_sidenotes: bool = False
) -> str | None:
    """Return a structured section's body, excluding its num/catchline.

    New-section quotedContent commonly carries nested subsections directly under
    ``<section>`` instead of a flat ``<content>`` child.  The section payload still
    needs the body-only text used by the section-text oracle, while its typed
    descendants remain available on the child carrier.  This is a source-structure
    projection, not a scan of rendered prose.
    """
    parts = [
        _itertext_excluding_sidenotes(
            child,
            prune_unclassified_sidenotes=prune_unclassified_sidenotes,
            # ``child`` is below the quotedContent root, but the source-owned
            # pruning lane still needs the quoted-payload context to recognize
            # the attested unclassified ``Evaluation.`` sidenote.
            inside_quoted_content=True,
        )
        for child in elem
        if _localname(child.tag).casefold() not in {"num", "heading", "sidenote"}
    ]
    body = _collapse_ws_strip(" ".join(part for part in parts if part))
    return body or None


def _quoted_content_node(elem: ET.Element) -> IRNode | None:
    """Build an IRNode payload from the first ``<quotedContent>`` block, if any."""
    for q in elem.iter():
        if _localname(q.tag) == "quotedContent":
            single_section_payload = sum(
                _localname(child.tag) == "section" for child in q
            ) == 1
            # Collapse internal formatting whitespace and trim the block's outer
            # serialization whitespace (newlines/indent around <quotedContent> are
            # NOT significant), then peel ONLY the enclosing curly-quote pair. The
            # terminal punctuation (period) lives INSIDE the quote and must survive
            # (F4: "…becomes due." not "…becomes due"). Editorial marginal sidenotes
            # (fontsize8 ``<p>``: "Time period.", "Definitions.", page stamps) are
            # pruned — they are not enacted statutory text.
            collapsed = _collapse_ws_strip(
                _itertext_excluding_sidenotes(
                    q,
                    prune_unclassified_sidenotes=single_section_payload,
                )
            )
            text = _peel_enclosing_quotes(collapsed)
            # We carry the quoted block verbatim as the content-node text. When
            # the block contains exactly one structured section, also retain its
            # typed body as a child carrier. USLM may flatten ``<num>`` +
            # ``<content>`` without a nested quote marker (e.g. PL 116-283
            # §1856(d): ``“§ 4502. Heading`` + ``Text.``); the section-level
            # materializer needs the source-owned body boundary to project the
            # catchline/heading off the oracle surface without re-parsing raw text
            # after this semantic waist. The original flattened text remains the
            # witness, while the child is a typed structural elaboration.
            section_elements = [
                child for child in q.iter() if _localname(child.tag) == "section"
            ]
            section_child: IRNode | None = None
            if len(section_elements) == 1:
                section_elem = section_elements[0]
                num_elem = next(
                    (
                        child
                        for child in section_elem
                        if _localname(child.tag) == "num"
                    ),
                    None,
                )
                section_label = (num_elem.get("value") or "").strip() if num_elem is not None else ""
                section_body = _quoted_section_body_text(
                    section_elem,
                    prune_unclassified_sidenotes=single_section_payload,
                )
                if section_label and section_body is not None:
                    section_child = _quoted_structural_payload_node(
                        section_elem,
                        text_override=section_body,
                        prune_unclassified_sidenotes=single_section_payload,
                    )
            if section_child is not None:
                children = (section_child,)
            else:
                children = tuple(
                    child_node
                    for child in q
                    if (
                        child_node := _quoted_structural_payload_node(child)
                    )
                    is not None
                )
            return IRNode(kind=IRNodeKind.CONTENT, text=text, children=children)
    return None


_AMEND_TO_READ_TYPED_CHILD_SCOPE_RE = compile_classifier_regex(
    r"\bparagraph\s+\((?P<child>[0-9A-Za-z]{1,20})\)"
    # Parenthetical source descriptors (for example ``(beginning with ... )``)
    # may contain nested enumerators.  The bounded gap is routing only; the
    # typed payload child and the resolved USC parent below provide authority.
    r"[^;]{0,260}?\bof\s+section\s+"
    r"(?P<act_section>[0-9A-Za-z\-‐‑–]{1,40})"
    r"(?P<parent>\s*\([0-9A-Za-z]{1,20}\))"
    # A codified citation may follow the parent marker before the operative
    # ``is amended`` verb; keep that bounded routing gap outside the capture.
    r"(?=[^;]{0,180}\bis\s+amended\b)",
    re.IGNORECASE,
    classifier_id="us.amendatory.amend_to_read_typed_child_scope",
)


@dataclass(frozen=True, slots=True)
class _AmendToReadTypedChildScope:
    """Typed child scope proved by an amend-to-read chapeau and payload."""

    child_kind: str
    child_label: str
    parent_label: str
    act_section: str


def _amend_to_read_typed_child_scope(
    address: LegalAddress,
    *,
    source_unit: ET.Element | None,
    raw_text: str,
    payload_node: IRNode | None,
) -> tuple[LegalAddress, _AmendToReadTypedChildScope | None]:
    """Refine a subsection target to one typed paragraph child when proved.

    Some Public Law XML names a paragraph in the operative chapeau but exposes
    only the enclosing subsection in its USC ``ref`` (PL 117-104 §2 is the
    witness).  The refinement is admitted only when all three owned carriers
    agree: the unquoted chapeau has the bounded ``Paragraph (N) ... of section
    X(P)`` grammar, the resolved address ends at that same subsection ``P``, and
    ``quotedContent`` exposes one labelled paragraph ``N`` whose own marker
    agrees.  A surface ``(N)`` without the typed payload remains untouched.
    """

    if (
        source_unit is None
        or payload_node is None
        or len(payload_node.children) != 1
        or not address.path
    ):
        return address, None
    # This helper is called before the family dispatch, so exclude any quoted
    # operand text from the routing grammar.  The source boundary is typed by
    # the parsed XML container, not by a later scan of the replacement body.
    unquoted = _unquoted_instruction_text(source_unit, raw_text)
    match = _AMEND_TO_READ_TYPED_CHILD_SCOPE_RE.search(unquoted)
    if match is None or re.search(r"\bis\s+amended\b", unquoted[match.end() :], re.IGNORECASE) is None:
        return address, None
    child = payload_node.children[0]
    if (
        child.kind is not IRNodeKind.PARAGRAPH
        or not child.label
        or child.label.casefold() != match.group("child").casefold()
        or _leading_payload_label(child.text or "")
        != child.label
    ):
        return address, None
    parent_labels = _SEGMENT_RE.findall(match.group("parent"))
    if len(parent_labels) != 1:
        return address, None
    parent_label = parent_labels[0]
    if address.path[-1] != ("subsection", parent_label):
        return address, None
    refined = LegalAddress(
        path=(*address.path, ("paragraph", child.label))
    )
    return refined, _AmendToReadTypedChildScope(
        child_kind="paragraph",
        child_label=child.label,
        parent_label=parent_label,
        act_section=match.group("act_section"),
    )


_FLAT_SECTION_PARAGRAPH_AMEND_TO_READ_RE = compile_classifier_regex(
    r"\bparagraphs\s+"
    r"(?P<first>\([0-9A-Za-z]{1,20}\))\s+and\s+"
    r"(?P<second>\([0-9A-Za-z]{1,20}\))\s+of\s+section\s+"
    r"[0-9A-Za-z‐‑–-]{1,40}\b[^.;]{0,220}"
    r"\bare\s+amended\s+to\s+read\s+as\s+follows\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.flat_section_paragraphs_to_read",
)


@dataclass(frozen=True, slots=True)
class _FlatSectionParagraphAmendToRead:
    """Typed proof for a flat section's plural paragraph replacement."""

    labels: tuple[str, ...]


def _flat_section_paragraph_amend_to_read(
    section: ET.Element,
) -> _FlatSectionParagraphAmendToRead | None:
    """Admit one flat plural-paragraph amend-to-read source construction.

    The source section itself must have no action marker (otherwise the ordinary
    nested-unit iterator owns it).  Admission requires the unquoted direct content
    chapeau, exactly one quotedContent block, and one direct typed paragraph child
    for every paragraph label named by that chapeau.  No replay operation is built
    here; the existing target resolver and amend-to-read branch consume the proof.
    """

    if _amending_actions(section):
        return None
    content = next(
        (child for child in section if _localname(child.tag) == "content"),
        None,
    )
    if content is None:
        return None
    quoted_blocks = tuple(
        child for child in content if _localname(child.tag) == "quotedContent"
    )
    if len(quoted_blocks) != 1:
        return None
    source_head = _unquoted_instruction_text(content, _text_of(content))
    match = _FLAT_SECTION_PARAGRAPH_AMEND_TO_READ_RE.search(source_head)
    if match is None:
        return None
    labels = tuple(
        _SEGMENT_RE.findall(f"{match.group('first')} {match.group('second')}")
    )
    if len(labels) < 2 or len(set(label.casefold() for label in labels)) != len(labels):
        return None
    payload_children = tuple(quoted_blocks[0])
    if len(payload_children) != len(labels) or any(
        _localname(child.tag) != "paragraph" for child in payload_children
    ):
        return None
    payload_labels_list: list[str] = []
    for child in payload_children:
        num = child.find("u:num", _NS)
        payload_labels_list.append((num.get("value") or "").strip() if num is not None else "")
    payload_labels = tuple(payload_labels_list)
    if any(not label for label in payload_labels):
        return None
    if tuple(label.casefold() for label in payload_labels) != tuple(
        label.casefold() for label in labels
    ):
        return None
    return _FlatSectionParagraphAmendToRead(labels=labels)


_TECHNICAL_AMENDMENT_OVERRIDE_RE = compile_classifier_regex(
    r"\bSection\s+(?P<section>[0-9]{1,5})\s*\((?P<subsection>[A-Za-z])\)\s+"
    r"is\s+amended\s+to\s+read\s+as\s+follows\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.technical_amendment_override",
)


@dataclass(frozen=True, slots=True)
class USAmendatoryTechnicalOverride:
    """Typed replacement for one earlier Public Law directory instruction.

    A technical amendment is not itself an ordinary USC operation.  It carries
    a source-owned replacement pair plus the exact earlier instruction path it
    is allowed to supersede.  The dry-run seam performs the phase-local
    admission check (unique matching prior pair, action/target/destination
    shape, and same codified subject) before the replacement operations may
    enter legal-state replay.
    """

    source_statute_id: str
    source_instruction_id: str
    source_text: str
    superseded_instruction_prefix: str
    target: LegalAddress
    replacement_operations: tuple[LegalOperation, ...]
    rule_id: str = RULE_TECHNICAL_AMENDMENT_OVERRIDE

    def __post_init__(self) -> None:
        for field_name, value in (
            ("source_statute_id", self.source_statute_id),
            ("source_instruction_id", self.source_instruction_id),
            ("source_text", self.source_text),
            ("superseded_instruction_prefix", self.superseded_instruction_prefix),
            ("rule_id", self.rule_id),
        ):
            if type(value) is not str or not value.strip() or value != value.strip():
                raise TypeError(
                    f"USAmendatoryTechnicalOverride.{field_name} must be an exact "
                    "non-blank str"
                )
        if type(self.target) is not LegalAddress:
            raise TypeError(
                "USAmendatoryTechnicalOverride.target must be a LegalAddress"
            )
        operations = tuple(self.replacement_operations)
        if not operations or not all(
            isinstance(operation, LegalOperation) for operation in operations
        ):
            raise TypeError(
                "USAmendatoryTechnicalOverride.replacement_operations must contain "
                "at least one LegalOperation"
            )
        object.__setattr__(self, "replacement_operations", operations)

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "source_statute_id": self.source_statute_id,
            "source_instruction_id": self.source_instruction_id,
            "source_text": self.source_text,
            "superseded_instruction_prefix": self.superseded_instruction_prefix,
            "target": str(self.target),
            "replacement_operations": [
                _operation_jsonable(operation)
                for operation in self.replacement_operations
            ],
            "rule_id": self.rule_id,
        }


def _technical_amendment_override(
    source_unit: ET.Element,
    *,
    source_statute_id: str,
    source_instruction_id: str,
    enacted: str,
    sequence: int,
    raw_text: str,
) -> USAmendatoryTechnicalOverride | None:
    """Parse the one typed directory-language replacement construction.

    The regex above only routes this family.  Admission requires one direct
    quotedContent subsection, its exact USC ref, two direct typed paragraph
    children, and the existing structural strike/redesignate parsers proving
    the replacement operands.  No operation is minted from the surface prose
    alone.
    """

    unquoted = _unquoted_instruction_text(source_unit, raw_text)
    match = _TECHNICAL_AMENDMENT_OVERRIDE_RE.search(unquoted)
    if match is None:
        return None
    quoted_blocks = tuple(
        child
        for child in source_unit.iter()
        if _localname(child.tag) == "quotedContent"
    )
    if len(quoted_blocks) != 1:
        return None
    quoted_content = quoted_blocks[0]
    subsection_children = tuple(
        child for child in quoted_content if _localname(child.tag) == "subsection"
    )
    if len(subsection_children) != 1:
        return None
    subsection = subsection_children[0]
    subsection_num = next(
        (child for child in subsection if _localname(child.tag) == "num"),
        None,
    )
    if subsection_num is None or (subsection_num.get("value") or "").strip().casefold() != "a":
        return None
    target_phrase, target_href = _first_usc_ref(subsection)
    target = parse_usc_target_href(target_href) if target_href else None
    expected_target = LegalAddress(
        path=(("title", "10"), ("section", "2374a"))
    )
    if target != expected_target or not target_phrase:
        return None
    paragraphs = tuple(
        child for child in subsection if _localname(child.tag) == "paragraph"
    )
    if len(paragraphs) != 2:
        return None
    labels: list[str] = []
    for paragraph in paragraphs:
        num = next(
            (child for child in paragraph if _localname(child.tag) == "num"),
            None,
        )
        label = (num.get("value") or "").strip() if num is not None else ""
        if not label or label.casefold() in {item.casefold() for item in labels}:
            return None
        labels.append(label)
    if tuple(label.casefold() for label in labels) != ("1", "2"):
        return None
    actions = tuple(
        tuple(
            (child.get("type") or "").strip().casefold()
            for child in paragraph.iter()
            if _localname(child.tag) == "amendingAction"
        )
        for paragraph in paragraphs
    )
    # Most govinfo technical-amendment payloads carry no nested
    # ``amendingAction`` tags; the typed paragraph labels plus the canonical
    # structural strike/redesignation parsers below own those verbs.  When a
    # source does carry nested tags, require the exact pair rather than treating
    # a conflicting tag as equivalent prose.
    if any(actions) and actions != (("delete",), ("redesignate",)):
        return None
    first_text = _text_of(paragraphs[0])
    struck = _strike_structural_unit(first_text, expected_target)
    second_text = _text_of(paragraphs[1])
    pair = _redesignate_destination(second_text, expected_target)
    if struck is None or pair is None:
        return None
    source_kind, source_label = pair[0].path[-1]
    destination_kind, destination_label = pair[1].path[-1]
    if (
        struck != LegalAddress(
            path=(*expected_target.path, ("subsection", "f"))
        )
        or (source_kind, source_label) != ("subsection", "g")
        or (destination_kind, destination_label) != ("subsection", "f")
    ):
        return None
    source = OperationSource(
        statute_id=source_statute_id,
        enacted=enacted,
        raw_text=raw_text,
        legal_status=COMMENCED_STATUS,
    )
    provenance = (
        "us_amendatory",
        "technical_amendment_override",
        RULE_TECHNICAL_AMENDMENT_OVERRIDE,
    )
    operations = (
        LegalOperation(
            op_id=f"{source_instruction_id}/technical/1",
            sequence=sequence,
            action=StructuralAction.REPEAL,
            target=struck,
            source=source,
            provenance_tags=provenance,
            witness_rule_id=RULE_TECHNICAL_AMENDMENT_OVERRIDE,
            raw_text=first_text,
        ),
        LegalOperation(
            op_id=f"{source_instruction_id}/technical/2",
            sequence=sequence,
            action=StructuralAction.RENUMBER,
            target=pair[0],
            destination=pair[1],
            source=source,
            provenance_tags=provenance,
            witness_rule_id=RULE_TECHNICAL_AMENDMENT_OVERRIDE,
            raw_text=second_text,
        ),
    )
    return USAmendatoryTechnicalOverride(
        source_statute_id=source_statute_id,
        source_instruction_id=source_instruction_id,
        source_text=raw_text,
        superseded_instruction_prefix=(
            f"/s{match.group('section')}/{match.group('subsection')}/"
        ),
        target=expected_target,
        replacement_operations=operations,
    )


def _structural_amend_as_follows_witness(
    *,
    actions: list[str],
    raw_text: str,
    address: LegalAddress,
    payload_node: IRNode | None,
) -> bool:
    """Prove the narrow ``amended as follows`` whole-node replacement shape.

    ``as follows`` is used for both whole-node replacements and multi-step
    amendatory lists.  Only the former is executable at this waist.  Require
    all three source-owned witnesses before routing the unit into the existing
    replacement branch:

    * the unit carries only the typed ``amend`` action;
    * the unquoted chapeau contains ``amended as follows``; and
    * ``quotedContent`` exposes exactly one direct structural child whose kind
      and label match the resolved target leaf.

    A surface match without that structural agreement remains the generic
    residual; no raw payload scan or live-tree lookup may widen the target.
    """
    if set(actions) != {"amend"} or payload_node is None:
        return False
    action_prefix = re.split(r'["“‘]', raw_text, maxsplit=1)[0]
    if _AMENDED_AS_FOLLOWS_RE.search(action_prefix) is None:
        return False
    if len(payload_node.children) != 1 or not address.path:
        return False
    child = payload_node.children[0]
    if child.label is None:
        return False
    return (
        child.kind.value.casefold() == address.leaf_kind().casefold()
        and child.label.casefold() == address.leaf_label().casefold()
    )


def _project_statutes_at_large_amend_to_read_payload(
    payload_node: IRNode,
    *,
    source_unit: ET.Element | None,
) -> tuple[IRNode, bool]:
    """Project a matching slip-law catchline off an amend-to-read payload.

    Govinfo sometimes serializes a Public Law replacement as ``SEC. 15.``
    followed immediately by the opening quote of the body.  The first token is
    the Statutes-at-Large catchline; it is not part of the ``50 U.S.C.`` section
    text that the operation replaces.  Admit this projection only when two
    source-owned witnesses agree:

    * the operative chapeau says ``Section N of such Act ... amended to read``;
    * the typed ``quotedContent`` payload begins ``SEC. N. ...`` and exposes an
      opening quote for the body.

    The chapeau is read from the source unit with quoted operands excluded, so a
    phrase copied inside the replacement body cannot become semantic authority.
    A mismatch, malformed catchline, or absent typed source unit leaves the
    immutable payload untouched and returns ``False``.
    """
    payload_text = payload_node.text or ""
    payload_match = _STATUTES_AT_LARGE_CATCHLINE_RE.match(payload_text)
    if payload_match is None:
        return payload_node, False

    if source_unit is None:
        return payload_node, False
    source_chapeau = _shallow_text(
        source_unit,
        exclude=_amendatory_unit_children(source_unit),
    )
    source_match = next(
        (
            candidate
            for candidate in _AMEND_TO_READ_ACT_SECTION_RE.finditer(source_chapeau)
            if _AMENDED_TO_READ_RE.search(
                source_chapeau[candidate.end() : candidate.end() + 180]
            )
            is not None
        ),
        None,
    )
    if source_match is None:
        return payload_node, False
    if source_match.group("num").casefold() != payload_match.group("num").casefold():
        return payload_node, False

    payload_tail = payload_text[payload_match.end() :]
    marker_offsets = [
        offset
        for marker in ('“', '"')
        if (offset := payload_tail.find(marker)) >= 0
    ]
    if not marker_offsets:
        return payload_node, False
    body_offset = min(marker_offsets)
    if body_offset > 240 or any(
        marker in payload_tail[:body_offset] for marker in ('“', '”', '"')
    ):
        return payload_node, False
    body_start = payload_match.end() + body_offset
    normalized_text = payload_text[body_start:]
    if not normalized_text:
        return payload_node, False
    return _dc_replace(payload_node, text=normalized_text), True


def _quoted_content_structural_members(
    source_unit: ET.Element | None,
    *,
    kind: str,
    labels: tuple[str, ...],
) -> tuple[IRNode, ...] | None:
    """Extract one typed payload member for each named structural range label.

    A strike-and-insert range owns the direct structural children of its
    ``quotedContent`` block.  We require the source XML to expose exactly the
    requested kind and labels in source order; a flattened or incomplete block
    remains a typed residual rather than being re-parsed from its prose.
    """
    if source_unit is None or not labels:
        return None
    for quoted_content in source_unit.iter():
        if _localname(quoted_content.tag) != "quotedContent":
            continue
        members = tuple(
            child
            for child in quoted_content
            if _localname(child.tag).casefold() == kind.casefold()
        )
        if len(members) != len(labels):
            continue
        payloads: list[IRNode] = []
        for index, (member, expected_label) in enumerate(zip(members, labels, strict=True)):
            num = next(
                (child for child in member if _localname(child.tag) == "num"),
                None,
            )
            source_label = (num.get("value") or "").strip() if num is not None else ""
            if not source_label or source_label.casefold() != expected_label.casefold():
                return None
            member_text = _collapse_ws_strip(_itertext_excluding_sidenotes(member))
            if member_text[:1] in {'"', "“"}:
                member_text = member_text[1:].lstrip()
            if index == len(members) - 1 and member_text[-1:] in {'"', "”"}:
                member_text = member_text[:-1].rstrip()
            if _leading_payload_label(member_text) != source_label or not member_text:
                return None
            payloads.append(
                IRNode(
                    kind=IRNodeKind.CONTENT,
                    label=source_label,
                    text=member_text,
                )
            )
        return tuple(payloads)
    return None


def _quoted_content_structural_members_for_kind(
    source_unit: ET.Element | None,
    *,
    kind: str,
) -> tuple[IRNode, ...] | None:
    """Extract every direct typed child of one kind from ``quotedContent``.

    This is the list-family counterpart to
    :func:`_quoted_content_structural_members`, whose caller already knows an
    expected range.  The direct-child labels are source-owned XML structure;
    a flattened block, duplicate label, missing ``num``, or malformed member is
    rejected instead of being reconstructed from raw prose.
    """

    if source_unit is None:
        return None
    for quoted_content in source_unit.iter():
        if _localname(quoted_content.tag) != "quotedContent":
            continue
        members = tuple(
            child
            for child in quoted_content
            if _localname(child.tag).casefold() == kind.casefold()
        )
        if not members:
            continue
        labels: list[str] = []
        seen_labels: set[str] = set()
        for member in members:
            num = next(
                (child for child in member if _localname(child.tag) == "num"),
                None,
            )
            label = (num.get("value") or "").strip() if num is not None else ""
            folded_label = label.casefold()
            if not label or folded_label in seen_labels:
                return None
            labels.append(label)
            seen_labels.add(folded_label)
        payloads = _quoted_content_structural_members(
            source_unit,
            kind=kind,
            labels=tuple(labels),
        )
        if payloads is not None:
            return payloads
        return None
    return None


_STRUCTURAL_QUOTE_MARKER_RE = re.compile(r"“(?=\([0-9A-Za-z]+\))")
_STRUCTURAL_MARKER_PREFIX_RE = re.compile(
    r"^\s*[“\"]?\((?P<label>[0-9A-Za-z]+)\)"
)


def _normalize_structural_quote_markers(text: str) -> tuple[str, bool]:
    """Remove USLM wrapper quotes immediately before typed unit markers.

    A quotedContent block whose children are structural USC units is sometimes
    flattened as ``...:“(A) ... . “(B) ...``.  The smart quote is an XML transport
    delimiter repeated at each child boundary; the published statutory surface
    carries a separating space and the marker itself.  The bounded marker pattern
    cannot touch ordinary quoted prose (including ``‘MHS GENESIS’``), and the
    normalized text remains a typed payload witness for the heading-insert family.
    """
    normalized = _STRUCTURAL_QUOTE_MARKER_RE.sub(" ", text)
    normalized = _collapse_ws_strip(normalized)
    return normalized, normalized != text


def _leading_structural_marker_label(node: IRNode) -> str | None:
    """Return the typed label carried by a node's leading marker, if any.

    The marker is only a local transport-shape prefilter.  The caller still
    proves ownership against this node's typed label or its first typed child;
    an arbitrary ``“(N)`` in prose therefore cannot authorize normalization.
    """
    match = _STRUCTURAL_MARKER_PREFIX_RE.match(node.text or "")
    return match.group("label") if match is not None else None


def _structural_marker_owned_by_node(node: IRNode) -> bool:
    """Prove that a node's leading quoted marker belongs to typed structure.

    The USLM payload carrier flattens child text into each ancestor.  A section
    body carrier can therefore begin with its first subsection marker rather
    than the section's own catchline; in that shape the first direct child is
    the ownership witness.  Requiring this proof for every structural node keeps
    ordinary quoted prose such as ``the phrase “(1) ...”`` outside the recovery.
    """
    marker = _leading_structural_marker_label(node)
    if marker is None:
        return False
    if node.label is not None and marker.casefold() == node.label.casefold():
        return True
    if node.children:
        first_child_marker = _leading_structural_marker_label(node.children[0])
        if first_child_marker is not None and marker.casefold() == first_child_marker.casefold():
            return True
    return False


def _normalize_structural_quote_markers_in_payload(
    payload: IRNode,
) -> tuple[IRNode, bool]:
    """Normalize repeated USLM marker wrappers on a typed replacement payload.

    Whole-node ``amend-to-read`` payloads may expose a complete structural tree
    even when their flattened text is used by the section-text materializer.  We
    admit the transport cleanup only for a CONTENT carrier with children and a
    source-owned leading-marker proof at every structural node.  Flat payloads,
    malformed trees, and ordinary quoted prose remain byte-for-byte untouched.
    """
    if payload.kind is not IRNodeKind.CONTENT or not payload.children:
        return payload, False
    structural_nodes: list[IRNode] = []

    def collect(node: IRNode) -> None:
        structural_nodes.append(node)
        for child in node.children:
            collect(child)

    for child in payload.children:
        collect(child)
    if not structural_nodes or not all(
        _structural_marker_owned_by_node(node) for node in structural_nodes
    ):
        return payload, False
    root_text, root_changed = _normalize_structural_quote_markers(payload.text)
    if not root_changed:
        return payload, False

    def normalize(node: IRNode) -> IRNode:
        text, _changed = _normalize_structural_quote_markers(node.text)
        children = tuple(normalize(child) for child in node.children)
        return _dc_replace(node, text=text, children=children)

    normalized_children = tuple(normalize(child) for child in payload.children)
    return _dc_replace(payload, text=root_text, children=normalized_children), True


def _is_heading_body_duplicate_anchor_payload(
    *, target: LegalAddress, match_text: str, payload_text: str
) -> bool:
    """True when a heading/body duplicate anchor should select the body token.

    Source witness: 23 U.S.C. §109(o) before text has
    ``... Non-NHS Projects.—Projects ...``. PL 117-58 §11129(2)(A) strikes
    quoted ``Projects`` and inserts structural subparagraph ``(A) In
    general.—Projects``. The source is striking the body-start token after the
    heading dash, not the identical word in the subsection heading.
    """
    if not target.path or target.path[-1][0] != "subsection":
        return False
    if not match_text.isalpha() or " " in match_text:
        return False
    stripped_payload = payload_text.rstrip(' "\u201d')
    return stripped_payload.endswith(match_text)


def _is_unqualified_paragraph_body_anchor_insert(
    *, target: LegalAddress, raw_text: str
) -> bool:
    """Recognize the unqualified syntax of a paragraph-body insert.

    This is only the surface half of the recognizer.  The caller must also carry
    the source-tree sibling witness proving that a preceding typed child edits the
    same paragraph's heading; syntax alone is deliberately insufficient because
    ordinary paragraph inserts are common and must retain first-occurrence
    semantics.
    """
    if target.leaf_kind() != "paragraph":
        return False
    prefix = re.split(r'["“‘]', raw_text, maxsplit=1)[0]
    if re.search(
        r"\b(?:section|subsection|paragraph|subparagraph|clause|subclause)"
        r"\s+heading\b",
        prefix,
        re.IGNORECASE,
    ) is not None:
        return False
    return (
        re.search(r"\bby\s+inserting\b", prefix, re.IGNORECASE) is not None
        and re.search(r"\bafter\b", raw_text, re.IGNORECASE) is not None
    )


def _has_paragraph_heading_body_source_witness(
    *,
    source_unit: ET.Element | None,
    xml_parent_of: Mapping[ET.Element, ET.Element | None] | None,
) -> bool:
    """Prove a paragraph-body insert from typed source siblings.

    The source witness is the USLM construction used by PL 114-328 §643(c)(1):
    one typed subparagraph says ``in the paragraph heading, by inserting ...``
    and a later sibling says ``by inserting ...``.  Both are children of the
    same typed ``paragraph`` whose chapeau carries the amend action.  Keeping
    this proof at extraction/lowering prevents the generic paragraph target from
    widening every unqualified insert to occurrence 1.
    """
    if source_unit is None or xml_parent_of is None:
        return False
    if "insert" not in _amending_actions(source_unit):
        return False
    parent = xml_parent_of.get(source_unit)
    if parent is None or _localname(parent.tag) != "paragraph":
        return False
    if "amend" not in _amending_actions(parent):
        return False
    siblings = tuple(
        child
        for child in parent
        if _localname(child.tag) in {"subparagraph", "clause", "subclause"}
    )
    try:
        source_index = siblings.index(source_unit)
    except ValueError:
        return False
    heading_siblings = 0
    for sibling in siblings[:source_index]:
        if "insert" not in _amending_actions(sibling):
            continue
        sibling_text = _shallow_text(sibling)
        prefix = re.split(r'["“‘]', sibling_text, maxsplit=1)[0]
        if re.search(
            r"\bin\s+the\s+paragraph\s+heading\b",
            prefix,
            re.IGNORECASE,
        ) is not None:
            heading_siblings += 1
    return heading_siblings == 1


def _definition_body_anchor_source_target(
    *,
    source_unit: ET.Element | None,
    xml_parent_of: Mapping[ET.Element, ET.Element | None] | None,
) -> LegalAddress | None:
    """Return the typed definition target for a body-anchor occurrence rule.

    Source witness: a subparagraph child of a typed ``paragraph`` whose direct
    heading is ``Definitions`` and whose direct chapeau names one exact USC
    paragraph target.  The heading/chapeau pair is the source-language proof
    that a short strike operand may occur once in the defined-term label and
    again in the definition body; it is not a generic repeated-string search.
    Returning the parsed target keeps the lowering seam explicit about which
    address the witness owns.  A malformed or differently headed parent stays
    on the ordinary first-occurrence path.
    """
    if source_unit is None or xml_parent_of is None:
        return None
    if _localname(source_unit.tag) != "subparagraph":
        return None
    parent = xml_parent_of.get(source_unit)
    if parent is None or _localname(parent.tag) != "paragraph":
        return None
    if source_unit not in tuple(parent):
        return None
    heading = next(
        (child for child in parent if _localname(child.tag) == "heading"),
        None,
    )
    if heading is None:
        return None
    heading_text = _collapse_ws_strip(_itertext_excluding_sidenotes(heading))
    if _DEFINITION_HEADING_RE.fullmatch(heading_text) is None:
        return None
    chapeau = next(
        (child for child in parent if _localname(child.tag) == "chapeau"),
        None,
    )
    if chapeau is None:
        return None
    target = parse_usc_target_phrase(_text_of(chapeau))
    if target is None or target.leaf_kind() != "paragraph":
        return None
    return target


def _direct_target_title(target_phrase: str, target_href: str) -> str:
    """The title the unit's OWN absolute prose / href would resolve to, or "".

    Used to decide whether the unit's own direct target lands on a non-positive
    title — in which case resolution is routed through the act-section→USC
    non-positive resolver (which enforces the uncodified/note-only holdout and the
    pinned IRC sub-segment typing). The inherited / relative-prose channels are NOT
    consulted here: those thread a title a parent already resolved and are handled
    by the direct positive-law path unchanged.
    """
    prose_addr = parse_usc_target_phrase(target_phrase) if target_phrase else None
    if prose_addr is not None:
        return _address_title(prose_addr)
    href_addr = parse_usc_target_href(target_href) if target_href else None
    if href_addr is not None:
        return _address_title(href_addr)
    container_addr = (
        parse_usc_container_target(target_phrase, target_href or "") if (target_phrase or target_href) else None
    )
    if container_addr is not None:
        return _address_title(container_addr)
    return ""


def _named_act_table3_child_scope_is_unproven(
    address: LegalAddress,
    raw_text: str,
    *,
    act_section: str,
) -> bool:
    """Detect a child strike that Table III's named-Act root cannot prove.

    The named-Act lane is deliberately a root mapping: Table III joins an Act
    section to a codified USC section, but the resolver has no exact witness for
    a separate child operand in the *amending* sentence.  Reuse the canonical
    structural-strike parser (rather than a raw substring predicate) to detect
    that the source asks for a child mutation.  An Act citation that already
    carries its own parenthesised section token remains on the existing lane;
    its narrower mapping is a separate Table III question and is not widened by
    this guard.
    """
    if "(" in act_section:
        return False
    source_prefix = re.split(r'["“]', raw_text, maxsplit=1)[0] if raw_text else ""
    if not source_prefix:
        return False
    # ``_strike_structural_unit`` is the typed operand parser used by the
    # structural REPEAL lowerer.  Calling it here only observes whether the
    # source owns a child scope; it does not mint or authorize an operation.
    return _strike_structural_unit(source_prefix, address) is not None


# Extract the PL section number from a USLM instruction_id path. The path
# follows the pattern /us/pl/{congress}/{number}/[d{div}/][t{title}/]s{section}/[sub-units].
# The PL section number is the integer after 's' (the enacted section number).
_PL_SECTION_FROM_PATH_RE = re.compile(r"/s(\d+[A-Za-z]*)")


def _extract_pl_section_from_instruction_id(instruction_id: str, statute_id: str) -> str:
    """Extract the enacted PL section number from the USLM instruction_id path.

    The instruction_id follows the pattern:
    ``/us/pl/{congress}/{number}/[d{div}/][t{title}/]s{section}/[sub-units]``

    For compound instructions joined by ``+``, only the first instruction's
    section is used (the one the classification table would map).
    """
    if not instruction_id:
        return ""
    # For compound ops joined by '+', take the first segment
    first_segment = instruction_id.split("+")[0]
    m = _PL_SECTION_FROM_PATH_RE.search(first_segment)
    if m is None:
        return ""
    return m.group(1)


def _resolve_target(
    target_phrase: str,
    target_href: str,
    *,
    raw_text: str = "",
    inherited_address: LegalAddress | None = None,
    sibling_title_scope: LegalAddress | None = None,
    plaw_title_scope: str = "",
    classification_index: Any = None,
    instruction_id: str = "",
    statute_id: str = "",
    inherited_via_prior_sibling: bool = False,
) -> tuple[LegalAddress | None, str]:
    """Resolve the instruction target; prose is canonical, href corroborates.

    Returns ``(address, resolution_status)`` where status is one of
    ``prose``, ``href``, ``prose_href_agree``, ``nonpositive_<status>``,
    ``relative_prose``, ``container_relative_prose``,
    ``sibling_title_relative``, ``inherited``, or ``unresolved``.

    NOTE: ``resolution_status`` is left a typed-OPEN ``str`` (not a closed
    ``StrEnum``) on purpose: it is an OPEN serialized provenance vocabulary —
    one branch composes ``f"nonpositive_{witness.resolve_status}"`` dynamically from the
    non-positive lane, so the value set is not statically closed, and it flows
    into provenance tags (``target_resolution:<status>``) rather than driving an
    exhaustive dispatch.

    Resolution order (each strictly more specific than the next):

    0. NON-POSITIVE TITLE ROUTING. When the unit's own absolute prose / href lands
       on one of the 24 non-positive-law USC titles (Title 7, 15, 20, 26, 42, …),
       the enacted target names a free-standing Act ("Section 5 of the Securities
       Act of 1933 (15 U.S.C. 77e)") and the codified address comes from the
       govinfo USLM classification carried in the inline ``(N U.S.C. M)``
       parenthetical and the structural ``<ref>`` href. We route through
       :func:`lawvm.us_federal.nonpositive.resolve_nonpositive_target`, which
       enforces the Prime Directive at the lowering boundary: a ``note``-only / et
       seq. target (an UNCODIFIED Statutes-at-Large note) is held OUT (resolves to
       ``unresolved``, never guessed onto a codified section), and the IRC
       single-letter subsection (``(l)``) is typed by nesting position rather than
       as a roman-numeral clause. Only the unit's OWN target_phrase / target_href
       are consulted (NOT the raw_text), so a stray ``(N U.S.C. M)`` cross-citation
       inside the instruction body can never hijack the target.
    1. The unit's own absolute prose / href ("Section X(...) of title N").
    2. The unit's own RELATIVE prose ("section X(...) of such title" / "in section
       X, by ...") combined with a title inherited from the enclosing instruction
       or an exactly-one-title sibling scope. A sibling scope is used only for a
       relative section head; it never supplies a pure inherited target.
    3. The inherited target itself ("(1) by striking ..." with no ref of its own
       inherits the parent unit's resolved section address verbatim).
    4. The PLAW's own short-title preamble (the ``dc:title`` metadata) when it
       names exactly one USC title and the instruction names a section but no
       title.

    The relative/inherited/metadata steps NEVER invent a title; they only carry
    one that an enclosing instruction or the enacted preamble already resolved
    (no silent target hijack).
    """
    # Empty converter-flattened instruction units are common in large PLs. With
    # no target-bearing surface, no inherited address, and no classification
    # context that could resolve an enacted section number, the result is
    # deterministically unresolved. Keep this fast path narrowly scoped so a
    # classification-table lookup (which can use ``instruction_id``/``statute_id``)
    # and every inherited/metadata lane still run exactly as before.
    if (
        not target_phrase
        and not target_href
        and not raw_text
        and inherited_address is None
        and not plaw_title_scope
        and classification_index is None
        and not instruction_id
        and not statute_id
    ):
        return None, "unresolved"
    # Local import: ``nonpositive`` imports lowering primitives from this module at
    # its top level, so a module-level import here would be circular. The resolver
    # is pure and cheap to reach lazily.
    from lawvm.us_federal import nonpositive

    # (0) Non-positive title: route the unit's own direct target through the
    # act-section→USC resolver. Only fires when the unit's own prose/href lands on
    # a non-positive title; inherited / relative-prose resolutions are left to the
    # direct path below (a leaf with no own ref keeps inheriting its parent's
    # already-resolved address). A non-positive unit whose only codified channel is
    # a note cross-ref resolves to ``unresolved`` here (a typed holdout finding
    # downstream), never a guessed codified section.
    # The Table III join key for this non-positive target: the amending statute's
    # act key + its enacted PL section. Table III is the all-time superset of the
    # OLRC classification tables; it classifies every act's sections (including the
    # amending PL's), so the same (act-key, act-section) join the classification
    # table fallback uses (step 5) feeds the non-positive Table III branch here.
    t3_act_section = _extract_pl_section_from_instruction_id(instruction_id, statute_id)
    direct_title = _direct_target_title(target_phrase, target_href)
    if direct_title and not nonpositive.is_positive_law_title(int(direct_title)):
        # Non-positive title resolution owns the Act-section → USC address, but
        # its witness intentionally stops at the citation's address.  A direct
        # amendatory operand can still carry a narrower, source-owned child scope
        # (for example, ``by amending subsection (b) to read as follows``).  Apply
        # the same typed singular-anchor refinement used by the positive-law path
        # before returning the non-positive witness; otherwise a subsection
        # replacement is widened back to the whole section at this boundary.
        raw_prefix = re.split(r'["“]', raw_text, maxsplit=1)[0] if raw_text else ""
        witness = nonpositive.resolve_nonpositive_target(
            target_phrase=target_phrase,
            target_href=target_href,
            # NOTE: ``raw_text`` is deliberately NOT passed as the paren/href
            # fallback source — a stray ``(N U.S.C. M)`` cross-citation in the
            # instruction body must never hijack the target (only the unit's OWN
            # phrase/href are consulted). The named-act lane reads ``raw_text`` via
            # the dedicated ``act_name_source`` arg instead, where it can only
            # match a ``Section <sec> of the <Act Name>`` citation, not an
            # arbitrary parenthetical.
            act_name_source=raw_text,
            act_key=statute_id,
            act_section=t3_act_section,
        )
        if witness.address is not None:
            refined, _ = _direct_singular_subunit_anchor(witness.address, raw_prefix)
            return refined, f"nonpositive_{witness.resolve_status}"
        # No codified channel for this non-positive target (note-only / unmapped):
        # held out as the uncodified residual, never guessed onto a section or
        # container through the positive-law target parser.
        return None, "unresolved"

    prose_addr = parse_usc_target_phrase(target_phrase) if target_phrase else None
    href_addr = parse_usc_target_href(target_href) if target_href else None
    container_addr = (
        parse_usc_container_target(target_phrase, target_href or "") if (target_phrase or target_href) else None
    )
    # Section target always beats container target (more specific). If both prose
    # and href give the same path, report agreement.
    raw_prefix = re.split(r'["“]', raw_text, maxsplit=1)[0] if raw_text else ""
    if prose_addr is not None and href_addr is not None:
        if prose_addr.path == href_addr.path:
            refined, _ = _direct_singular_subunit_anchor(prose_addr, raw_prefix)
            return refined, "prose_href_agree"
        # Prose is canonical (the enacted language); href is a converter artifact.
        refined, _ = _direct_singular_subunit_anchor(prose_addr, raw_prefix)
        return refined, "prose"
    if prose_addr is not None:
        refined, _ = _direct_singular_subunit_anchor(prose_addr, raw_prefix)
        return refined, "prose"
    if href_addr is not None:
        refined, _ = _direct_singular_subunit_anchor(href_addr, raw_prefix)
        return refined, "href"
    if container_addr is not None:
        # Some USLM converters retain only a title-level ``<ref>`` on an
        # instruction whose own typed prose names the concrete relative target,
        # e.g. ``Section 2481(a) of such title is amended``.  The container is
        # presentation scope; the relative section grammar is the source-owned
        # semantic target.  Admit it before returning the bare container, using
        # only the title carried by that typed href/prose (never a live-tree
        # lookup).  A title-only href may therefore narrow to one exact section,
        # while an unrelated title-level instruction remains a container target.
        container_title = _address_title(container_addr)
        # Only a title-only converter scope may be narrowed here.  A typed
        # chapter/subchapter container already carries stronger placement
        # context (for example ``Subchapter V ...`` around ``section 2890``);
        # replacing it with a title-root relative parse would silently discard
        # that source witness and move the anchor to the wrong branch.
        container_is_title_only = (
            len(container_addr.path) == 1
            and container_addr.path[0][0] == "title"
        )
        if raw_prefix and container_title and container_is_title_only:
            relative_container = parse_relative_usc_target(
                raw_prefix,
                inherited_title=container_title,
            )
            relative_match = _RELATIVE_PROSE_TARGET_RE.search(raw_prefix)
            relative_match_is_operative = (
                relative_match is not None
                and (
                    "of such title" in relative_match.group(0).casefold()
                    or "of such code" in relative_match.group(0).casefold()
                    or "is amended" in relative_match.group(0).casefold()
                )
            )
            if relative_container is not None and relative_match_is_operative:
                return (
                    _refine_with_subunit_scope_anchor(relative_container, raw_prefix),
                    "container_relative_prose",
                )
        # A source unit can carry an editorial chapter heading/ref while its
        # operative clause says ``Subsection (b) of such section``.  When the
        # typed prior-sibling resolver has already proved that section identity,
        # the container-only channel is presentation context, not a competing
        # target.  Preserve the recovered section and let the typed child-scope
        # refinement below append ``(b)``.  A direct section prose/ref remains
        # authoritative above, so this lane cannot hide a concrete conflict.
        if inherited_via_prior_sibling and inherited_address is not None:
            return (
                _refine_with_subunit_scope_anchor(inherited_address, raw_prefix),
                "inherited",
            )
        return container_addr, "container"

    # A whole-title each-place strike is itself a mutation target, not merely a
    # title-only scope for a nested section instruction.  USLM often flattens the
    # title chapeau into ordinary prose and emits no ``<ref>``/target phrase, so
    # the typed title-scope recognizer is the owning target witness here.  Keep
    # this branch narrower than the general title-only scope lane: only the
    # enacted ``Title N, United States Code, is amended by striking ...`` family
    # may authorize a title-root TEXT_PATCH.
    title_scope_match = _TITLE_SCOPE_EACH_PLACE_RE.search(raw_prefix)
    if title_scope_match is not None:
        return LegalAddress(
            path=(("title", title_scope_match.group("title")),)
        ), "title_scope_each_place"

    # A whole-title chapeau can still carry a concrete section-sibling placement
    # anchor: ``Title N, United States Code, is amended by inserting after section
    # M the following new section``.  The title-only prose is a typed placement
    # scope, not authority to mutate the title root.  Admit it only for the
    # structural node-insert grammar; that parser proves the predecessor label,
    # direction, payload catchline, and created section identity before minting an
    # INSERT.  Other title-only instructions remain a scope-only carrier for
    # nested relative targets and stay unresolved here (§1.1 / §1.3).
    title_scope_insert = _TITLE_ONLY_PROSE_RE.search(target_phrase or raw_prefix)
    if (
        title_scope_insert is not None
        and _INSERT_NODE_AFTER_RE.search(raw_prefix) is not None
    ):
        return LegalAddress(
            path=(("title", title_scope_insert.group("title")),)
        ), RULE_TARGET_TITLE_SCOPE_INSERT_NODE_AFTER

    # Strip the quoted amendment operands before inferring a target from the prose;
    # a USC cross-reference inside the text being struck or inserted is part of the
    # payload, not the target address. The unquoted prefix still carries "Section X",
    # "in section X", and "in subsection (X)" target/anchor cues.
    raw_prefix = re.split(r'["“]', raw_text, maxsplit=1)[0] if raw_text else ""

    # (2) Relative prose under the inherited title. The leaf names a different
    # section than the inherited address (a conforming amendment to a sibling
    # section), so the section comes from the leaf's prose, the title from the
    # inherited address.
    inherited_title = _address_title(inherited_address)
    if raw_prefix and inherited_title:
        rel = parse_relative_usc_target(raw_prefix, inherited_title=inherited_title)
        if rel is not None:
            # A title-only inherited address is a container/title scope, not a
            # complete target.  Preserve the narrowing as a distinct typed
            # resolution so the operation provenance records that the relative
            # section head supplied the missing identity.
            relative_status = (
                "container_relative_prose"
                if inherited_address is not None
                and inherited_address.path
                and len(inherited_address.path) == 1
                and inherited_address.path[0][0] == "title"
                else "relative_prose"
            )
            return _refine_with_subunit_scope_anchor(rel, raw_prefix), relative_status
        bare_section_strike = _parse_bare_section_strike_target(
            raw_prefix,
            inherited_title=inherited_title,
        )
        if bare_section_strike is not None:
            return bare_section_strike, "relative_bare_section_strike"

    # A sibling title scope is weaker than a fully resolved enclosing target: it
    # authorizes only a relative section head and never falls through to the pure
    # inheritance branch below. This prevents a scope-only observation from
    # becoming a title-root mutation when the current unit does not name a section.
    sibling_title = _address_title(sibling_title_scope)
    if raw_prefix and sibling_title:
        rel = parse_relative_usc_target(raw_prefix, inherited_title=sibling_title)
        if rel is not None:
            return (
                _refine_with_subunit_scope_anchor(rel, raw_prefix),
                "sibling_title_relative",
            )
        bare_section_strike = _parse_bare_section_strike_target(
            raw_prefix,
            inherited_title=sibling_title,
        )
        if bare_section_strike is not None:
            return bare_section_strike, "sibling_bare_section_strike"

    # (3) Pure inheritance: the leaf carries no section of its own; it amends the
    # same node the enclosing instruction resolved — refined by any leading
    # "in subsection (X)" anchor so sibling sub-unit edits do not collapse onto the
    # same address (and double-apply at the section-text surface).
    if inherited_address is not None:
        return (
            _refine_with_subunit_scope_anchor(inherited_address, raw_prefix),
            "inherited",
        )

    # (3.5) Plain-prose target stated in the instruction text when no <ref>/phrase
    # was extracted (converter-flattened sections may still carry "Section X of title N"
    # as ordinary text). Non-positive titles are routed through the act-section
    # resolver rather than treated as direct USC addresses.
    if raw_prefix:
        direct_from_raw = parse_usc_target_phrase(raw_prefix)
        if direct_from_raw is not None:
            raw_title = _address_title(direct_from_raw)
            if raw_title and not nonpositive.is_positive_law_title(int(raw_title)):
                witness = nonpositive.resolve_nonpositive_target(
                    target_phrase=raw_prefix,
                    target_href="",
                    act_key=statute_id,
                    act_section=t3_act_section,
                )
                if witness.address is not None:
                    refined, _ = _direct_singular_subunit_anchor(
                        witness.address, raw_prefix
                    )
                    return refined, f"nonpositive_{witness.resolve_status}"
                return None, "unresolved"
            return _refine_with_subunit_scope_anchor(direct_from_raw, raw_prefix), "prose"

    # (3.75) Named-act target without a converter USC ref/parenthetical. Some
    # USLM conversions flatten a citation such as ``Section 1902(a) of the
    # Social Security Act`` into ordinary prose and emit no ``target_phrase`` or
    # ``target_href``. The existing non-positive resolver owns the grounded
    # act-name -> Table III lane; invoke it only on the unquoted target prefix so
    # a named Act inside a struck/inserted payload cannot hijack the target. A
    # missing/ambiguous registry or Table III row remains unresolved, while a
    # unique classified row returns its witnessed USC address and provenance.
    named_act_prefix = target_phrase or raw_prefix
    named_act_citation = (
        nonpositive.parse_named_act_citation(named_act_prefix)
        if named_act_prefix
        else None
    )
    if named_act_citation is not None:
        witness = nonpositive.resolve_nonpositive_target(
            target_phrase=target_phrase,
            target_href=target_href,
            raw_text="",
            act_name_source=named_act_prefix,
        )
        if witness.address is not None:
            if (
                witness.resolve_status
                is nonpositive.NonPositiveResolveStatus.ACT_NAME_TABLE3
                and _named_act_table3_child_scope_is_unproven(
                    witness.address,
                    raw_prefix,
                    act_section=named_act_citation.act_section,
                )
            ):
                # The Table III row is evidence for the named Act section root,
                # not authority to mutate a separately named USC child. Keep
                # the instruction unsupported so the lowerer cannot turn the
                # child strike into a repeal under the mapped root.
                return None, "named_act_subunit_unproven"
            return witness.address, f"nonpositive_{witness.resolve_status}"
        # The source explicitly names an Act section.  If the Act-name/Table III
        # lane cannot prove a codified USC body (including an uncodified ``note``
        # row), stop here: the later amending-PL classification table is a
        # different subject and cannot authorize this target (§1.1 / §1.5).
        return None, "named_act_unresolved"

    # (4) PLAW short-title metadata scope: the enacted preamble names exactly one
    # USC title, and the instruction itself names a section but no title. This is an
    # authoritative source lane, used only when no explicit title or inherited title
    # was available.
    if plaw_title_scope and raw_prefix:
        meta_addr = parse_relative_usc_target(raw_prefix, inherited_title=plaw_title_scope)
        if meta_addr is not None:
            return _refine_with_subunit_scope_anchor(meta_addr, raw_prefix), "metadata_title"
        bare_section_strike = _parse_bare_section_strike_target(
            raw_prefix,
            inherited_title=plaw_title_scope,
        )
        if bare_section_strike is not None:
            return bare_section_strike, "metadata_bare_section_strike"

    # (5) Classification table fallback: when the PLAW carries no USC citation
    # (no <ref href="/us/usc/...">, no prose "Section X of title N"), consult the
    # OLRC classification table — which maps PL section numbers to USC title/section
    # addresses. The table is fetched via Wayback Machine (uscode.house.gov is
    # geo-blocked). This is an evidence-plane lookup, not a guess: the classification
    # table is the authoritative OLRC mapping of enacted PL sections to codified
    # USC sections. §1.1: when the table gives conflicting USC targets for the same
    # PL section, resolve returns None (ambiguity stays visible).
    if classification_index is not None and statute_id:
        pl_section = _extract_pl_section_from_instruction_id(instruction_id, statute_id)
        if pl_section:
            cls_addr = classification_index.resolve(statute_id, pl_section)
            if cls_addr is not None:
                # Refine with any leading sub-unit anchor from the raw_text prose
                # (e.g. "in subsection (b)" → add subsection:b to the resolved
                # section address).
                refined = _refine_with_subunit_scope_anchor(cls_addr, raw_prefix)
                return refined, "classification_table"

    return None, "unresolved"


# Surface-prose fallback for the repeal action family. The typed
# <amendingAction type="repeal"> element is the primary authority; this regex
# is a prefilter fallback when the typed element is absent (AGENTS.md §1.11).
# Hoisted per AGENTS.md §2.4 backtracking discipline and routed through
# compile_classifier_regex (AGENTS.md §2.4 safety lint + prefilter).
_IS_REPEALED_PROSE_RE = compile_classifier_regex(
    r"\bis\s+repealed\b|\bby\s+repealing\b",
    re.IGNORECASE,
    classifier_id="us_amendatory_is_repealed_prose",
)

# Some USLM records type only the first half of a compound amendment as an
# ``amendingAction`` (``delete``), while the prose carries the second half as
# the bare infinitive ``and insert`` rather than the more common ``and
# inserting``.  Keep this as a classifier prefilter: the typed lowerer still
# owns the operand proof, but a bare connector must not route a replacement
# through the pure-strike DELETE branch.
_INSERT_ACTION_PROSE_RE = compile_classifier_regex(
    r"\binserting\b|\band[ \t]+insert\b|\bby[ \t]+insert\b",
    re.IGNORECASE,
    classifier_id="us_amendatory_insert_action_prose",
)


# Formatting-only amendment shapes: "moving X ems to the left/right",
# "aligning the margin of ...", "indenting appropriately". These change
# the OLRC rendering, NOT the statutory text — LawVM's text-level op set
# has no INDENT. They are correctly held out as a named typed finding
# (per AGENTS.md §2.1) rather than falling to us_amendatory_unrecognized_form.
_FORMATTING_ONLY_RE = re.compile(
    r"\bmoving\b.{0,200}?\bems?\b|\baligning\s+the\s+margin\b|\bindenting\s+(?:the\s+)?(?:margins?\s+)?appropriately\b",
    re.IGNORECASE,
)
FORMATTING_ONLY_FINDING_RULE_ID = "us_amendatory_formatting_only_not_text_representable"


def _classify_action(actions: list[str], raw_text: str) -> str:
    """Map the amendingAction verb sequence / prose to a canonical family token."""
    has = set(actions)
    lowered = raw_text.lower()
    # A typed ``add`` action owns an ``adding at the end`` chapeau even when the
    # quoted payload contains operative-looking words such as ``substituting``
    # or ``after``. Restrict the source-shape check to the unquoted prefix so
    # payload prose cannot hijack the action family into ``insert_after``.
    action_prefix = re.split(r'["“]', raw_text, maxsplit=1)[0]
    if (
        "add" in has
        and "insert" not in has
        and _ADD_AT_END_ACTION_PREFIX_RE.search(action_prefix) is not None
    ):
        return "add_at_end"
    if "repeal" in has or _IS_REPEALED_PROSE_RE.search(lowered) is not None:
        return "repeal"
    has_strike = (
        "delete" in has
        or "striking" in lowered
        or re.search(r"\bstrike\b", lowered) is not None
    )
    # A structural ``adding after/before <unit> the following`` clause carries
    # the same typed sibling-splice construction as ``inserting after``.  The
    # source verb is still ``add`` in USLM, so admit it only through the
    # structural recognizer below; generic ``adding after`` prose remains in
    # the add-at-end family unless it supplies this node-level witness.
    has_structural_node_insert = _INSERT_NODE_AFTER_RE.search(raw_text) is not None
    has_insert = (
        "insert" in has
        or _INSERT_ACTION_PROSE_RE.search(lowered) is not None
        or has_structural_node_insert
        or "substitute" in has
        or "substituting" in lowered
    )
    # USLM may serialize adjacent quoted operands without a literal space at the
    # quote boundary (``\u201d before`` becomes ``\u201d before`` in ordinary prose, but
    # ``\u201d before`` can arrive as ``\u201dbefore`` when the closing quote belongs to
    # the ``<quotedText>`` element).  The typed insert-word recognizer owns the
    # direction/operand proof; use it as the classifier prefilter so a phrase
    # insertion is not misrouted to the generic add-at-end family merely because
    # publisher markup elided that presentational space.
    # Direction words inside a quoted replacement are enacted payload, not an
    # ``insert after`` anchor.  Keep the broad legacy prefilter for the other
    # insert families (their typed recognizers below still prove operands), but
    # fence it off for the already-registered unanchored subsection-range shape.
    # Without that boundary, PL 116-283 §1055 ``inserting ... new subsections``
    # was misclassified as ``insert_after`` only because the payload said ``the
    # day before ...`` and bypassed its typed residual.
    action_prefix_lower = action_prefix.lower()
    unanchored_subsection_range = (
        _UNANCHORED_SUBSECTION_RANGE_INSERT_RE.search(raw_text) is not None
    )
    has_anchor = (
        (
            not unanchored_subsection_range
            and (" after " in lowered or " before " in lowered)
        )
        or re.search(r"\b(?:after|before)\b", action_prefix_lower) is not None
        or _INSERT_WORD_ANCHOR_DIRECTION_RE.search(raw_text) is not None
    )
    # Strike-and-insert has priority over redesignate when BOTH verbs are present
    # in the raw_text: a subsection that says "as so redesignated, by striking X
    # and inserting Y" is a strike_insert follow-on on a redesigned subsection,
    # NOT a redesignation. The parent's amendingAction type="redesignate" leaks
    # into the child's actions list; without this priority, the child is
    # misclassified as redesignate (975 instructions on title 10 2018->2020).
    if has_strike and has_insert:
        if (
            _END_PUNCT_STRIKE_INSERT_RE.search(raw_text) is not None
            or _STRUCTURED_END_PUNCT_STRIKE_RE.search(raw_text) is not None
        ):
            return "strike_insert_end_punct"
        if _strike_punct_word_anchor_match(raw_text) is not None:
            return "strike_insert_punct_word_anchor"
        if _PUNCT_WORD_RE.search(raw_text) is not None:
            return "strike_insert_punct_word"
        return "strike_insert"
    if has_strike and not has_insert:
        if _STRIKE_SECOND_PERIOD_AT_END_RE.search(raw_text) is not None:
            return "strike_second_period_at_end"
        if _strike_duplicate_punct_match(raw_text) is not None:
            return "strike_duplicate_punct"
        if _strike_punct_after_dash_match(raw_text) is not None:
            return "strike_punct_after_dash"
        if _strike_punct_after_quoted_match(raw_text) is not None:
            return "strike_punct_after_quoted"
        return "strike"
    # Past-tense ``redesignated`` is historical context (for example, "as so
    # transferred and redesignated, is amended to read ..."), not an operative
    # redesignation. The surface fallback therefore admits only the infinitive /
    # present-participle forms; typed ``amendingAction type=redesignate`` remains
    # authoritative through the ``has`` branch.
    # ``to read as follows`` belongs to the typed amendatory chapeau.  Search
    # only the unquoted action prefix: a replacement payload may legitimately
    # discuss a later ``redesignate`` operation, but payload prose must never
    # hijack the owning action family (§1.11 / §1.12).  This check precedes the
    # redesignation fallback so the amend-to-read branch wins deterministically.
    if (
        ("amend" in has and "to read" in action_prefix_lower)
        or "to read as follows" in action_prefix_lower
        or "reads as follows" in action_prefix_lower
    ):
        return "amend_to_read"
    if "redesignate" in has or (
        re.search(r"\bredesignat(?:e|ing)\b", lowered) is not None
        and not (has_strike or has_insert)
    ):
        if _SENTENCE_REDESIGNATE_RE.search(action_prefix) is not None:
            return "sentence_redesignate"
        if _CHAPTER_ANALYSIS_REDESIGNATE_RE.search(action_prefix) is not None:
            return "chapter_analysis_redesignate"
        return "redesignate"
    if (
        has_insert
        and (
            has_anchor
            or _INSERT_AT_END_SUBUNIT_RE.search(raw_text) is not None
            or _INSERT_AT_END_NEW_SUBUNIT_RE.search(action_prefix) is not None
        )
        and not has_strike
    ):
        # ``_END_PUNCT_INSERT_RE`` also accepts a positional ``of the first
        # sentence`` descriptor.  That endpoint is not the terminal boundary
        # owned by the end-punctuation family; keep the source on the typed
        # sentence-anchor residual instead.  The established ``last sentence``
        # form remains executable because it names the node's terminal mark and
        # is intentionally outside this classifier.
        if _SENTENCE_POSITIONAL_INSERT_RE.search(raw_text) is not None:
            return "insert_after"
        if (
            _INSERT_END_PUNCT_STRUCTURAL_RE.search(action_prefix) is not None
            or _INSERT_END_PUNCT_PREFIX_RE.search(action_prefix) is not None
            or _END_PUNCT_INSERT_RE.search(raw_text) is not None
        ):
            return "insert_end_punct"
        return "insert_after"
    if "add" in has and "at the end" in lowered:
        return "add_at_end"
    if ("add" in lowered and ("the following" in lowered or "at the end" in lowered)) or "adding at the end" in lowered:
        return "add_at_end"
    if "add" in has or "insert" in has:
        return "add_at_end"
    # Formatting-only amendments (ems/margin moves, indenting) change the OLRC
    # rendering, NOT the statutory text. LawVM's text-level op set has no INDENT;
    # the instruction is correctly held out as a typed finding per §2.1.
    if _FORMATTING_ONLY_RE.search(lowered) is not None:
        return "formatting_only"
    return "unknown"


def _redesignate_destination(raw_text: str, target: LegalAddress) -> tuple[LegalAddress, LegalAddress] | None:
    """Parse ``redesignating X as Y`` into ``(from, to)`` addresses (single-unit form).

    Strips ``as added by X`` and ``as redesignated by Y`` parenthetical modifiers
    and the ``and indenting appropriately`` formatting clause before matching —
    these are contextual annotations, not redesignation operands. Matched via the
    module-scope ``_REDESIGNATE_DESTINATION_RE`` (hoisted for backtracking
    discipline, AGENTS.md §2.4) rather than a per-call ``re.search``.
    """
    normalized = _strip_redesignate_modifiers(raw_text)
    m = _REDESIGNATE_DESTINATION_RE.search(normalized)
    if m is None:
        # A singular operand may carry the lineage marker between the source
        # and destination: ``paragraph (7), as so redesignated, as paragraph
        # (8)``.  Admit only this exact comma-bounded shape on the raw text.
        # Parent-context forms (``... of paragraph (3), as so redesignated``)
        # deliberately do not match, because stripping that context would
        # broaden a child operation to the enclosing target (§1.0 / §1.5).
        m = _REDESIGNATE_BARE_CONTEXT_DESTINATION_RE.search(raw_text)
    if m is None:
        return None
    named = m.groupdict()
    if named.get("from_kind") is not None:
        from_kind = named["from_kind"].lower()
        to_kind = named["to_kind"].lower()
        from_label = named["from_label"]
        to_label = named["to_label"]
    else:
        # The lineage-marker recognizer has only positional label groups.  Its
        # source/destination kind is necessarily the same and is inferred from
        # the enclosing target's ladder position below.
        from_label, to_label = m.group(1), m.group(2)
        from_kind = ""
        to_kind = ""
    parent = target  # target resolves to the enclosing section/subsection
    leaf_index = max(parent.depth() - 2, 0)
    inferred_kind = from_kind
    if not inferred_kind and target.path and target.path[-1][1] == from_label:
        # The bare lineage-marker form omits the operand kinds.  When target
        # resolution already refined to the named source label, its typed leaf
        # kind is the authoritative witness; do not re-infer a lower level from
        # the path depth and append a phantom child.
        inferred_kind = target.path[-1][0]
    inferred_kind = inferred_kind or _label_level(from_label, leaf_index)
    # A direct target may already have been refined by the explicit singular
    # operand (``... redesignating subsection (c) ...``).  Do not append the
    # source label a second time: that would create a phantom child such as
    # ``.../subsection:c/clause:c`` and violate target conservation.
    if target.path and target.path[-1] == (inferred_kind, from_label):
        from_addr = target
        parent_path = target.path[:-1]
    else:
        from_addr = LegalAddress(path=(*parent.path, (inferred_kind, from_label)))
        parent_path = parent.path
    to_addr = LegalAddress(path=(*parent_path, (to_kind or inferred_kind, to_label)))
    return from_addr, to_addr


_KIND_WORDS = "subsection|paragraph|subparagraph|clause|subclause|item"
# A bounded prefilter for the explicit multi-target chapeau family.  The parser
# below owns the parenthesised-chain grammar; this predicate only routes the
# source shape into it and never authorizes replay by itself.
_EXPLICIT_SUBUNIT_TARGET_LIST_HEAD_RE = compile_classifier_regex(
    rf"^in[ \t]{{1,20}}(?P<kind>{_KIND_WORDS})s?[ \t]{{1,20}}",
    re.IGNORECASE,
    classifier_id="us.amendatory.explicit_subunit_target_list_head",
)
_EXPLICIT_SUBUNIT_TARGET_LIST_EMBEDDED_HEAD_RE = compile_classifier_regex(
    rf"\bin[ \t]{{1,20}}(?P<kind>{_KIND_WORDS})s?[ \t]{{1,20}}",
    re.IGNORECASE,
    classifier_id="us.amendatory.explicit_subunit_target_list_embedded_head",
)
_EXPLICIT_SUBUNIT_TARGET_LIST_ACTION_RE = compile_classifier_regex(
    r"^(?:by[ \t]{1,20}|and[ \t]{1,20}by[ \t]{1,20}|and[ \t]{1,20})"
    r"(?:inserting|striking|adding|amending|redesignating|renumbering|"
    r"transferring|substituting|deleting|repealing)\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.explicit_subunit_target_list_action",
)
_EXPLICIT_SUBUNIT_TARGET_LIST_STRIKE_PREFIX_RE = compile_classifier_regex(
    r"\bstriking[ \t]*$",
    re.IGNORECASE,
    classifier_id="us.amendatory.explicit_subunit_target_list_strike_prefix",
)
_EXPLICIT_SUBUNIT_TARGET_LIST_QUOTED_RE = re.compile(
    r"“[^”]{0,400}”|\"[^\"]{0,400}\""
)
# A bounded parent qualifier in the same chapeau family, for example
# ``in paragraphs (1) and (2) of subsection (b), by inserting ...``.  This
# predicate only exposes the typed parenthesised chain to the parser below;
# it never authorizes a replay target on its own.
_EXPLICIT_SUBUNIT_TARGET_LIST_PARENT_RE = compile_classifier_regex(
    rf"of[ \t]{{1,20}}"
    rf"(?P<kind>{_KIND_WORDS})[ \t]{{1,20}}"
    r"(?P<label>\([0-9A-Za-z]{1,32}\))",
    re.IGNORECASE,
    classifier_id="us.amendatory.explicit_subunit_target_list_parent",
)
_EXPLICIT_SUBUNIT_TARGET_LIST_PARENT_THE_RE = compile_classifier_regex(
    rf"of[ \t]{{1,20}}the[ \t]{{1,20}}"
    rf"(?P<kind>{_KIND_WORDS})[ \t]{{1,20}}"
    r"(?P<label>\([0-9A-Za-z]{1,32}\))",
    re.IGNORECASE,
    classifier_id="us.amendatory.explicit_subunit_target_list_parent_the",
)


@dataclass(frozen=True, slots=True)
class _ExplicitSubunitTargetList:
    """One source-owned list of explicit USC sub-unit descent chains."""

    kind: str
    chains: tuple[tuple[tuple[str, str], ...], ...]


def _parse_explicit_subunit_target_list(
    raw_text: str,
) -> _ExplicitSubunitTargetList | None:
    """Parse an explicit plural target list and its typed parent, safely.

    The source noun fixes the first USC ladder level; each parenthesised tail is
    typed by the same positional descent parser used by ordinary target refs.
    A parent qualifier may follow the list (``in paragraphs (1) and (2) of
    subsection (b), by <action>``); the returned chains include that parent so
    callers cannot widen a child patch back to the enclosing section.  A list
    is admitted only when its complete separator grammar is present and the
    remaining chapeau starts a known amendatory action.  Quoted operands are
    excluded before parsing, so text being inserted cannot smuggle a target
    list into replay authority.
    """
    if not raw_text:
        return None
    surface = re.split(r"[\"“]", raw_text, maxsplit=1)[0].strip()
    if surface.startswith("("):
        close = surface.find(")")
        if close <= 1 or not surface[1:close].isalnum():
            return None
        surface = surface[close + 1 :].lstrip()
    head = _EXPLICIT_SUBUNIT_TARGET_LIST_HEAD_RE.match(surface)
    if head is None:
        return None
    kind = head.group("kind").casefold()
    cursor = head.end()
    chains: list[tuple[str, ...]] = []

    while True:
        while cursor < len(surface) and surface[cursor].isspace():
            cursor += 1
        labels: list[str] = []
        while cursor < len(surface) and surface[cursor] == "(":
            close = surface.find(")", cursor + 1)
            if close <= cursor + 1:
                return None
            label = surface[cursor + 1 : close]
            if not label.isalnum():
                return None
            labels.append(label)
            cursor = close + 1
            while cursor < len(surface) and surface[cursor].isspace():
                cursor += 1
        if not labels:
            return None
        chains.append(tuple(labels))

        # A comma may terminate the list before ``by`` or introduce ``and``;
        # a bare ``and`` must introduce another parenthesised chain.  Anything
        # else remains part of the action suffix and is checked below.
        while cursor < len(surface) and surface[cursor].isspace():
            cursor += 1
        if cursor < len(surface) and surface[cursor] == ",":
            cursor += 1
            while cursor < len(surface) and surface[cursor].isspace():
                cursor += 1
            if surface[cursor : cursor + 3].casefold() == "and":
                if _EXPLICIT_SUBUNIT_TARGET_LIST_ACTION_RE.match(
                    surface[cursor:]
                ) is not None:
                    break
                after_and = cursor + 3
                if after_and < len(surface) and surface[after_and].isalnum():
                    if _EXPLICIT_SUBUNIT_TARGET_LIST_ACTION_RE.match(
                        surface[cursor:]
                    ) is None:
                        break
                    break
                cursor = after_and
                while cursor < len(surface) and surface[cursor].isspace():
                    cursor += 1
                if cursor < len(surface) and surface[cursor] == "(":
                    continue
                break
            if cursor < len(surface) and surface[cursor] == "(":
                continue
            break
        if surface[cursor : cursor + 3].casefold() == "and":
            if _EXPLICIT_SUBUNIT_TARGET_LIST_ACTION_RE.match(
                surface[cursor:]
            ) is not None:
                break
            after_and = cursor + 3
            if after_and < len(surface) and surface[after_and].isalnum():
                if _EXPLICIT_SUBUNIT_TARGET_LIST_ACTION_RE.match(
                    surface[cursor:]
                ) is None:
                    return None
                break
            cursor = after_and
            while cursor < len(surface) and surface[cursor].isspace():
                cursor += 1
            if cursor < len(surface) and surface[cursor] == "(":
                continue
            return None
        break

    if len(chains) < 2:
        return None

    # ``of subsection (b)`` is a source-owned parent scope, not prose to be
    # ignored.  Consume it before checking the action suffix and carry its
    # typed descent into every member chain.  A malformed parent (for example
    # ``of section 4``) is deliberately left in the suffix, which fails the
    # action recognizer instead of falling back to a section-wide patch.
    parent_segments: tuple[tuple[str, str], ...] = ()
    parent_match = _EXPLICIT_SUBUNIT_TARGET_LIST_PARENT_THE_RE.match(
        surface, cursor
    ) or _EXPLICIT_SUBUNIT_TARGET_LIST_PARENT_RE.match(surface, cursor)
    if parent_match is not None:
        parent_kind = parent_match.group("kind").casefold()
        parent_label_token = parent_match.group("label")
        parent_label = parent_label_token[1:-1]
        if not parent_label.isalnum():
            return None
        parent_label_values = [parent_label]
        cursor = parent_match.end()
        while len(parent_label_values) < 8:
            while cursor < len(surface) and surface[cursor].isspace():
                cursor += 1
            if cursor >= len(surface) or surface[cursor] != "(":
                break
            close = surface.find(")", cursor + 1)
            if close <= cursor + 1:
                return None
            label = surface[cursor + 1 : close]
            if not label.isalnum() or len(label) > 32:
                return None
            parent_label_values.append(label)
            cursor = close + 1
        parent_labels = parent_label_values
        parent_level = _USC_LEVELS.index(parent_kind)
        typed_parent = [(parent_kind, parent_labels[0])]
        typed_parent.extend(
            _type_usc_segment_chain(
                parent_labels[1:], start_frontier=parent_level
            )
        )
        parent_levels = tuple(_USC_LEVELS.index(kind) for kind, _ in typed_parent)
        if any(
            left >= right
            for left, right in zip(parent_levels, parent_levels[1:], strict=False)
        ):
            return None
        parent_segments = tuple(typed_parent)
        while cursor < len(surface) and surface[cursor].isspace():
            cursor += 1
        if cursor < len(surface) and surface[cursor] == ",":
            cursor += 1
    suffix = surface[cursor:].strip()
    if _EXPLICIT_SUBUNIT_TARGET_LIST_ACTION_RE.match(suffix) is None:
        return None

    first_level = _USC_LEVELS.index(kind)
    typed_chains: list[tuple[tuple[str, str], ...]] = []
    for chain_labels in chains:
        typed = [(kind, chain_labels[0])]
        typed.extend(
            _type_usc_segment_chain(
                list(chain_labels[1:]), start_frontier=first_level
            )
        )
        full_chain = (*parent_segments, *typed)
        levels = tuple(
            _USC_LEVELS.index(segment_kind) for segment_kind, _ in full_chain
        )
        if any(
            left >= right
            for left, right in zip(levels, levels[1:], strict=False)
        ):
            # The parent must be strictly shallower than the listed member;
            # rejecting an impossible descent preserves the source target
            # boundary instead of silently broadening it.
            return None
        typed_chains.append(tuple(full_chain))
    return _ExplicitSubunitTargetList(kind=kind, chains=tuple(typed_chains))


def _parse_embedded_strike_target_list(
    raw_text: str,
) -> _ExplicitSubunitTargetList | None:
    """Parse ``striking OLD in paragraphs ..., and inserting NEW`` scope.

    The list is embedded after a typed quoted OLD operand rather than at the
    start of the chapeau.  Only the unquoted prefix is searched, and it must end
    in the source-owned ``striking`` action; a paragraph list mentioned in a
    target citation or quoted payload therefore cannot acquire replay authority.
    """
    if not raw_text:
        return None
    surface = _EXPLICIT_SUBUNIT_TARGET_LIST_QUOTED_RE.sub(" ", raw_text).strip()
    head = _EXPLICIT_SUBUNIT_TARGET_LIST_EMBEDDED_HEAD_RE.search(surface)
    if head is None:
        return None
    prefix = surface[: head.start()].rstrip()
    if _EXPLICIT_SUBUNIT_TARGET_LIST_STRIKE_PREFIX_RE.search(prefix) is None:
        return None
    return _parse_explicit_subunit_target_list(surface[head.start() :])


# A comma/"and"-separated list of parenthesised labels: ``(a), (c), (f), and
# (g)`` or ``(B) and (C)``. A single label is handled by the singular-unit
# recognizers; list forms are admitted only when at least two members are named.
_LABEL_LIST = r"\((?:[0-9A-Za-z]+)\)(?:\s*(?:,\s*and\s+|,\s*|\s+and\s+)\([0-9A-Za-z]+\))+"
# Structural-action trailing punctuation in nested conforming-amendment lists:
# a unit's raw text is often "(A) by striking subsection (X); and" or "(B) by
# redesignating paragraphs ...;".  The recognizers below must consume the
# trailing list conjunction/terminator, not require the raw text to end exactly
# after the label.
_STRUCTURAL_ACTION_TRAIL = r"(?:\s*[.,;])?(?:\s*and\b\s*)?$"
_STRIKE_UNIT_RE = re.compile(
    rf"by\s+striking\s+(?P<kind>{_KIND_WORDS})\s+\((?P<label>[0-9A-Za-z]+)\)" + _STRUCTURAL_ACTION_TRAIL,
    re.IGNORECASE,
)
# Positional qualifiers occur before the named structural unit in a small but
# meaningful drafting family (for example, ``by striking the first paragraph
# (1)``). The qualifier is not a legal-address segment: it selects an
# occurrence among duplicate labels. Strip it only to expose the existing
# structural parser, and carry the fact forward as a typed ordinal finding.
_STRIKE_ORDINAL_TIEBREAKER_PREFIX_RE = compile_classifier_regex(
    r"(striking )(?:the )?"
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
    r"(?= (?:subsection|paragraph|subparagraph|clause|subclause|item)\s\([0-9A-Za-z]+\))",
    re.IGNORECASE,
    classifier_id="us.amendatory.strike_structural_ordinal_prefix",
)
# A strike-subsection instruction with FUTURE-effective language ("Effective on
# the date that is N ... after …", "On the date that is ...", "Effective <date>,
# …", "shall take effect …") is a SUNSET / deferred repeal, not an in-window
# amendment. The temporal layer owns it; lowering it to an immediate REPEAL would
# (wrongly) delete a node that is still in force in the window's after edition.
# We refuse to lower these as immediate ops.
#
# Routed through ``compile_classifier_regex`` (Wave 5 migration, regex review M4)
# so the backtracking lint and required-literal prefilter are enforced (AGENTS.md
# §2.4). The bare ``effective``/``on the date``/``sunset``/``expires`` literals
# anchor the prefilter; the trailing alternations are all bounded literal words.
_FUTURE_EFFECTIVE_RE = compile_classifier_regex(
    r"effective\s+(?:on\s+the\s+date|as\s+of\s+the\s+date|[A-Z][a-z]+\s+\d|\w+\s+\d{1,2},\s*\d{4})"
    r"|on\s+the\s+date\s+that\s+is\b"
    r"|(?:^|\W)(?:sunset|expires?|terminates?)\s+(?:on|after)\b"
    r"|shall\s+take\s+effect\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.future_effective_re",
)
# Terminal punctuation edits where the struck anchor is described positionally.
# Pattern A: "striking the period [at the end [of paragraph (2)]] and inserting
# '<replacement>'" — the anchor is positional, the replacement is the quoted
# insertion. The optional "of (paragraph|subparagraph|...)(label)" clause names
# the sub-unit whose trailing punctuation is edited; when captured, the lowerer
# drills the target one level deeper (e.g. resolved `subsection (b)` +
# `of paragraph (2)` → op target `paragraph:2`) so the op anchors on the named
# child's terminal period, NOT the parent's. The nested chain form — `(1)(A)`,
# `(3)(B)(ii)` — is captured too but left for the handler to refuse (multi-level
# drilling cannot be safely resolved from prose alone). Quoted replacements are
# bounded to 1500 chars (the enacted literal is often a one-clause insert, but
# the source can carry a several-sentence continuation; the old 300-char cap
# silently blocked typed terminal patches). The bound remains finite so this
# classifier cannot scan an unbounded operand.
# The insert form accepts THREE shapes: a quoted replacement ``"<text>"``, a
# punctuation word ``a period/semicolon/comma``, or the ``the following:
# "<text>"`` connector form. The "the following:" form is a common drafting
# idiom for multi-clause inserts at the end of a sentence — the period is
# replaced with the new continued clause. Without it, the form falls into the
# generic strike_insert missing-operands finding. Source witness: PL 108-7
# §"(ii) by striking the period at the end and inserting the following: ..."`.
# Pattern B: "striking '<old>' at the end ... and inserting '<replacement>'" —
# the struck anchor is a QUOTED literal (e.g. `"; and"`), not a named
# punctuation word. The insert is EITHER a quoted replacement OR a "a
# semicolon/comma/period" word (`word_ins_end`). The word form is common in
# nested conforming-amendment lists: `by striking "; and" at the end of
# paragraph (2) and inserting a period`. Without it, the regex misses and the
# instruction falls into the generic strike_insert missing-operands finding.
# Source witness: PL 108-136 §3058 "(iv) by striking "; and" at the end of
# paragraph (2) and inserting a period; and".
_END_PUNCT_STRIKE_INSERT_RE = re.compile(
    r"(?:"
    r"striking\s+(?:at\s+(?:the\s+)?end(?:ing)?\s+)?"
    r"(?:the\s+)?(?P<struck_punct>period|semicolon|comma|colon)"
    r"(?:\s+at\s+(?:the\s+)?end(?:ing)?)?"
    r"(?:\s+of\s+(?:(?:the|such)\s+)?(?P<punct_subunit_kind>section|subsection|paragraph|subparagraph|clause|subclause|item)"
    r"(?:\s+\((?P<punct_subunit_label>[0-9A-Za-z]+)\)(?P<punct_subunit_extra>(?:\([0-9A-Za-z]+\))*))?)?"
    # A bare colon may sit directly after ``inserting`` (``inserting: “…”``),
    # as in PL 116-94 §406(1). It is a connector, not an operand; keep the
    # same typed terminal-punctuation proof for the quoted replacement.
    r"(?:,\s+as\s+(?:so\s+)?redesignated(?:\s+by\s+(?:section|subsection|paragraph|subparagraph|clause|subclause)\s+\([0-9A-Za-z]+\))?)?\s*,?\s+and\s+(?:by\s+)?inserting"
    r"(?:[ \t]{0,3}:[ \t]*|[ \t]+)"
    r"(?:the\s+following:\s*)?(?:a\s+)?(?:[\"“”'](?P<quoted_ins>[^\"“”']{0,1500})[\"“”']|(?P<word_ins>a\s+(?:semi[- ]?colon|comma|period)))"
    # Pattern B: the struck anchor is a QUOTED literal (e.g. ``"; and"``), not a
    # named punctuation word. We capture parallel groups ``punct_subunit_kind_b``
    # / ``_label_b`` / ``_extra_b`` (Python's re forbids redefining a group name
    # in alternations) so the dispatch drills the target one level deeper when
    # prose names the sub-unit (e.g. ``striking "; and" at the end of paragraph
    # (2)`` -> op target paragraph:2, NOT the enclosing subsection b).
    r"|striking\s+[\"“”'](?P<quoted_old_end>[^\"“”']{0,300})[\"“”']\s+at\s+(?:the\s+)?end"
    r"(?:\s+of\s+(?:(?:the|such)\s+)?(?P<punct_subunit_kind_b>section|subsection|paragraph|subparagraph|clause|subclause|item)"
    r"(?:\s+\((?P<punct_subunit_label_b>[0-9A-Za-z]+)\)(?P<punct_subunit_extra_b>(?:\([0-9A-Za-z]+\))*))?)?"
    r"[^\"“”']{0,400}?and\s+(?:by\s+)?inserting\s+(?:a\s+)?(?:[\"“”'](?P<quoted_new_end>[^\"“”']{0,1500})[\"“”']|(?P<word_ins_end>a\s+(?:semi[- ]?colon|comma|period)))"
    # Variant B2: the old quoted punctuation is implicitly terminal because
    # the inserted punctuation is explicitly described as "at the end".
    r"|striking\s+[\"“”'](?P<quoted_old_post_end>[^\"“”']{0,300})[\"“”']\s+and\s+(?:by\s+)?"
    r"inserting\s+(?P<word_ins_post_end>a\s+(?:semi[- ]?colon|comma|period))\s+at\s+(?:the\s+)?end"
    # Pattern D: a named punctuation anchor followed by a quoted replacement
    # whose terminal position is stated after the insertion (for example,
    # ``striking the period and inserting “; and” at the end of subparagraph
    # (D)``).  The bounded endpoint keeps this distinct from an ordinary phrase
    # swap and preserves the source-owned terminal boundary.
    r"|striking\s+(?:the\s+)?(?P<struck_punct_terminal_post>period|semicolon|comma)"
    r"\s+and\s+(?:by\s+)?inserting\s+(?:a\s+)?"
    r"(?:[\"“”'](?P<quoted_new_terminal_post>[^\"“”']{0,1500})[\"“”']|(?P<word_ins_terminal_post>a\s+(?:semi[- ]?colon|comma|period)))"
    r"\s+at\s+(?:the\s+)?end"
    r"(?:\s+of\s+(?:(?:the|such)\s+)?(?P<punct_subunit_kind_terminal_post>section|subsection|paragraph|subparagraph|clause|subclause|item)"
    r"(?:\s+\((?P<punct_subunit_label_terminal_post>[0-9A-Za-z]+)\)(?P<punct_subunit_extra_terminal_post>(?:\([0-9A-Za-z]+\))*))?)?"
    # Variant C: a named punctuation anchor is applied to a list of structural
    # siblings: ``striking the semicolon at the end of paragraphs (1), (2), and
    # (3) ... and inserting a period``. The lowerer emits one patch per named
    # child so the list cannot collapse into a section-wide last-occurrence edit.
    rf"|striking\s+(?:the\s+)?(?P<struck_punct_list>period|semicolon|comma)\s+at\s+(?:the\s+)?end\s+of\s+"
    rf"(?P<punct_list_each>each\s+of\s+)?(?P<punct_list_kind>section|subsection|paragraph|subparagraph|clause|subclause|item)s\s+(?P<punct_list_labels>{_LABEL_LIST})"
    r"(?:,\s+as\s+so\s+redesignated)?\s*,?\s+and\s+(?:by\s+)?inserting\s+"
    r"(?P<word_ins_list>a\s+(?:semi[- ]?colon|comma|period))"
    r")"
    + _STRUCTURAL_ACTION_TRAIL,
    re.IGNORECASE,
)

# A quotedContent terminal-punctuation payload can carry structural quote markers
# inside its text (``“; or“(3) ...”``).  The ordinary quoted-literal recognizer
# deliberately excludes nested opening quotes, so this narrow classifier routes the
# source to the typed payload parser below without treating the raw marker as an
# operand.  The parser still requires a CONTENT IRNode and a resolved structural
# target before it can mint a TEXT_PATCH.
_STRUCTURED_END_PUNCT_STRIKE_RE = compile_classifier_regex(
    r"\bstriking (?:the )?period at the end and inserting the following\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.structured_end_punct_strike",
)


@dataclass(frozen=True, slots=True)
class _StructuredEndPunctInsert:
    """Typed terminal insert proven by a structural ``quotedContent`` payload."""

    replacement: str
    normalized_quote_markers: bool


def _parse_structured_end_punct_insert(
    raw_text: str,
    target: LegalAddress,
    payload_node: IRNode | None,
) -> _StructuredEndPunctInsert | None:
    """Prove the source-order terminal insert with a typed payload.

    The surface classifier only routes the bounded ``before ... at the end the
    following`` spelling.  Replay authority additionally requires a concrete
    structural target, a non-empty CONTENT payload, and at least one labelled
    structural child.  The payload text is the source-owned replacement witness;
    repeated smart quotes immediately before child markers are transport wrappers
    and are normalized before the text-patch waist.
    """
    match = _INSERT_END_PUNCT_STRUCTURAL_RE.search(raw_text)
    if match is None or payload_node is None or payload_node.kind is not IRNodeKind.CONTENT:
        return None
    target_kind = target.leaf_kind()
    if not target.path or (
        target_kind != "section" and target_kind not in _STRUCTURAL_UNIT_KINDS
    ):
        return None
    if not payload_node.text or not payload_node.children:
        return None
    structural_children = tuple(
        child
        for child in payload_node.children
        if child.kind in {
            IRNodeKind.SUBSECTION,
            IRNodeKind.PARAGRAPH,
            IRNodeKind.SUBPARAGRAPH,
            IRNodeKind.BLOCK,
            IRNodeKind.ITEM,
        }
        and child.label is not None
    )
    if len(structural_children) != len(payload_node.children):
        return None
    payload_text = _peel_enclosing_quotes(_collapse_ws_strip(payload_node.text))
    normalized_text, normalized_markers = _normalize_structural_quote_markers(
        payload_text
    )
    if not normalized_text:
        return None
    return _StructuredEndPunctInsert(
        replacement=normalized_text,
        normalized_quote_markers=normalized_markers,
    )


def _parse_structured_end_punct_strike_insert(
    raw_text: str,
    target: LegalAddress,
    payload_node: IRNode | None,
) -> str | None:
    """Prove a terminal patch whose inserted phrase is a typed quotedContent block.

    USLM sometimes wraps a nested paragraph marker in repeated smart quotes.  In
    that shape the surface quoted-literal regex cannot safely capture the insertion,
    but the source-owned ``quotedContent`` node still carries the exact replacement
    text.  Require both the narrow surface construction and a CONTENT payload on a
    named structural target; otherwise the caller emits the existing typed residual.
    """
    if _STRUCTURED_END_PUNCT_STRIKE_RE.search(raw_text) is None:
        return None
    if payload_node is None or payload_node.kind is not IRNodeKind.CONTENT:
        return None
    # A terminal punctuation patch may name the enclosing section itself when
    # the source says e.g. ``Subsection (a) of such section ... striking the
    # period at the end``.  This is still a bounded text mutation: the typed
    # terminal selector owns only the section's final punctuation, and the
    # quotedContent payload remains the insertion witness.  Do not broaden this
    # to a whole-section REPLACE; section is admitted only for this exact
    # terminal-punctuation family.
    target_kind = target.leaf_kind()
    if not target.path or (
        target_kind != "section" and target_kind not in _STRUCTURAL_UNIT_KINDS
    ):
        return None
    replacement = _peel_enclosing_quotes(_collapse_ws_strip(payload_node.text))
    return replacement or None
_QUOTED_STRIKE_AT_END_RE = re.compile(
    r"\bstriking\s+[\"“”'][^\"“”']{1,300}[\"“”']\s+at\s+the\s+end\b",
    re.IGNORECASE,
)
# Source-language terminal strikes sometimes name the child whose endpoint is
# edited (``striking "and" at the end of paragraph (4)``).  This is a routing
# classifier only; the parser below requires one extraction-owned quoted operand
# and an address whose resolved parent can own the named child.  Keeping the
# child in the typed target prevents the generic enclosing-node last-occurrence
# selector from deleting an unrelated token.
_QUOTED_STRIKE_AT_END_SUBUNIT_RE = compile_classifier_regex(
        r"\bstriking\s+[\"“”'](?P<old>[^\"“”']{1,300})[\"“”']\s+"
        r"at\s+(?:the[ ]|such[ ])?end\s+of\s+(?:the[ ]|such[ ])?"
    r"(?P<kind>section|subsection|paragraph|subparagraph|clause|subclause|item|sub-item)"
    r"\s+\((?P<label>[0-9A-Za-z]+)\)\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.quoted_strike_at_end_subunit",
)


@dataclass(frozen=True, slots=True)
class _QuotedStrikeAtEndSubunit:
    """Typed quoted terminal strike with an explicit structural child scope."""

    target: LegalAddress
    match_text: str


_QUOTED_STRIKE_AT_END_PARENT_KINDS: dict[str, frozenset[str]] = {
    "subsection": frozenset({"section"}),
    "paragraph": frozenset({"section", "subsection"}),
    "subparagraph": frozenset({"paragraph", "subsection"}),
    "clause": frozenset({"paragraph", "subparagraph"}),
    "subclause": frozenset({"clause", "subparagraph"}),
    "item": frozenset({"paragraph", "subparagraph"}),
    "sub-item": frozenset({"item", "subparagraph"}),
    "section": frozenset(),
}


def _parse_quoted_strike_at_end_subunit(
    match: re.Match[str], quoted: list[str], address: LegalAddress
) -> _QuotedStrikeAtEndSubunit | None:
    """Validate the typed quote and append exactly one source-named child.

    The surface match supplies only a candidate.  Admission requires exactly one
    extracted ``quotedText`` operand, equality with the captured literal, and a
    resolved address whose leaf is either the named unit itself or its proven
    immediate parent kind.  A shallower/ambiguous address remains a finding.
    """

    if len(quoted) != 1:
        return None
    match_text = _collapse_inner_ws(match.group("old"))
    if quoted[0] != match_text:
        return None
    kind = match.group("kind").lower()
    label = match.group("label")
    if not address.path:
        return None
    parent_kind, parent_label = address.path[-1]
    if kind == parent_kind:
        if label != parent_label:
            return None
        target = address
    else:
        if parent_kind not in _QUOTED_STRIKE_AT_END_PARENT_KINDS.get(kind, frozenset()):
            return None
        target = LegalAddress(path=(*address.path, (kind, label)))
    return _QuotedStrikeAtEndSubunit(target=target, match_text=match_text)


# Terminal punctuation insert: covers the two drafting word orders.
# Form A (existing): "inserting '<X>' before/after the period [at the end]".
# Form B (new): "inserting before/after the period [at the end] [the following:]
# '<X>'" — the inserted text is quoted AFTER the connector, not before. The
# dominant un-lowered `insert-after` family in the 2026-06-24 scan (~2,010 rows)
# carries Form B's "before the period at the end the following: ..." shape.
# Form C: "inserting before/after the <punct> '<X>'" — no "at the end" and no
# "the following:" connector (the bare connector + literal-quote form).
# Form D: "inserting before/after the <punct> at the end of <phrase> the
# following: '<X>'" — the draft names a sub-region whose terminal punctuation
# is the anchor ("at the end of the last sentence", "at the end of paragraph
# (3)", "at the end of the preceding sentence", etc.). Without the of-phrase
# branch the regex falls through to the bare at-the-end form, so the connector
# can't reach "the following:" past the intervening descriptor, and the
# instruction is silently misrouted to the `insert_after` family's
# missing-operands fallback. The of-phrase is bounded (1–160 chars) and
# excludes any quote or clause-terminator (`:`/`;`) so it cannot swallow the
# "the following:" colon. Source witness: PL 108-136 §3003 vessel
# environmental-remediation inserts ("before the period at the end of the
# last sentence the following: …"), Medicare subclause-list inserts
# (PL 108-173 §632 / PL 110-275 §125 / PL 111-148 §4107).
# The inserted quote may be straight, curly, or single; nested single quotes
# are preserved by the smarter balancing (the inner negation matches the
# OUTER quote type only). Quoted text capped at 1500 chars (the enacted
# literal often exceeds the prior 400-char cap — e.g. Medicare subclause-list
# inserts ~470 chars were silently blocked from `insert_end_punct` and dropped
# into the `insert_after_missing_operands` bucket). Hot-path classifier:
# routed through ``compile_classifier_regex`` (AGENTS.md §2.4).
# Source-order terminal punctuation prefilter: the anchor phrase comes after
# ``at the end``.  Keep the classifier bounded and prefix-scoped; the lowerer
# still requires exactly one typed quotedText operand before minting a patch.
_INSERT_END_PUNCT_PREFIX_RE = compile_classifier_regex(
    r"\binserting[ \t]{1,20}at[ \t]{1,20}the[ \t]{1,20}end[ \t]{1,20}"
    r"before[ \t]{1,20}the[ \t]{1,20}(?P<punct>period|semicolon|comma)\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_end_punctuation_prefix",
)
# Source-order structural terminal form: ``inserting before the semicolon at
# the end the following: <quotedContent>``.  The nested smart-quote markers in
# the payload intentionally prevent the ordinary quoted-literal recognizer from
# capturing it; this prefilter only routes the bounded prefix, while the typed
# payload parser below proves the replacement and target boundary.
_INSERT_END_PUNCT_STRUCTURAL_RE = compile_classifier_regex(
    r"\binserting[ \t]{1,20}before[ \t]{1,20}the[ \t]{1,20}"
    r"(?P<punct>period|semicolon|comma)[ \t]{1,20}at[ \t]{1,20}"
    r"the[ \t]{1,20}end[ \t]{1,20}the[ \t]{1,20}following\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_end_punctuation_structural",
)
_END_PUNCT_INSERT_RE = re.compile(
    r"inserting\s+"
    # Some source units put ``the following`` before the punctuation anchor
    # (``inserting the following before the period ...``) rather than after it.
    # It is still the same typed terminal-punctuation construction; the quoted
    # operand and terminal selector proof below remain mandatory.
    r"(?:the[ \t]+following[ \t]+)?"
    r"(?:(?P<ins_pre>[\"“”'][^\"“”']{0,1500}[\"“”'])\s+)?"
    r"(?P<where>before|after)\s+the\s+(?P<punct>period|semicolon|comma)"
    r"(?:\s+at\s+the\s+end(?:\s+of\s+[^:;\"“”']{1,160})?)?"
    r"(?:[ \t]{0,3}(?:the[ \t]+following:[ \t]*|:[ \t]*)?"
    r"(?P<ins_post>[\"“”'][^\"“”']{0,1500}[\"“”']))?"
    + _STRUCTURAL_ACTION_TRAIL,
    re.IGNORECASE,
)
# Punctuation word replacement: "striking '<old>' and inserting a semicolon".
_PUNCT_WORD_RE = re.compile(
    r"striking\s+[\"“”'](?P<old>[^\"“”']{0,200})[\"“”']"
    # The occurrence phrase is parsed again by ``_explicit_text_occurrence``
    # below; this bounded suffix only routes the complete source shape into the
    # existing punctuation-word family.  Without it, forms such as PL 116-92
    # §7122's ``the first place it appears`` fall through to a generic residual.
    r"(?:"
    r"\s*,?\s+(?:the\s+)?(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|final)"
    r"\s+place(?:\s+where)?\s+(?:it|they)\s+(?:appears?|occurs?)(?:\s*,)?"
    r"|\s*,?\s+(?:each|both)\s+places?\s+(?:where\s+)?(?:it|they|such\s+term)\s+(?:appears?|occurs?)(?:\s*,)?"
    r")?"
    r"\s+and\s+inserting\s+(?:(?:a|an)\s+)?"
    r"(?P<ins_word>semi[- ]?colon|comma|period|em[ -]dash)\b"
    + _STRUCTURAL_ACTION_TRAIL,
    re.IGNORECASE,
)
# "striking the colon after 'X' and inserting a period" — punctuation words
# bound to a quoted anchor.  This is intentionally narrower than the generic
# strike/insert grammar: only a single quoted anchor and a known punctuation
# word on each side are admitted.  The hot-path classifier uses the bounded
# capture and required ``striking`` literal as its prefilter (AGENTS.md §2.4).
_STRIKE_PUNCT_WORD_ANCHOR_RE = compile_classifier_regex(
    r"striking\s+(?:the )?"
    r"(?P<old_punct>colon|semicolon|comma|period)\s+after\s+"
    r"[\"\u201c\u201d'](?P<anchor>[^\"\u201c\u201d']{1,400})[\"\u201c\u201d']\s+"
    r"and\s+inserting\s+(?:a |an )?"
    r"(?P<new_punct>colon|semicolon|comma|period)\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.strike_punct_word_anchor",
)


def _strike_punct_word_anchor_match(raw_text: str) -> re.Match[str] | None:
    """Recognize a complete punctuation-word anchor instruction.

    The classifier regex intentionally stops before the structural terminator so
    it remains within the backtracking safety gate.  This deterministic suffix
    check is the parser's second half: it prevents a compound clause from being
    accepted after the recognizable prefix and silently dropping its tail.
    """
    match = _STRIKE_PUNCT_WORD_ANCHOR_RE.search(raw_text)
    if match is None:
        return None
    suffix = raw_text[match.end() :].strip()
    if suffix not in {
        "",
        ".",
        ",",
        ";",
        "and",
        "and.",
        "and,",
        "and;",
        ". and",
        ", and",
        "; and",
    }:
        return None
    return match


# A pure strike of one punctuation mark that immediately follows the same mark:
# ``striking the comma that immediately follows another comma``. The suffix check
# below keeps a compound secondary action from being silently dropped after this
# exact parser-owned prefix.
_STRIKE_DUPLICATE_PUNCT_RE = compile_classifier_regex(
    r"(?:striking\s{1,20}the\s{1,20}|striking\s{1,20})"
    r"(?P<old_punct>comma|semicolon|period)\s{1,20}that\s{1,20}"
    r"immediately\s{1,20}follows\s{1,20}another\s{1,20}"
    r"(?P<prior_punct>comma|semicolon|period)\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.strike_duplicate_punctuation",
)


_STRIKE_SECOND_PERIOD_AT_END_RE = compile_classifier_regex(
    r"\bstriking[ \t]{1,40}the[ \t]{1,40}second[ \t]{1,40}"
    r"period[ \t]{1,40}at[ \t]{1,40}the[ \t]{1,40}end\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.strike_second_period_at_end",
)


@dataclass(frozen=True, slots=True)
class _SecondPeriodAtEndStrike:
    """Typed source proof for removing one terminal duplicate period."""

    punctuation: str


def _strike_second_period_at_end_match(
    raw_text: str,
) -> _SecondPeriodAtEndStrike | None:
    """Recognize a complete terminal ``second period`` strike clause."""
    match = _STRIKE_SECOND_PERIOD_AT_END_RE.search(raw_text)
    if match is None:
        return None
    suffix = raw_text[match.end() :].strip()
    if suffix not in {
        "",
        ".",
        ",",
        ";",
        "and",
        "and.",
        "and,",
        "and;",
        ". and",
        ", and",
        "; and",
    }:
        return None
    return _SecondPeriodAtEndStrike(punctuation=".")


def _strike_duplicate_punct_match(raw_text: str) -> re.Match[str] | None:
    """Recognize a complete duplicate-punctuation strike, or return ``None``."""
    match = _STRIKE_DUPLICATE_PUNCT_RE.search(raw_text)
    if match is None:
        return None
    if match.group("old_punct").lower() != match.group("prior_punct").lower():
        return None
    suffix = raw_text[match.end() :].strip()
    if suffix not in {
        "",
        ".",
        ",",
        ";",
        "and",
        "and.",
        "and,",
        "and;",
        ". and",
        ", and",
        "; and",
    }:
        return None
    return match


# A pure strike of the period which follows a statutory dash:
# ``striking the period after the dash``. U.S. Code source text uses the em dash
# glyph for this drafting convention; the lowerer therefore carries the exact
# enacted pair ``—.`` as its selector rather than guessing from a bare prose
# description. The suffix check keeps a compound secondary action visible.
_STRIKE_PUNCT_AFTER_DASH_RE = compile_classifier_regex(
    r"\bstriking\s{1,20}(?:the\s{1,20}period|period)\s{1,20}"
    r"after\s{1,20}the\s{1,20}dash\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.strike_punct_after_dash",
)


def _strike_punct_after_dash_match(raw_text: str) -> re.Match[str] | None:
    """Recognize a complete period-after-dash strike, or return ``None``."""
    match = _STRIKE_PUNCT_AFTER_DASH_RE.search(raw_text)
    if match is None:
        return None
    suffix = raw_text[match.end() :].strip()
    if suffix not in {
        "",
        ".",
        ",",
        ";",
        "and",
        "and.",
        "and,",
        "and;",
        ". and",
        ", and",
        "; and",
    }:
        return None
    return match


# A pure strike of punctuation immediately after a quoted anchor:
# ``striking the comma after “as applicable”``.  The quoted text is the
# preserved anchor, not the struck operand; the lowerer therefore owns the
# combined ``anchor + punctuation`` selector.  Keep the capture bounded and
# require the source ``striking`` literal so this remains a classifier prefilter
# rather than a raw-text authorization (§1.11).
_STRIKE_PUNCT_AFTER_QUOTED_RE = compile_classifier_regex(
    r"\bstriking\s{1,20}(?:the )?"
    r"(?P<old_punct>comma|semicolon|period|colon)\s{1,20}after\s{1,20}"
    r"[\"\u201c\u201d'](?P<anchor>[^\"\u201c\u201d']{1,400})[\"\u201c\u201d']",
    re.IGNORECASE,
    classifier_id="us.amendatory.strike_punct_after_quoted",
)


def _strike_punct_after_quoted_match(raw_text: str) -> re.Match[str] | None:
    """Recognize a complete punctuation-after-quoted strike, or return ``None``."""
    match = _STRIKE_PUNCT_AFTER_QUOTED_RE.search(raw_text)
    if match is None:
        return None
    suffix = raw_text[match.end() :].strip()
    if suffix not in {
        "",
        ".",
        ",",
        ";",
        "and",
        "and.",
        "and,",
        "and;",
        ". and",
        ", and",
        "; and",
    }:
        return None
    return match
# Structural-strike forms that cannot be represented as section-text operations yet.
# Each becomes a typed finding rather than falling into the generic unlowered bucket.
# The sentence-strike form recognizes both the singular ("striking the first
# sentence") and the plural compounds ("striking the second and third sentences"
# / "striking the last two sentences" / "striking the final two sentences") that
# name multiple sentences by ordinal+count or by count alone — these cannot be
# located deterministically from prose alone and stay held out as a typed finding
# (§2.1 — a sentence's offset is editorial, not enacted).
_SENTENCE_STRIKE_RE = re.compile(
    r"striking\s+(?:the\s+)?"
    r"(?:"
    r"(?:(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|final)"
    r"|\d{1,3}(?:st|nd|rd|th))"
    r"(?:\s+(?:and|through)\s+(?:(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|final)|\d{1,3}(?:st|nd|rd|th)))?"
    r"(?:\s+(?:two|three|four|five))?"
    r"|(?:two|three|four|five)"
    r"|(?:period|semicolon|comma|colon)\s+at\s+the\s+end\s+of\s+the\s+"
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|final)"
    r")"
    r"\s+sentences?\b",
    re.IGNORECASE,
)
# ``inserting after clause (ii) the following flush sentence`` and
# ``striking the flush sentence after subparagraph (B)`` name a source-tree
# continuation without a typed enumerator. This is a classifier prefilter only;
# ``_flush_sentence_match`` fences it to the unquoted action prefix before the
# lowering branch emits the typed residual.
_FLUSH_SENTENCE_RE = compile_classifier_regex(
    r"\bflush\s+sentence\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.flush_sentence",
)


def _flush_sentence_match(raw_text: str) -> re.Match[str] | None:
    """Return a flush-sentence descriptor from the source action prefix."""

    action_prefix = re.split(r'["“]', raw_text, maxsplit=1)[0]
    return _FLUSH_SENTENCE_RE.search(action_prefix)


# Unlike ``flush sentence`` (which appears in both insert and strike prose),
# this classifier deliberately requires ``striking`` immediately before the
# descriptor.  Corpus witnesses also use ``in the flush matter ... by striking
# “OLD”`` as context for an ordinary quoted swap; that form must not be
# misclassified merely because the target prose mentions a flush continuation.
_FLUSH_MATTER_STRIKE_RE = compile_classifier_regex(
    r"\bstriking[ \t](?:the[ \t])?flush[ \t]matter\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.flush_matter_strike",
)


def _flush_matter_strike_match(raw_text: str) -> re.Match[str] | None:
    """Return a flush-matter strike descriptor from the action prefix."""

    action_prefix = re.split(r'["“]', raw_text, maxsplit=1)[0]
    return _FLUSH_MATTER_STRIKE_RE.search(action_prefix)


# This is a classifier prefilter only.  The lowerer admits no operation from
# it: the source names the punctuation endpoint but supplies neither an exact
# old literal nor a typed child scope.  Fixed separators keep the hot path
# outside the regex-safety gate's nested-backtracking class.
_TERMINAL_PUNCTUATION_STRIKE_RE = compile_classifier_regex(
    r"\bstriking[ \t](?:the[ \t])?(?:period|semicolon|comma|colon)"
    r"[ \t]+at[ \t]+the[ \t]+end\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.terminal_punctuation_strike",
)


def _terminal_punctuation_strike_match(raw_text: str) -> re.Match[str] | None:
    """Return a pure terminal-punctuation strike from the action prefix."""

    action_prefix = re.split(r'["“]', raw_text, maxsplit=1)[0]
    return _TERMINAL_PUNCTUATION_STRIKE_RE.search(action_prefix)


_POSITIONAL_WORD_STRIKE_RE = compile_classifier_regex(
    r"\bstriking[ \t]+(?:the[ \t])?(?:"
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|final)"
    r"[ \t]+(?:two|three|four|five|six|seven|eight|nine|ten)[ \t]+words?"
    r"|(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|final)"
    r"[ \t]+word"
    r"|(?:two|three|four|five|six|seven|eight|nine|ten)[ \t]+words?"
    r")\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.positional_word_strike",
)


def _positional_word_strike_match(raw_text: str) -> re.Match[str] | None:
    """Return a positional word-strike descriptor from the action prefix."""

    action_prefix = re.split(r'["“]', raw_text, maxsplit=1)[0]
    return _POSITIONAL_WORD_STRIKE_RE.search(action_prefix)


_HEADING_STRIKE_RE = re.compile(
    r"striking\s+(?:the\s+)?(?:section|subsection|paragraph|subparagraph|clause|subclause)\s+(?:heading|(?:designation\s+and\s+)?heading)\b",
    re.IGNORECASE,
)
# A heading-only ``amended to read`` clause carries a section target for
# placement, but its payload is not the section body. Keep it out of the generic
# amend-to-read REPLACE path, whose target granularity would otherwise erase every
# sibling subsection (the PL 113-66 §1022(e)(1) witness).
_HEADING_AMEND_TO_READ_RE = compile_classifier_regex(
    r"\bheading\s+(?:of|for)\b.{0,160}?\bamended\s+to\s+read\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.heading_amend_to_read",
)
# Source-stage witness for a Statutes-at-Large amend-to-read catchline.  This is
# a bounded recognizer/prefilter only: the lowering seam below also requires the
# typed quotedContent payload to begin with the same ``SEC. N.`` number before it
# projects anything.  In particular, the regex never authorizes a replay op or
# strips a catchline from an unrelated body string (§1.11).
_AMEND_TO_READ_ACT_SECTION_RE = compile_classifier_regex(
    r"\bsection[ ]+(?P<num>[0-9A-Za-z‐‑–-]{1,32})[ ]+of[ ]+"
    r"(?:such|the)[ ]+act\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.amend_to_read_source_catchline",
)
_STATUTES_AT_LARGE_CATCHLINE_RE = compile_classifier_regex(
    r"^\s*SEC\.[ ]*(?P<num>[0-9A-Za-z‐‑–-]{1,32})\.[ ]*",
    re.IGNORECASE,
    classifier_id="us.amendatory.statutes_at_large_catchline",
)
_AMENDED_TO_READ_RE = compile_classifier_regex(
    r"\bamended[ ]+to[ ]+read\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.amended_to_read_source_catchline",
)
# ``is amended as follows`` is a distinct source grammar from ``to read as
# follows``.  This prefilter never authorizes a replacement: the lowerer admits
# it only after the typed quotedContent child and resolved target agree exactly
# (see ``_structural_amend_as_follows_witness`` below).
_AMENDED_AS_FOLLOWS_RE = compile_classifier_regex(
    r"\bamended[ ]+as[ ]+follows\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.amended_as_follows",
)
# A heading-only ``amended by inserting`` clause carries a section target for
# placement, but its insertion subject is the heading surface rather than the
# statutory body.  Keep it out of the generic insert-after lowering, whose
# phrase selector would otherwise apply the heading operand to the first body
# occurrence (the PL 117-263 §1022(b)(1) witness).  This is a bounded classifier
# prefilter only; the branch below owns the typed finding and emits no operation.
_HEADING_INSERT_RE = compile_classifier_regex(
    r"\b(?:section|subsection|paragraph|subparagraph|clause|subclause)\s+heading\b"
    r".{0,260}?\bheading\s+of\b"
    r".{0,260}?\bamended\s+by\s+inserting\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.heading_insert",
)
# A heading-only capitalization clause (``the heading of section N ... is
# amended by capitalizing the initial letter ...``) changes the OLRC heading
# surface, not the running section body. Keep it out of the generic unknown
# action bucket and, critically, do not turn the word list into a body patch.
# This is a bounded router; the lowering branch below emits the typed residual
# and no operation (§1.11).
_HEADING_CAPITALIZATION_RE = compile_classifier_regex(
    r"\bheadings?\b.{0,260}?\bamended\s+by\s+capitalizing\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.heading_capitalization",
)
# Exact source-family prefilter; the typed branch below owns the heading finding,
# so this predicate never authorizes a body mutation (§1.11).
_IN_HEADING_STRIKE_RE = re.compile(
    r"\bin\s+the\s+heading(?:\s*,)?\s+by\s+striking\b",
    re.IGNORECASE,
)
# A source-published heading insert may use the shorter ``in the section
# heading, by inserting ...`` form rather than the ``the heading of such
# section is amended by inserting ...`` form above.  It still names the
# heading surface, not the running statutory body.  Keep this as a classifier
# prefilter only; the lowering branch emits the typed heading residual and no
# body operation (§1.11).
_IN_HEADING_INSERT_RE = compile_classifier_regex(
    r"\bin the (?:section )?heading, by inserting\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.in_heading_insert",
)
_DESIGNATION_STRIKE_RE = re.compile(
    r"striking\s+(?:the\s+)?(?:section|subsection|paragraph|subparagraph|clause|subclause)\s+designation\b",
    re.IGNORECASE,
)
# Chapter-analysis / table-of-sections insert. The enacted prose amends the
# chapter's TABLE OF SECTIONS (the analysis), not a section body. Two drafting
# orders appear in the corpus:
#   (A) "inserting after the item relating to section N the following [new item]:"
#   (B) "inserting the following after the item relating to section N:"
#   (C) a source-published past-tense variant, "item related to section N".
#       The latter is a clerical table spelling (PL 116-30 §2(b)); it remains
#       the same typed editorial residual, not a statutory-list body anchor.
# LawVM's IR has no chapter-analysis entity, so the instruction is held out as a
# typed ``CHAPTER_ANALYSIS_INSERT_FINDING_RULE_ID`` finding rather than absorbed
# into the generic ``insert_after_missing_operands`` fallback (which would erase
# the structural reason: there is no section body to mutate here). Hot-path
# classifier (router-style prefilter on every insert_after instruction); routed
# through ``compile_classifier_regex`` per AGENTS.md §2.4.
_CHAPTER_ANALYSIS_INSERT_RE = compile_classifier_regex(
    r"\binserting\s+"
    r"(?:"
    r"(?:after|before)\s+the\s+item\s+relat(?:ing|ed)\s+to\s+section\s+[0-9A-Za-z]+"
    r"|"
    r"the\s+following\s+(?:after|before)\s+the\s+item\s+relat(?:ing|ed)\s+to\s+section\s+[0-9A-Za-z]+"
    r")",
    re.IGNORECASE,
    classifier_id="us_amendatory_chapter_analysis_insert",
)
# Editorial table-of-sections redesignation. Both operands must be section
# references and the source verb must be ``redesignating``. This only routes to
# a typed finding; it never authorizes a table-node mutation (§1.11).
_CHAPTER_ANALYSIS_REDESIGNATE_RE = compile_classifier_regex(
    r"\bredesignating[ \t]{1,40}the[ \t]{1,40}item[ \t]{1,40}"
    r"relating[ \t]{1,40}to[ \t]{1,40}section[ \t]{1,40}"
    r"[0-9A-Za-z]{1,16}[ \t]{1,40}as[ \t]{1,40}relating[ \t]{1,40}"
    r"to[ \t]{1,40}section[ \t]{1,40}[0-9A-Za-z]{1,16}",
    re.IGNORECASE,
    classifier_id="us_amendatory_chapter_analysis_redesignate",
)
# A sentence-to-subparagraph relabel is structurally distinct from an ordinary
# labelled range: the source identifies sentences only by ordinal position, so
# no stable source/destination LegalAddress pair is proved. This routes to a
# typed residual and never authorizes a guessed RENUMBER.
_SENTENCE_REDESIGNATE_RE = compile_classifier_regex(
    r"\bredesignating[ \t]{1,40}the[ \t]{1,40}"
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|\d{1,2})"
    r"[ \t]{1,40}sentences?[ \t]{1,40}as[ \t]{1,40}subparagraphs?\b",
    re.IGNORECASE,
    classifier_id="us_amendatory_sentence_redesignate",
)
# "inserting after the table of sections the following new section(s)" — unlike
# the chapter-analysis item form above, the quoted payload is statutory text. The
# table is retained only as a typed placement anchor; the payload's explicit
# section catchline owns the new section identity.
_INSERT_AFTER_TABLE_OF_SECTIONS_RE = compile_classifier_regex(
    r"\binserting\s+after\s+the\s+table\s+of\s+sections\b",
    re.IGNORECASE,
    classifier_id="us_amendatory_insert_after_table_of_sections",
)
# "inserting before/after the item relating to chapter N" at the beginning of
# a title/subtitle is an editorial TABLE OF CHAPTERS amendment, not a statutory
# section insertion. The core IR has no chapter-list node; this classifier only
# routes a recognized shape to the named residual below and never authorizes a
# replay operation. Keep it separate from the table-of-sections classifier above
# because the two publisher aggregates have different residual families.
_CHAPTER_TABLE_INSERT_RE = compile_classifier_regex(
    r"\btable\s+of\s+chapters\b",
    re.IGNORECASE,
    classifier_id="us_amendatory_chapter_table_insert",
)
# Sentence-anchor insert: "inserting after the first/second/third/last sentence
# the following: '<X>'" / "inserting '<X>' before the first sentence" / "inserting
# between the third and fourth sentences the following: '<X>'" / "in the third
# sentence, by inserting a comma after '<X>'". A sentence's offset in the rendered
# text is editorial (AGENTS.md §2.1); LawVM cannot
# deterministically locate a sentence boundary from prose alone. The instruction
# is a typed finding, not a phrase swap. Recognizer is a hot-path classifier on
# every insert_after instruction.
# lawvm-regex: prefilter typed sentence-anchor holdout recognizer; never authorizes replay
_SENTENCE_ANCHOR_INSERT_RE = re.compile(
    r"(?:"
    r"\binserting\s+"
    r"(?:"
    # "between the third and fourth sentences" — source witness: AIA §2(k)(1)
    # (35 U.S.C. §32). This is a sentence-position insert, not a quoted-anchor
    # phrase swap.
    r"between\s+the\s+(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|final)\s+"
    r"and\s+(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|final)\s+sentences?"
    r"|"
    # "after the first sentence [in paragraph (N)]" — merges the bare-sentence
    # and the trailing "in <kind> (label)" qualifier forms into ONE alternative
    # so the regex engine does not have two alternation members with the SAME
    # variable-length prefix (which the catastrophic-backtracking lint flagged
    # as adjacent variable repeats). The plural-sentence form
    # ("first and second sentence") is intentionally NOT matched here — the
    # optional ``\s+(?:and|through)\s+<ordinal>`` would create another
    # adjacent-backtracking boundary; the rare plural-sentence insert falls
    # through to SENTENCE_STRIKE_FINDING_RULE_ID (still held out as a typed
    # residual, the safe wrong).
    r"(?:after|before)\s+the\s+(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|final)\s+sentence(?:\s+in\s+(?:paragraph|subparagraph|clause|subclause|subsection|item)\s*\([0-9A-Za-z]+\))?"
    r"|"
    # "'<X>' before the first sentence" (single-quoted phrase swap form)
    r"[\"\u201c\u201d][^\"\u201c\u201d]{0,400}[\"\u201c\u201d]\s+(?:after|before)\s+the\s+(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|final)\s+sentence"
    r")"
    r"|"
    # "in the third sentence, by inserting a comma after 'Secretary'" — source
    # witness: PL 117-58 §11525(i) / 23 U.S.C. §140(a). This has complete
    # punct-word operands but still names a sentence ordinal, so the punct-word
    # branch must not guess a section-level first occurrence.
    r"\bin\s+the\s+(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|final)\s+"
    r"sentence,\s+by\s+inserting\s+(?:a\s+|an\s+)?(?:comma|semicolon|period|em[ -]dash|closing\s+parenthesis|closing\s+quotation\s+mark|hyphen)\s+"
    r"(?:after|before)\s+[\"\u201c\u201d][^\"\u201c\u201d]{0,400}[\"\u201c\u201d]"
    r")",
    re.IGNORECASE,
)
# Noncanonical sentence-relative insertion orders seen in the archive.  This is
# a classifier-only prefilter; the lowerer still emits the existing typed
# sentence-anchor finding and never uses these surface captures as replay
# authority.
_SENTENCE_POSITIONAL_INSERT_RE = compile_classifier_regex(
    r"(?:"
    # ``inserting the following after the first sentence: ...`` — the same
    # sentence-offset residual with the connector placed before the anchor
    # (PL 116-94 §104(f)(2)(B)).
    r"\binserting\s+the\s+following\s+(?:after|before)\s+the\s+"
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|final)\s+sentence\b"
    r"|"
    r"\binserting\s+the\s+following\s+"
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+"
    r"sentence\s+following\s+such\s+"
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+sentence\b"
    r"|"
    r"\binserting\s+before\s+the\s+"
    r"(?:period|semicolon|comma|colon)\s+at\s+the\s+end\s+of\s+the\s+"
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+sentence\b"
    r")",
    re.IGNORECASE,
    classifier_id="us.amendatory.sentence_anchor_insert_positional",
)
# Additional archive spellings place the terminal punctuation relation before
# the sentence ordinal (``before the period of the first sentence`` / ``in the
# second sentence``), or omit quotation marks around a plain-word anchor
# (``in the third sentence, by inserting ... after physician``).  They still
# name a rendered sentence position, so route them to the same typed residual.
_SENTENCE_RELATIVE_INSERT_RE = compile_classifier_regex(
    r"(?:"
    r"\bbefore[ \t]+(?:the[ \t])?(?:period|semicolon|comma|colon)[ \t]+"
    r"(?:of|in)[ \t]+the[ \t]+"
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|final)"
    r"[ \t]+sentence\b"
    r"|"
    r"\bin[ \t]+the[ \t]+"
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|final)"
    r"[ \t]+sentence,[ \t]+by[ \t]+inserting\b"
    r")",
    re.IGNORECASE,
    classifier_id="us.amendatory.sentence_anchor_insert_relative",
)


def _sentence_anchor_insert_match(raw_text: str) -> re.Match[str] | None:
    """Return a typed sentence-anchor classifier match, if any.

    The established recognizer owns the canonical forms; the positional
    classifier covers only the two source-witnessed orderings that otherwise
    disappear into generic insert-after diagnostics.
    """

    match = _SENTENCE_ANCHOR_INSERT_RE.search(raw_text)
    if match is not None:
        return match
    action_prefix = re.split(r'["“]', raw_text, maxsplit=1)[0]
    match = _SENTENCE_POSITIONAL_INSERT_RE.search(action_prefix)
    if match is not None:
        return match
    # A common order puts the quoted insertion before the sentence relation
    # (``inserting “TEXT” before the period of the first sentence``).  Search
    # the full source text for that suffix, but reject a match that is itself
    # inside a quoted payload so payload prose cannot manufacture a residual.
    for match in _SENTENCE_RELATIVE_INSERT_RE.finditer(raw_text):
        prefix = raw_text[: match.start()]
        if prefix.rfind("“") > prefix.rfind("”") or prefix.count('"') % 2:
            continue
        return match
    return None


# ``inserting after section 2799A–2 the following new section``.  Dashed
# section labels are valid source labels, but this branch deliberately does not
# widen the executable node-splice grammar: the target may have arrived via a
# lossy named-Act/Table-III route, and the payload's ``SEC.`` catchline is not
# yet proof that the inherited address is the intended host.  Route the exact
# construction to a typed residual until that proof seam is implemented.
_DASHED_SECTION_INSERT_RE = compile_classifier_regex(
    r"\b(?:inserting|adding)\s+(?:after|before)\s+section\s+"
    r"[0-9A-Za-z]+[-‐‑‒–][0-9A-Za-z]+\s+the\s+following\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.dashed_section_insert",
)

# ``striking all after the semicolon and inserting`` is a punctuation-bounded
# tail replacement, not the ordinary quoted-old/quoted-new strike/insert
# family.  The classifier only names the residual; it never emits a text patch.
_STRIKE_AFTER_PUNCTUATION_TAIL_RE = compile_classifier_regex(
    r"\bstriking\s+all\s+after\s+the\s+"
    r"(?:semicolon|comma|period|colon)\s+and\s+inserting\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.strike_after_punctuation_tail",
)

# "inserting a comma/semicolon/period/em dash/closing parenthesis after '<X>'" —
# a phrase-swap whose INSERTED operand is a punctuation WORD, not a quoted
# literal. The anchor is the quoted text X; the lowered op replaces X with
# (X + punct) when after, or (punct + X) when before.
_PUNCT_WORD_OPERAND_MAP: dict[str, str] = {
    "comma": ",",
    "semicolon": ";",
    "period": ".",
    "em dash": "\u2014",
    "em-dash": "\u2014",
    "dash": "\u2014",
    "hyphen": "-",
    "closing parenthesis": ")",
    "closing quotation mark": "\u201d",
    "closing quote": "\u201d",
}
_PUNCT_WORD_OPERAND_ALT = (
    r"comma|semicolon|period|em[ -]dash|closing\s+parenthesis"
    r"|closing\s+quotation\s+mark|hyphen"
)
_INSERT_PUNCT_WORD_ANCHOR_RE = re.compile(
    rf"inserting\s+(?:a\s+|an\s+)?(?P<punct_word>(?:{_PUNCT_WORD_OPERAND_ALT}))\s+"
    r"(?P<where>after|before)\s+"
    r"[\"\u201c\u201d](?P<anchor>[^\"\u201c\u201d]{0,400})[\"\u201c\u201d]"
    + _STRUCTURAL_ACTION_TRAIL,
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class _CompoundPunctuationInsert:
    """One typed punctuation insertion owned by a direct source child."""

    anchor: str
    punctuation: str
    where: str
    operation_suffix: str


def _compound_punctuation_children(
    source_unit: ET.Element | None,
) -> tuple[ET.Element, ...]:
    """Return direct source children that carry their own amendatory action."""

    if source_unit is None:
        return ()
    return tuple(
        child
        for child in source_unit
        if _amending_actions(child)
        and _localname(child.tag)
        not in {"num", "chapeau", "quotedContent", "quotedText"}
    )


def _compound_punctuation_insert_candidate(source_unit: ET.Element | None) -> bool:
    """Recognize a possible multi-child punctuation-insert family.

    This is only a routing predicate.  Admission below requires one typed
    ``quotedText`` anchor and one complete punctuation-word recognizer for
    *every* direct action child; a partial/malformed family remains a finding.
    """

    children = _compound_punctuation_children(source_unit)
    return len(children) >= 2 and any(
        _INSERT_PUNCT_WORD_ANCHOR_RE.search(_text_of(child)) is not None
        for child in children
    )


def _parse_compound_punctuation_inserts(
    source_unit: ET.Element | None,
) -> tuple[_CompoundPunctuationInsert, ...] | None:
    """Admit a complete typed punctuation-insert child group, or return ``None``."""

    children = _compound_punctuation_children(source_unit)
    if len(children) < 2:
        return None
    parsed: list[_CompoundPunctuationInsert] = []
    seen_suffixes: set[str] = set()
    for child in children:
        actions = _amending_actions(child)
        quoted = _quoted_texts(child)
        match = _INSERT_PUNCT_WORD_ANCHOR_RE.search(_text_of(child))
        if len(actions) != 1 or actions[0].casefold() != "insert":
            return None
        if match is None or len(quoted) != 1:
            return None
        anchor = _collapse_inner_ws(match.group("anchor") or "")
        if anchor != _collapse_inner_ws(quoted[0]):
            return None
        punctuation = _punct_word_to_operand_char(match.group("punct_word"))
        if punctuation is None:
            return None
        source_id = (child.get("identifier") or child.get("id") or "").strip()
        if source_id:
            suffix = source_id.rsplit("/", 1)[-1]
        else:
            material = f"{_localname(child.tag)}|{_text_of(child)}|{anchor}|{punctuation}"
            suffix = "occurrence-" + hashlib.sha256(material.encode()).hexdigest()
        if not suffix or suffix in seen_suffixes:
            return None
        seen_suffixes.add(suffix)
        parsed.append(
            _CompoundPunctuationInsert(
                anchor=anchor,
                punctuation=punctuation,
                where=(match.group("where") or "after").casefold(),
                operation_suffix=suffix,
            )
        )
    return tuple(parsed)


# "inserting '<X>' after the term '<Y>' each place such term appears" — a
# phrase-swap of X joined after anchor Y, applied to every occurrence of Y
# (the ``_is_each_place_instruction`` machinery sets ``occurrence = -1``). The
# term anchor is the quoted text. The SECOND operand is a <term> element (not
# <quotedText>), so the two-quoted-operand swap above misses it. Source
# witness: PL 111-31 §107 ("by inserting 'tobacco products,' after the term
# 'devices,' each place such term appears").
_INSERT_TERM_ANCHOR_RE = re.compile(
    r"inserting\s+"
    r"[\"\u201c](?P<ins>[^\"\u201c\u201d]{0,400})[\"\u201d]\s+"
    r"after\s+the\s+term\s+"
    r"[\"\u201c](?P<anchor>[^\"\u201c\u201d]{0,400})[\"\u201d]"
    r"(?:\s+each\s+place\s+such\s+term\s+appears)?"
    + _STRUCTURAL_ACTION_TRAIL,
    re.IGNORECASE,
)
# ``inserting [before|after] "OLD" the following: <quotedContent>NEW</quotedContent>`` —
# the inserted block is a typed payload, not a second quotedText operand. This
# is a prefilter only; the lowerer verifies that the capture exactly equals the
# extracted quotedText operand before constructing a TEXT_PATCH.  USLM can omit
# the presentational space before ``the following`` when the closing quote is
# owned by the quotedText element, and may qualify the block as ``the following
# new paragraph (1):``.  The separator is deliberately ``\s*``; typed
# anchor/payload equality remains the authority gate.
_INSERT_RELATIVE_QUOTED_CONTENT_RE = compile_classifier_regex(
    r"\binserting\s+(?P<where>after|before)\s+"
    r"[\"\u201c\u201d'](?P<anchor>[^\"\u201c\u201d']{1,800})[\"\u201c\u201d']\s*"
    r"the\s+following"
    r"(?:\s+new\s+(?P<new_kind>section|subsection|paragraph|subparagraph|clause|subclause)"
    r"\s+\((?P<new_label>[0-9A-Za-z]+)\)\s*|\s*):",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_relative_quoted_content",
)
# A single-word unquoted anchor followed by a quoted replacement.  This is a
# source-language recognizer only; the typed parser below verifies the captured
# replacement against the extracted quotedText operand and the resolved target.
# Keep the anchor/replacement bounds finite because this runs over every insert
# instruction in the archive.
_INSERT_AFTER_UNQUOTED_ANCHOR_RE = compile_classifier_regex(
    r"\binserting\s+after\s+(?P<anchor>[A-Za-z][A-Za-z0-9-]{0,40})\s+"
    r"the\s+following\s{0,8}:?[ \t]{0,8}"
    r"[\"\u201c'](?P<new>[^\"\u201d']{1,800})[\"\u201d']",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_after_unquoted_anchor",
)
_INSERT_AFTER_QUOTED_ANCHOR_RE = compile_classifier_regex(
    r"\binserting[ \t]{1,20}[\"“](?P<new>[^\"”]{1,1200})[\"”]"
    r"[ \t]{1,20}after[ \t]{1,20}[\"“](?P<anchor>[^\"”]{1,500})[\"”]",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_after_quoted_anchor",
)
# A statutory list-item insert-before leaves the item description unquoted but
# carries the new item in one typed quotedText operand. This classifier is a
# bounded router only; the typed parser below proves anchor/operand equality,
# target scope, and a non-compound suffix before replay authority is emitted.
_INSERT_BEFORE_UNQUOTED_ITEM_RE = compile_classifier_regex(
    r"\binserting\s+before\s+(?:the )?item\s+relating\s+to\s+"
    r"(?P<anchor>(?:(?![ \t]+the[ \t]+following)[^\"“”]){1,400}+)"
    r"\s+the\s+following\s+new\s+item:\s+"
    r"[\"“](?P<new>[^\"“”]{1,800})[\"”]",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_before_unquoted_item",
)
_INSERT_AFTER_UNQUOTED_ITEM_RE = compile_classifier_regex(
    r"\binserting\s+after\s+(?:the )?item\s+relating\s+to\s+"
    r"(?P<anchor>(?:(?![ \t]+the[ \t]+following)[^\"“”]){1,400}+)"
    r"[ \t]{1,20}the[ \t]{1,20}following[ \t]{0,20}:[ \t]{0,20}"
    r"[\"“](?P<new>[^\"”]{1,1200})[\"”]",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_after_unquoted_item",
)
# A pure item strike routes through the exact action-family prefix. The typed
# parser below owns the terminal-boundary and operand checks; the classifier
# deliberately carries no capture that could masquerade as replay authority.
_STRIKE_UNQUOTED_ITEM_RE = compile_classifier_regex(
    r"\bstriking[ \t]+(?:the[ \t]+item|item)[ \t]+relating[ \t]+to\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.strike_unquoted_item",
)
_INSERT_AFTER_QUOTED_ITEM_RE = compile_classifier_regex(
    r"\binserting[ \t]+after[ \t]+(?:the[ \t])?item[ \t]+relating[ \t]+to[ \t]+"
    r"[\"“](?P<anchor>[^\"”]{1,400})[\"”][ \t]+the[ \t]+following[ \t]+"
    r"new[ \t]+item[ \t]*:[ \t]*[\"“](?P<new>[^\"”]{1,1200})[\"”]",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_after_quoted_item",
)


@dataclass(frozen=True, slots=True)
class _UnquotedAnchorInsertAfter:
    """Typed operands for the narrow unquoted-anchor insert-after form."""

    anchor: str
    replacement: str


@dataclass(frozen=True, slots=True)
class _UnquotedItemInsertBefore:
    """Typed operands for the unquoted statutory-list insert-before form."""

    anchor: str
    replacement: str
    normalization_rule_id: str = ""


@dataclass(frozen=True, slots=True)
class _UnquotedItemInsertAfter:
    """Typed operands for the source-owned unquoted statutory-list after form."""

    anchor: str
    replacement: str
    normalization_rule_id: str = ""


@dataclass(frozen=True, slots=True)
class _UnquotedItemStrike:
    """Typed operands for a pure unquoted statutory-list item strike."""

    anchor: str
    terminal: str
    normalization_rule_id: str = ""


@dataclass(frozen=True, slots=True)
class _QuotedItemInsertAfter:
    """Typed operands for a quoted statutory-list item anchor and payload."""

    anchor: str
    replacement: str


@dataclass(frozen=True, slots=True)
class _QuotedInsertAfterQuotedAnchor:
    """Typed operands for one quoted payload followed by a quoted anchor."""

    anchor: str
    replacement: str


def _normalize_item_relation_anchor(anchor: str) -> tuple[str, str]:
    """Normalize the relational determiner in an unquoted item description.

    In enacted prose, ``the item relating to the X`` uses ``the`` to
    introduce the referenced item; the codified list entry itself is ``X``.
    This narrow grammar normalization is carried as provenance on the emitted
    patch.  Anchors without that determiner remain byte-faithful after the
    ordinary whitespace collapse.
    """
    collapsed = _collapse_inner_ws(anchor)
    if collapsed.startswith("the "):
        normalized = collapsed[4:].lstrip()
        if normalized:
            return normalized, RULE_ITEM_RELATING_DETERMINER_NORMALIZED
    return collapsed, ""


def _parse_strike_unquoted_item(
    raw_text: str,
    target: LegalAddress,
    quoted: list[str],
    payload_node: IRNode | None,
) -> _UnquotedItemStrike | None:
    """Admit one terminal-bounded unquoted statutory-list item strike."""
    action_prefix = re.split(r'["“‘]', raw_text, maxsplit=1)[0]
    match = _STRIKE_UNQUOTED_ITEM_RE.search(action_prefix)
    if (
        match is None
        or quoted
        or payload_node is not None
        or not target.path
        or target.leaf_kind() not in {"section", *_USC_LEVELS}
    ):
        return None
    remainder = action_prefix[match.end() :].strip()
    if not remainder or remainder[-1] not in {".", ",", ";"}:
        return None
    anchor, normalization_rule_id = _normalize_item_relation_anchor(
        remainder[:-1].rstrip()
    )
    terminal = remainder[-1]
    if not anchor or terminal not in {".", ",", ";"}:
        return None
    return _UnquotedItemStrike(
        anchor=anchor,
        terminal=terminal,
        normalization_rule_id=normalization_rule_id,
    )


def _parse_insert_after_unquoted_anchor(
    raw_text: str,
    target: LegalAddress,
    quoted: list[str],
    payload_node: IRNode | None,
) -> _UnquotedAnchorInsertAfter | None:
    """Admit an unquoted-anchor insert only after source-owned proof.

    The surface regex routes the shape.  Admission requires one extracted
    quotedText replacement, no structural payload, an addressable USC target,
    an exact capture/operand match, and a non-structural lexical anchor.  The
    suffix check prevents a compound action after the quoted replacement from
    being silently dropped by the phrase patch.
    """
    match = _INSERT_AFTER_UNQUOTED_ANCHOR_RE.search(raw_text)
    suffix = raw_text[match.end() :].strip() if match is not None else ""
    if (
        match is None
        or len(quoted) != 1
        or payload_node is not None
        or not target.path
        or target.leaf_kind() not in {"section", *_USC_LEVELS}
        or suffix
        not in {
            "",
            ".",
            ",",
            ";",
            "and",
            "and.",
            "and,",
            "and;",
            ". and",
            ", and",
            "; and",
        }
    ):
        return None
    anchor = _collapse_inner_ws(match.group("anchor") or "")
    replacement = _collapse_inner_ws(match.group("new") or "")
    if not anchor or not replacement or replacement != _collapse_inner_ws(quoted[0]):
        return None
    if anchor.casefold() in {
        "section",
        "subsection",
        "paragraph",
        "subparagraph",
        "clause",
        "subclause",
        "item",
        "sentence",
        "heading",
    }:
        return None
    return _UnquotedAnchorInsertAfter(anchor=anchor, replacement=replacement)


def _parse_insert_before_unquoted_item(
    raw_text: str,
    target: LegalAddress,
    quoted: list[str],
    payload_node: IRNode | None,
) -> _UnquotedItemInsertBefore | None:
    """Admit one source-owned unquoted list-item anchor before a phrase patch."""
    match = _INSERT_BEFORE_UNQUOTED_ITEM_RE.search(raw_text)
    suffix = raw_text[match.end() :].strip() if match is not None else ""
    # Editorial chapter/table analyses use the same English ``item relating
    # to`` words, but they are not statutory list nodes. Keep those source lanes
    # on their existing typed findings rather than letting this phrase parser
    # hijack an aggregate target.
    if (
        _CHAPTER_ANALYSIS_INSERT_RE.search(raw_text) is not None
        or _CHAPTER_TABLE_INSERT_RE.search(raw_text) is not None
    ):
        return None
    if (
        match is None
        or len(quoted) != 1
        or payload_node is not None
        or not target.path
        or target.leaf_kind() not in {"section", *_USC_LEVELS}
        or suffix not in {"", ".", ",", ";"}
    ):
        return None
    anchor, normalization_rule_id = _normalize_item_relation_anchor(
        match.group("anchor") or ""
    )
    replacement = _collapse_inner_ws(match.group("new") or "")
    if not anchor or not replacement or replacement != _collapse_inner_ws(quoted[0]):
        return None
    return _UnquotedItemInsertBefore(
        anchor=anchor,
        replacement=replacement,
        normalization_rule_id=normalization_rule_id,
    )


def _parse_insert_after_unquoted_item(
    raw_text: str,
    target: LegalAddress,
    payload_node: IRNode | None,
) -> _UnquotedItemInsertAfter | None:
    """Admit one source-owned unquoted list-item anchor after a phrase patch."""
    match = _INSERT_AFTER_UNQUOTED_ITEM_RE.search(raw_text)
    suffix = raw_text[match.end() :].strip() if match is not None else ""
    # Editorial chapter/table analyses use the same English ``item relating
    # to`` words, but they are not statutory list nodes. Keep those source lanes
    # on their existing typed findings rather than letting this phrase parser
    # hijack an aggregate target.
    if (
        _CHAPTER_ANALYSIS_INSERT_RE.search(raw_text) is not None
        or _CHAPTER_TABLE_INSERT_RE.search(raw_text) is not None
    ):
        return None
    if (
        match is None
        or payload_node is None
        or payload_node.kind is not IRNodeKind.CONTENT
        or bool(payload_node.children)
        or not payload_node.text
        or not target.path
        or target.leaf_kind() not in {"section", *_USC_LEVELS}
        or suffix
        not in {
            "",
            ".",
            ",",
            ";",
            "and",
            "and.",
            "and,",
            "and;",
            ". and",
            ", and",
            "; and",
        }
    ):
        return None
    anchor, normalization_rule_id = _normalize_item_relation_anchor(
        match.group("anchor") or ""
    )
    replacement = _collapse_inner_ws(payload_node.text)
    captured = _collapse_inner_ws(match.group("new") or "")
    if not anchor or not replacement or replacement != captured:
        return None
    return _UnquotedItemInsertAfter(
        anchor=anchor,
        replacement=replacement,
        normalization_rule_id=normalization_rule_id,
    )


def _parse_insert_after_quoted_item(
    raw_text: str,
    target: LegalAddress,
    quoted: list[str],
    payload_node: IRNode | None,
) -> _QuotedItemInsertAfter | None:
    """Admit one typed quoted list-item anchor plus a phrase payload.

    The classifier only routes the ``item relating to`` order.  Admission
    requires one typed quoted anchor, one childless CONTENT payload, a resolved
    USC target, and a terminal-only suffix.  Editorial chapter/table analyses
    use the same words but have no statutory list node, so they stay on their
    existing typed residual lanes.
    """

    match = _INSERT_AFTER_QUOTED_ITEM_RE.search(raw_text)
    suffix = raw_text[match.end() :].strip() if match is not None else ""
    if (
        _CHAPTER_ANALYSIS_INSERT_RE.search(raw_text) is not None
        or _CHAPTER_TABLE_INSERT_RE.search(raw_text) is not None
    ):
        return None
    if (
        match is None
        or len(quoted) != 1
        or payload_node is None
        or payload_node.kind is not IRNodeKind.CONTENT
        or bool(payload_node.children)
        or not payload_node.text
        or not target.path
        or target.leaf_kind() not in {"section", *_USC_LEVELS}
        or suffix not in {"", ".", ",", ";", "and", "and.", "and,", "and;"}
    ):
        return None
    anchor = _collapse_inner_ws(match.group("anchor") or "")
    typed_anchor = _collapse_inner_ws(quoted[0])
    replacement = _collapse_inner_ws(payload_node.text)
    captured = _collapse_inner_ws(match.group("new") or "")
    if (
        not anchor
        or not replacement
        or not captured
        or anchor != typed_anchor
        or replacement != captured
    ):
        return None
    return _QuotedItemInsertAfter(anchor=anchor, replacement=replacement)


def _parse_insert_after_quoted_anchor(
    raw_text: str,
    target: LegalAddress,
    quoted: list[str],
    payload_node: IRNode | None,
) -> _QuotedInsertAfterQuotedAnchor | None:
    """Admit one typed inserted quote after one plain quoted source anchor."""
    match = _INSERT_AFTER_QUOTED_ANCHOR_RE.search(raw_text)
    suffix = raw_text[match.end() :].strip() if match is not None else ""
    if (
        match is None
        or len(quoted) != 1
        or payload_node is not None
        or not target.path
        or target.leaf_kind() not in {"section", *_USC_LEVELS}
        or suffix
        not in {
            "",
            ".",
            ",",
            ";",
            "and",
            "and.",
            "and,",
            "and;",
            ". and",
            ", and",
            "; and",
        }
    ):
        return None
    replacement = _collapse_inner_ws(match.group("new") or "")
    typed_replacement = _collapse_inner_ws(quoted[0])
    anchor = _collapse_inner_ws(match.group("anchor") or "")
    if not anchor or not replacement or replacement != typed_replacement:
        return None
    return _QuotedInsertAfterQuotedAnchor(anchor=anchor, replacement=replacement)


_UNDESIGNATED_PARAGRAPH_SCOPE_RE = re.compile(
    r"\bin\s+the\s+"
    r"(?P<ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|final)\s+"
    r"undesignated\s+paragraph\b",
    re.IGNORECASE,
)
_EXPLICIT_TEXT_OCCURRENCE_RE = compile_classifier_regex(
    r"\b(?:the )?"
    r"(?P<ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|final)"
    r" place(?: where)? (?:it|they) (?:appears?|occurs?)\b",
    re.IGNORECASE,
    classifier_id="us_amendatory_explicit_text_occurrence",
)
_ORDINAL_WORD_TO_INDEX = {
    "first": 0,
    "second": 1,
    "third": 2,
    "fourth": 3,
    "fifth": 4,
    "sixth": 5,
    "seventh": 6,
    "eighth": 7,
    "ninth": 8,
    "tenth": 9,
}


_UndesignatedParagraphOccurrenceMode = Literal["Auto", "Last"]


@dataclass(frozen=True, slots=True)
class _ExplicitTextOccurrence:
    """Source-owned ordinal for a quoted text anchor."""

    occurrence: int
    occurrence_mode: _UndesignatedParagraphOccurrenceMode


def _explicit_text_occurrence(
    raw_text: str,
    scope_text: str = "",
) -> _ExplicitTextOccurrence | None:
    """Parse a phrase occurrence such as ``the second place it appears``.

    This is deliberately a small source-language recognizer.  It emits a typed
    selector for lowering; replay never re-scans the prose to rediscover the
    ordinal.  Unsupported wording remains on the normal unresolved/residual
    path rather than being guessed as first occurrence.
    """
    match = _EXPLICIT_TEXT_OCCURRENCE_RE.search(f"{scope_text} {raw_text}")
    if match is None:
        return None
    ordinal = match.group("ordinal").lower()
    if ordinal in {"last", "final"}:
        return _ExplicitTextOccurrence(occurrence=-1, occurrence_mode="Last")
    return _ExplicitTextOccurrence(
        occurrence=_ORDINAL_WORD_TO_INDEX[ordinal],
        occurrence_mode="Auto",
    )


def _undesignated_paragraph_occurrence(
    raw_text: str,
    scope_text: str = "",
) -> tuple[int, _UndesignatedParagraphOccurrenceMode, bool]:
    """Return selector occurrence/mode for an undesignated-paragraph scope.

    The occurrence value is a statutory-paragraph ordinal, not a global match
    occurrence. It is only meaningful when paired with
    ``UNDESIGNATED_PARAGRAPH_OCCURRENCE_PROVENANCE``.
    """
    m = _UNDESIGNATED_PARAGRAPH_SCOPE_RE.search(f"{scope_text} {raw_text}")
    if m is None:
        return (0, "Auto", False)
    ordinal = m.group("ordinal").lower()
    if ordinal in {"last", "final"}:
        return (-1, "Last", True)
    return (_ORDINAL_WORD_TO_INDEX[ordinal], "Auto", True)
# "inserting '<X>' after the subsection/paragraph designation" (or the source's
# shorter ``after the enumerator`` form) — a structural sub-unit *designator*
# anchor. The designator is the "(a)" / "(1)" label OUTSIDE the running prose;
# LawVM's TEXT_REPLACE matches against body text only. Held out as a typed
# finding.
_DESIGNATION_ANCHOR_INSERT_RE = compile_classifier_regex(
    r"\binserting\s+[\"\u201c][^\"\u201c\u201d]{0,400}[\"\u201d]\s+"
    r"after\s+the\s+(?:(?:subsection|paragraph|subparagraph|clause|subclause|item)\s+designation|enumerator)\b",
    re.IGNORECASE,
    classifier_id="us_amendatory_designation_anchor_insert",
)
# Chapter-analysis / table-of-sections STRIKE. Recognizes the drafting shapes:
#   - "amended by striking the items relating to sections 1703, 1705, 1706, and 1707"
#   - "amended by striking the item relating to section 1725"
#   - "amended by striking the table of sections at the beginning of the chapter"
#   - "amended by striking the matter relating to subchapter VI"
#   - "amended by striking the item relating to each of the following positions:..."
# Like the insert form, this amends the chapter's TABLE OF SECTIONS (an
# editorial aggregate), NOT a section body; held out as a typed finding. The
# "the following:" tail shape (§4 of the family) accepts a <quotedContent>
# block (the struck text) but LawVM has no chapter-analysis node to delete
# against, so it stays held out. Routed through ``compile_classifier_regex``
# per AGENTS.md §2.4. Source witness: PL 108-136 §1073, PL 108-375 §1034.
_CHAPTER_ANALYSIS_STRIKE_RE = compile_classifier_regex(
    r"\bstriking\s+"
    r"(?:"
    # "the items relating to sections 1703[, 1705[, and 1707]]"
    r"the\s+items?\s+relating\s+to\s+sections?\s+[0-9A-Za-z]+"
    # "the table of sections at the beginning of chapter N"
    r"|the\s+table\s+of\s+sections\b"
    # "the table of contents at the beginning of chapter N"
    r"|the\s+table\s+of\s+contents\b"
    # "the matter relating to [subchapter|chapter|section] N"
    r"|the\s+matter\s+relating\s+to\s+(?:sub)?chapter\s+[0-9A-Za-z]+"
    r")",
    re.IGNORECASE,
    classifier_id="us_amendatory_chapter_analysis_strike",
)
# Ordinal table-item variant: ``the item relating to the second section 44737``.
# Keep it as a separate fixed-shape classifier so the established broad family
# retains its safety proof and the optional ``the`` does not add a nested-
# backtracking branch to that hot-path pattern.
_CHAPTER_ANALYSIS_ORDINAL_STRIKE_RE = compile_classifier_regex(
    r"\bstriking (?:the )?item relating to (?:the )?"
    r"(?:first|second|third|fourth|fifth) section [0-9A-Za-z]+\b",
    re.IGNORECASE,
    classifier_id="us_amendatory_chapter_analysis_ordinal_strike",
)
# "Section X is amended by striking section N" — a whole-section strike named
# by a bare USC section NUMBER (no parens, no quoted text). The recognizer
# fires only when the strike is the bare-number form (so ``striking section
# 1763`` matches, but ``striking subsection (c)`` does NOT, leaving the
# structural-subunit path to handle the parenthesised form). Source witness:
# PL 108-136 §1073, PL 109-155 §602, PL 109-173 §632. Routed through
# ``compile_classifier_regex`` per AGENTS.md §2.4.
_SECTION_NUMBER_STRIKE_RE = compile_classifier_regex(
    # Real corpus forms are 'section N' (digit), 'section 2473e' (digit+letter),
    # 'chapter 107' / 'chapter 106A' (digit, optionally with letter). The bare
    # bounded pattern ``\d+[A-Za-z]?`` covers every real form; a more open
    # ``[A-Za-z\-]*\d*`` would create adjacent variable backtracking repeats.
    r"\bstriking\s+(?P<kind>section|chapter|subchapter)\s+"
    r"(?P<label>\d+[A-Za-z]?)\b",
    re.IGNORECASE,
    classifier_id="us_amendatory_section_number_strike",
)
# "striking the following: '<X>'" — a strike whose struck operand lives in a
# <quotedContent> payload rather than a <quotedText>. Pure-strike form (no
# "and inserting" tail). Recognizer is a hot-path prefilter on every strike
# instruction whose <quotedText> list is empty; the handler reads the
# <quotedContent> payload to obtain the struck text. Source witness: PL 113-188
# §301(b)(1); PL 110-254 §511; PL 109-288 §1046. Routed through
# ``compile_classifier_regex`` per AGENTS.md §2.4.
_STRIKE_FOLLOWING_RE = compile_classifier_regex(
    r"\bstriking\s+the\s+following\s*:\s*[\"“”]",
    re.IGNORECASE,
    classifier_id="us_amendatory_strike_following",
)
# Open-ended tail strike: deletes from an anchor to the end of the node.
#
# Routed through ``compile_classifier_regex`` (Wave 5 migration, regex review M4)
# so the backtracking lint and required-literal prefilter are enforced (AGENTS.md
# §2.4). The ``striking … and all that follows`` literal prefix anchors the
# prefilter; the quoted capture is bounded to 500 chars.
_TAIL_STRIKE_RE = compile_classifier_regex(
    r"striking\s+[\"“”'](?P<old>[^\"“”']{0,500})[\"“”']\s+"
    # Keep the same bounded structural descriptor accepted by the through-tail
    # recognizer; without it this outer dispatch guard falls through to the
    # generic two-quote swap before the typed bounded-tail branch can run.
    r"(?>(?:in\s+the\s+matter\s+preceding\s+"
    r"(?:section|subsection|paragraph|subparagraph|clause|subclause)\s+"
    r"\([0-9A-Za-z]+\)\s+))?"
    r"and\s+all\s+that\s+follows",
    re.IGNORECASE,
    classifier_id="us.amendatory.tail_strike_re",
)
# Inverted drafting order: ``striking all that follows "OLD" and inserting
# "NEW"``.  This is the same open-ended tail operation as ``_TAIL_STRIKE_RE``;
# only the source-language order of the tail marker and its anchor changes.
# Keep the classifier narrow and let the typed operand parser below prove that
# the captures are exactly the extracted <quotedText> operands before replay
# authority is emitted.  Source witness: PL 112-10 §2255 (42 U.S.C. 11319).
_INVERTED_TAIL_STRIKE_RE = compile_classifier_regex(
    r"striking\s+all\s+that\s+follows\s+[\"“”']"
    r"(?P<old>[^\"“”']{0,500})[\"“”']\s+"
    r"and\s+inserting\s+[\"“”']"
    r"(?P<new>[^\"“”']{0,500})[\"“”']",
    re.IGNORECASE,
    classifier_id="us.amendatory.inverted_tail_strike_re",
)
# Pure inverted tail strike: ``striking all that follows "OLD"``.  It shares
# the open-ended-tail residual with the ordinary-order pure form and must be
# fenced off before the generic quoted-anchor DELETE path.
_INVERTED_TAIL_STRIKE_ANCHOR_RE = compile_classifier_regex(
    r"striking\s+all\s+that\s+follows\s+[\"“”']"
    r"(?P<old>[^\"“”']{0,500})[\"“”']",
    re.IGNORECASE,
    classifier_id="us.amendatory.inverted_tail_strike_anchor_re",
)


@dataclass(frozen=True, slots=True)
class _InvertedTailStrikeInsert:
    """Typed operands for the inverted open-ended tail strike-insert form."""

    old: str
    new: str


def _parse_inverted_tail_strike_insert(
    match: re.Match[str] | None,
    quoted: list[str],
) -> _InvertedTailStrikeInsert | None:
    """Admit inverted tail operands only after source extraction proves them.

    The regex is a surface prefilter.  The extracted <quotedText> sequence is
    the semantic owner, so both captured operands must match it exactly; a
    mismatch remains on the caller's typed residual path instead of allowing
    raw prose to smuggle a selector or replacement into replay.
    """
    if match is None or len(quoted) != 2:
        return None
    captured = tuple(
        _collapse_inner_ws(match.group(name) or "") for name in ("old", "new")
    )
    if captured != tuple(quoted):
        return None
    return _InvertedTailStrikeInsert(old=captured[0], new=captured[1])


# Bounded tail strike: deletes from anchor through a second anchor.
#
# Routed through ``compile_classifier_regex`` (Wave 5 migration, regex review M4)
# so the backtracking lint and required-literal prefilter are enforced (AGENTS.md
# §2.4). Same shape as ``_TAIL_STRIKE_RE`` plus a literal ``through`` anchor; the
# quoted captures are bounded to 500 chars per side.
_THROUGH_TAIL_STRIKE_RE = compile_classifier_regex(
    r"striking\s+[\"“”'](?P<old>[^\"“”']{0,500})[\"“”']\s+"
    # USLM sometimes locates the first anchor in a structural phrase before
    # naming the bounded tail (for example, ``in the matter preceding clause
    # (i) and all that follows through ...``).  This is only a bounded surface
    # connector: the typed quotedText operands below still own both deletion
    # anchors and the replacement payload.
    # Keep the bounded connector atomic so the optional branch does not add a
    # nested backtracking repeat to this hot-path classifier.
    r"(?>(?:in\s+the\s+matter\s+preceding\s+"
    r"(?:section|subsection|paragraph|subparagraph|clause|subclause)\s+"
    r"\([0-9A-Za-z]+\)\s+))?"
    r"and\s+all\s+that\s+follows\s+through\s+[\"“”'](?P<end>[^\"“”']{0,500})[\"“”']",
    re.IGNORECASE,
    classifier_id="us.amendatory.through_tail_strike_re",
)

_THROUGH_TAIL_DUPLICATE_FOR_THE_RE = compile_classifier_regex(
    r"(?P<first>\bfor\s+the)\s+for\s+the\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.through_tail_duplicate_for_the",
)


def _normalize_through_tail_duplicate_for_the(value: str) -> tuple[str, bool]:
    """Normalize one source-published adjacent ``for the`` duplicate.

    The extracted quoted operand is the semantic owner.  Only one exact
    duplicate is admitted; multiple matches remain untouched so the parser
    cannot turn an arbitrary repeated phrase into a replay selector.
    """

    matches = tuple(_THROUGH_TAIL_DUPLICATE_FOR_THE_RE.finditer(value))
    if len(matches) != 1:
        return value, False
    match = matches[0]
    return value[: match.start()] + match.group("first") + value[match.end() :], True

# A source-language variant quotes the OLD section reference but leaves the NEW
# reference bare (PL 114-94 §3012(a)(2)(A)(i)). This is a classifier only; the
# extracted quotedText operand and the bounded citation parser below own replay
# authority. Restrict the capture to one section number plus one parenthesized
# subunit so a prose sentence cannot become an arbitrary text replacement.
_UNQUOTED_REFERENCE_STRIKE_INSERT_RE = compile_classifier_regex(
    r"\bstriking[ \t]{1,20}[\"“](?P<old>[^\"”]{1,400})[\"”]"
    r"[ \t]{1,20}and[ \t]{1,20}inserting[ \t]{1,20}"
    r"(?P<new>section[ \t]{1,20}[0-9A-Za-z]+(?:\([0-9A-Za-z]\))?)(?:;|,|\.)",
    re.IGNORECASE,
    classifier_id="us.amendatory.strike_insert_unquoted_reference",
)

# A source-published clause may quote the OLD action phrase as ordinary prose
# while carrying only the NEW section list in one typed ``quotedText`` child:
# ``by “striking sections 375 and 376” and inserting “sections 275 and 276”``.
# This is a routing prefilter only.  The typed parser below proves the single
# extracted replacement, equal list cardinality, unique labels, resolved text
# target, and bounded source suffix before replay authority is emitted.
_UNQUOTED_OLD_SECTION_LIST_STRIKE_INSERT_RE = compile_classifier_regex(
    r"\bby[ \t]{1,20}[\"\u201c][ \t]{0,20}striking[ \t]{1,20}"
    r"(?P<old>sections?[ \t]{1,20}[0-9A-Za-z][0-9A-Za-z ,]{0,99})"
    r"[ \t]{0,20}[\"\u201d][ \t]{1,20}and[ \t]{1,20}inserting[ \t]{1,20}[\"\u201c]"
    r"(?P<new>sections?[ \t]{1,20}[0-9A-Za-z][0-9A-Za-z ,]{0,99})"
    r"[ \t]{0,20}[\"\u201d]",
    re.IGNORECASE,
    classifier_id="us.amendatory.strike_insert_unquoted_section_list",
)

# Contextual strike/insert: ``striking "X" after/before "Y" and inserting
# "Z"``.  This is a prefilter/shape recognizer only; the typed parser below
# verifies that the three captures are exactly the three <quotedText> operands
# extracted from the source element before lowering can acquire replay authority.
# Captures are bounded because these are inline operands, not structural blocks.
_CONTEXTUAL_STRIKE_INSERT_RE = compile_classifier_regex(
    r"\bstriking\s+[\"“”'](?P<struck>[^\"“”']{1,400})[\"“”']\s+"
    r"(?P<direction>after|before)\s+[\"“”'](?P<context>[^\"“”']{1,400})[\"“”']\s+"
    # _text_of has already collapsed source whitespace, so this optional
    # connector is intentionally literal. Keeping quantifiers out of the
    # optional group satisfies the classifier backtracking gate.
    r"and\s+inserting\s+(?:the following: )?"
    r"[\"“”'](?P<inserted>[^\"“”']{1,600})[\"“”']",
    re.IGNORECASE,
    classifier_id="us.amendatory.contextual_strike_insert_re",
)

# Pure contextual strike: ``striking "X" before/after "Y"``.  This is only a
# classifier prefilter.  The typed parser below requires exactly two extracted
# ``<quotedText>`` operands in the same order before lowering can construct the
# composite selector.  The operands and the bounded prose shape are deliberately
# shared with the strike/insert lane, but the pure strike has no replacement quote.
_CONTEXTUAL_STRIKE_RE = compile_classifier_regex(
    r"\bstriking\s+[\"“”'](?P<struck>[^\"“”']{1,400})[\"“”']\s+"
    r"(?P<direction>after|before)\s+[\"“”'](?P<context>[^\"“”']{1,400})[\"“”']",
    re.IGNORECASE,
    classifier_id="us.amendatory.contextual_strike_re",
)


@dataclass(frozen=True, slots=True)
class _ContextualStrikeInsert:
    """Typed operands for a contextual strike/insert boundary replacement."""

    struck: str
    context: str
    inserted: str
    direction: Literal["after", "before"]


@dataclass(frozen=True, slots=True)
class _ContextualStrike:
    """Typed operands for a pure contextual strike boundary."""

    struck: str
    context: str
    direction: Literal["after", "before"]


@dataclass(frozen=True, slots=True)
class _UnquotedReferenceStrikeInsert:
    """Typed operands for the one-quoted-old/bare-section-reference form."""

    old: str
    new: str


@dataclass(frozen=True, slots=True)
class _UnquotedOldSectionListStrikeInsert:
    """Typed section-list operands with a source-quoted OLD phrase."""

    old: str
    new: str


def _section_list_labels(text: str) -> tuple[str, ...] | None:
    """Return the bounded labels of a plural ``section`` list."""

    collapsed = _collapse_inner_ws(text)
    match = re.fullmatch(
        r"sections?\s+([0-9A-Za-z]+(?:\s*(?:,|and)\s*[0-9A-Za-z]+)+)",
        collapsed,
        re.IGNORECASE,
    )
    if match is None:
        return None
    labels = tuple(
        token
        for token in re.findall(r"[0-9A-Za-z]+", match.group(1))
        if token.lower() != "and"
    )
    if len(labels) < 2 or len(set(labels)) != len(labels):
        return None
    return labels


def _parse_unquoted_old_section_list_strike_insert(
    match: re.Match[str] | None,
    quoted: list[str],
    payload_node: IRNode | None,
    text_target: LegalAddress,
) -> _UnquotedOldSectionListStrikeInsert | None:
    """Validate the raw OLD list against one typed NEW quoted operand."""

    if (
        match is None
        or len(quoted) != 1
        or payload_node is not None
        or not text_target.path
    ):
        return None
    old = _collapse_inner_ws(match.group("old") or "")
    new = _collapse_inner_ws(match.group("new") or "")
    old_labels = _section_list_labels(old)
    new_labels = _section_list_labels(new)
    if (
        old_labels is None
        or new_labels is None
        or len(old_labels) != len(new_labels)
        or new != _collapse_inner_ws(quoted[0])
    ):
        return None
    return _UnquotedOldSectionListStrikeInsert(old=old, new=new)


def _parse_unquoted_reference_strike_insert(
    match: re.Match[str] | None,
    quoted: list[str],
    payload_node: IRNode | None,
    text_target: LegalAddress,
) -> _UnquotedReferenceStrikeInsert | None:
    """Validate the bare NEW citation against source-owned operands and scope."""
    if (
        match is None
        or len(quoted) != 1
        or payload_node is not None
        or not text_target.path
    ):
        return None
    old = _collapse_inner_ws(match.group("old") or "")
    new = _collapse_inner_ws(match.group("new") or "")
    if old != _collapse_inner_ws(quoted[0]):
        return None
    if not new.lower().startswith("section "):
        return None
    return _UnquotedReferenceStrikeInsert(old=old, new=new)


def _parse_contextual_strike_insert(
    match: re.Match[str], quoted: list[str]
) -> _ContextualStrikeInsert | None:
    """Validate a contextual strike/insert match against extracted source operands.

    The regex is deliberately only a surface prefilter.  ``quoted`` is the typed
    operand list owned by extraction; an exact three-operand match is required
    before the lowerer constructs a selector.  A mismatch remains a residual in
    the caller instead of allowing the raw-text captures to smuggle authority.
    """
    if len(quoted) != 3:
        return None
    captured = tuple(
        _collapse_inner_ws(match.group(name) or "")
        for name in ("struck", "context", "inserted")
    )
    if captured != tuple(quoted):
        return None
    direction = (match.group("direction") or "").lower()
    if direction == "after":
        normalized_direction: Literal["after", "before"] = "after"
    elif direction == "before":
        normalized_direction = "before"
    else:
        return None
    return _ContextualStrikeInsert(
        struck=captured[0],
        context=captured[1],
        inserted=captured[2],
        direction=normalized_direction,
    )


def _parse_contextual_strike(
    match: re.Match[str], quoted: list[str]
) -> _ContextualStrike | None:
    """Validate a pure contextual strike against typed source operands.

    The surface match never grants replay authority on its own.  An exact
    two-operand match against extraction-owned ``quotedText`` children is
    required; otherwise the caller preserves the instruction as a typed finding
    instead of falling through to a bare first/every-occurrence strike.
    """
    if len(quoted) != 2:
        return None
    captured = tuple(
        _collapse_inner_ws(match.group(name) or "")
        for name in ("struck", "context")
    )
    if captured != tuple(quoted):
        return None
    direction = (match.group("direction") or "").lower()
    if direction == "after":
        normalized_direction: Literal["after", "before"] = "after"
    elif direction == "before":
        normalized_direction = "before"
    else:
        return None
    return _ContextualStrike(
        struck=captured[0],
        context=captured[1],
        direction=normalized_direction,
    )
# Positional END anchor for the through-tail form ("striking 'X' and all that
# follows through <positional END> and inserting..."). When the END anchor is
# described positionally ("the period at the end", "the semicolon at the end",
# "the end of the paragraph") rather than as a quoted literal, the through-tail
# form has NO second <quotedText> and ``_THROUGH_TAIL_STRIKE_RE`` does not
# match — but the raw text still names a BOUNDED deletion that the open-ended
# tail-strike-insert lowering MUST NOT absorb (a positional END is not the same
# as an open-ended delete-to-end-of-node). The exact terminal punctuation form
# is admitted by ``_TERMINAL_PUNCT_TAIL_STRIKE_RE``; this guard still holds
# unsupported positional endpoints out as typed findings. Quantifiers are
# bounded; the END phrase is limited to 100 chars (much shorter than the
# realistic shapes, which are <=80 chars in the corpus).
_THROUGH_TAIL_POSITIONAL_END_RE = re.compile(
    r"\band\s+all\s+that\s+follows\s+through\s+[^\"“”'\n]{1,100}?\s+and\s+inserting\b",
    re.IGNORECASE,
)

# ``... through the end of the subsection and inserting the following`` is
# source-bounded when the resolved target itself is that subsection.  This
# classifier only routes the endpoint phrase; the typed parser below proves
# the one quoted OLD anchor, one quotedContent replacement, exact subsection
# scope, and single strike/insert action pair.
_SUBSECTION_END_TAIL_STRIKE_RE = compile_classifier_regex(
    r"\band[ \t]{1,40}all[ \t]{1,40}that[ \t]{1,40}follows[ \t]{1,40}"
    r"through[ \t]{1,40}the[ \t]{1,40}end[ \t]{1,40}of[ \t]{1,40}"
    r"(?:the )?subsection[ \t]{1,40}and[ \t]{1,40}inserting\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.subsection_end_tail_strike",
)


def _parse_subsection_end_tail_strike_insert(
    raw_text: str,
    target: LegalAddress,
    quoted: list[str],
    payload_node: IRNode | None,
    actions: list[str],
) -> IRNode | None:
    """Prove a target-subsection-bounded tail with a typed replacement block."""
    if (
        _SUBSECTION_END_TAIL_STRIKE_RE.search(raw_text) is None
        or len(quoted) != 1
        or payload_node is None
        or not payload_node.text
        or target.leaf_kind() != "subsection"
        or actions.count("delete") != 1
        or actions.count("insert") != 1
    ):
        return None
    return payload_node


def _parse_subsection_end_tail_strike_insert_quoted(
    raw_text: str,
    target: LegalAddress,
    quoted: list[str],
    payload_node: IRNode | None,
    actions: list[str],
) -> str | None:
    """Prove a subsection-bounded tail whose NEW operand is quoted text."""
    if (
        _SUBSECTION_END_TAIL_STRIKE_RE.search(raw_text) is None
        or len(quoted) != 2
        or payload_node is not None
        or not quoted[0]
        or not quoted[1]
        or target.leaf_kind() != "subsection"
        or actions.count("delete") != 1
        or actions.count("insert") != 1
    ):
        return None
    return quoted[1]


# A positional punctuation endpoint can still be source-proven when the
# instruction names the terminal mark explicitly: ``through the period at the
# end and inserting ...``.  This is a classifier only; the typed parser below
# requires exactly one quoted OLD anchor and one typed quotedContent payload
# before it mints a bounded replay operation.
_TERMINAL_PUNCT_TAIL_STRIKE_RE = compile_classifier_regex(
    r"\band[ \t]{1,40}all[ \t]{1,40}that[ \t]{1,40}follows[ \t]{1,40}"
    r"through[ \t]{1,40}(?:the|a|an)[ \t]{1,40}"
    r"(?P<punct>period|semicolon|comma|colon)[ \t]{1,40}"
    r"at[ \t]{1,40}the[ \t]{1,40}end[ \t]{1,40}"
    r"and[ \t]{1,40}inserting\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.terminal_punct_tail_strike",
)


@dataclass(frozen=True, slots=True)
class _TerminalPunctuationTailStrikeInsert:
    """Typed bounded tail replacement ending at terminal punctuation."""

    punctuation: str
    payload: IRNode


def _parse_terminal_punctuation_tail_strike_insert(
    raw_text: str,
    target: LegalAddress,
    quoted: list[str],
    payload_node: IRNode | None,
) -> _TerminalPunctuationTailStrikeInsert | None:
    """Admit only a structurally scoped, punctuation-bounded tail replacement.

    The raw phrase routes the recognizer, but replay authority requires one
    source-owned quoted OLD anchor, one typed replacement payload, a mapped
    punctuation word, and a sub-unit target whose terminal boundary can be
    materialized without widening to its host section.
    """
    match = _TERMINAL_PUNCT_TAIL_STRIKE_RE.search(raw_text)
    if match is None or len(quoted) != 1 or payload_node is None:
        return None
    if not payload_node.text or target.leaf_kind() not in {
        "subsection",
        "paragraph",
        "subparagraph",
        "clause",
        "subclause",
    }:
        return None
    punctuation = _end_punctuation_char(match.group("punct"))
    if punctuation is None:
        return None
    return _TerminalPunctuationTailStrikeInsert(
        punctuation=punctuation,
        payload=payload_node,
    )


# Open-ended tail form whose replacement is a prose punctuation word rather
# than a quotedText/quotedContent operand: ``striking “OLD” and all that
# follows and inserting a period``.  The tail boundary is still owned by the
# typed address; this classifier only routes the source shape to the parser.
# Keep the structural terminator bounded so a following compound action cannot
# be consumed by the punctuation-word lane.
_TAIL_PUNCT_WORD_STRIKE_RE = compile_classifier_regex(
    r"\band[ \t]{1,40}all[ \t]{1,40}that[ \t]{1,40}follows[ \t]{1,40}"
    r"and[ \t]{1,40}inserting[ \t]{1,40}(?:a|an|the)[ \t]{1,40}"
    r"(?P<punct>period|semicolon|comma|colon)\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.tail_punct_word_strike",
)


@dataclass(frozen=True, slots=True)
class _TailPunctuationWordStrikeInsert:
    """Typed replacement for an open-ended tail punctuation-word strike."""

    punctuation: str


def _parse_tail_punctuation_word_strike_insert(
    raw_text: str,
    target: LegalAddress,
    quoted: list[str],
    payload_node: IRNode | None,
) -> _TailPunctuationWordStrikeInsert | None:
    """Admit a punctuation-word tail only after typed operand/scope proof.

    The regex is a routing prefilter.  Replay authority additionally requires
    exactly one extracted quoted OLD anchor, no structural payload (a payload
    tail is a different family), a mapped punctuation word, and a concrete USC
    section/sub-unit target.  A malformed or compound shape therefore remains
    on the caller's typed tail residual instead of becoming a generic phrase
    replacement.
    """
    match = _TAIL_PUNCT_WORD_STRIKE_RE.search(raw_text)
    suffix = raw_text[match.end() :].strip() if match is not None else ""
    if (
        match is None
        or len(quoted) != 1
        or payload_node is not None
        or not target.path
        or target.leaf_kind() not in {"section", *_USC_LEVELS}
        or suffix
        not in {
            "",
            ".",
            ",",
            ";",
            "and",
            "and.",
            "and,",
            "and;",
            ". and",
            ", and",
            "; and",
        }
    ):
        return None
    punctuation = _punctuation_word_to_char(match.group("punct"))
    if punctuation is None:
        return None
    return _TailPunctuationWordStrikeInsert(punctuation=punctuation)

# ``... through the end of paragraph (1) and inserting the following`` is a
# bounded structural endpoint, not the positional punctuation/end-of-node form
# held out by ``_THROUGH_TAIL_POSITIONAL_END_RE``. This regex only routes the
# surface shape; the typed parser below proves the target child and payload tree.
_STRUCTURAL_END_TAIL_STRIKE_RE = compile_classifier_regex(
    r"\band\s+all\s+that\s+follows\s+through\s+the\s+end\s+of\s+"
    r"(?P<kind>paragraph)\s+\((?P<label>[0-9A-Za-z]+)\)\s+"
    r"and\s+inserting\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.structural_end_tail_strike",
)


@dataclass(frozen=True, slots=True)
class _StructuralEndTailStrikeInsert:
    """Typed parent-span replacement proven by a structural child boundary."""

    target: LegalAddress
    payload: IRNode
    normalized_quote_markers: bool
    multi_child_payload: bool = False


def _structural_end_payload_paragraphs(
    payload_parent: IRNode, endpoint_label: str
) -> tuple[tuple[IRNode, ...], bool] | None:
    """Validate a direct paragraph prefix beginning at the named endpoint.

    A one-paragraph payload is the established lane.  The only broader form we
    admit is a source-owned contiguous numeric run ``(N), (N+1), ...`` whose
    first child is exactly the endpoint.  This proves that the extra children
    are part of the replacement prefix rather than an unrelated sibling smuggled
    through the payload; non-numeric, gapped, or mixed direct children remain a
    residual.  The boolean marks the transient multi-child case for the dry-run
    index, where duplicate labels may coexist until a following renumber op.
    """
    if any(child.kind is not IRNodeKind.PARAGRAPH for child in payload_parent.children):
        return None
    paragraphs = tuple(
        child
        for child in payload_parent.children
        if child.kind is IRNodeKind.PARAGRAPH and child.label is not None
    )
    if not paragraphs or paragraphs[0].label is None:
        return None
    if paragraphs[0].label.casefold() != endpoint_label.casefold():
        return None
    if len(paragraphs) == 1:
        return paragraphs, False
    labels = tuple(child.label or "" for child in paragraphs)
    if not endpoint_label.isdecimal() or not all(label.isdecimal() for label in labels):
        return None
    start = int(endpoint_label)
    if tuple(int(label) for label in labels) != tuple(
        start + offset for offset in range(len(labels))
    ):
        return None
    return paragraphs, True


def _parse_structural_end_tail_strike_insert(
    raw_text: str,
    target: LegalAddress,
    quoted: list[str],
    payload_node: IRNode | None,
) -> _StructuralEndTailStrikeInsert | None:
    """Prove a bounded tail replacement from the source-owned payload tree.

    The surface endpoint is only a prefilter. Admission requires one quoted old
    anchor whose explicit ``(parent)(child)`` labels agree with the target, one
    typed payload subsection carrying the matching paragraph as the first member
    of either a one-child payload or a contiguous numeric direct-child prefix,
    and a normalized payload marker run. No live-tree search or raw-text endpoint
    inference is used.
    """
    match = _STRUCTURAL_END_TAIL_STRIKE_RE.search(raw_text)
    if match is None or len(quoted) != 1 or payload_node is None:
        return None
    if target.leaf_kind() != "subsection" or not target.path:
        return None
    parent_label = target.path[-1][1]
    child_label = match.group("label")
    old_anchor = _collapse_inner_ws(quoted[0])
    expected_prefix = f"({parent_label})({child_label})"
    if not old_anchor.casefold().startswith(expected_prefix.casefold()):
        return None

    payload_parents = tuple(
        child
        for child in payload_node.children
        if child.kind is IRNodeKind.SUBSECTION
        and child.label is not None
        and child.label.casefold() == parent_label.casefold()
    )
    if len(payload_parents) != 1:
        return None
    payload_children = tuple(
        child
        for child in payload_parents[0].children
        if child.kind is IRNodeKind.PARAGRAPH
        and child.label is not None
        and child.label.casefold() == child_label.casefold()
    )
    paragraph_result = _structural_end_payload_paragraphs(
        payload_parents[0], child_label
    )
    if len(payload_children) != 1 or paragraph_result is None:
        return None
    _direct_paragraphs, multi_child_payload = paragraph_result
    child_payload = payload_children[0]
    child_text = _peel_enclosing_quotes(_collapse_ws_strip(child_payload.text))
    normalized_child_text, normalized_child_markers = (
        _normalize_structural_quote_markers(child_text)
    )
    if not normalized_child_text or _leading_payload_label(normalized_child_text) != child_label:
        return None
    normalized_child = child_payload
    if normalized_child_text != child_payload.text:
        normalized_child = IRNode(
            kind=child_payload.kind,
            label=child_payload.label,
            text=normalized_child_text,
            attrs=child_payload.attrs,
            children=child_payload.children,
        )
    payload_text = _peel_enclosing_quotes(_collapse_ws_strip(payload_parents[0].text))
    normalized_text, normalized_parent_markers = _normalize_structural_quote_markers(
        payload_text
    )
    if not normalized_text or _leading_payload_label(normalized_text) != parent_label:
        return None
    payload = payload_parents[0]
    if normalized_text != payload.text or normalized_child is not child_payload:
        payload = IRNode(
            kind=payload.kind,
            label=payload.label,
            text=normalized_text,
            attrs=payload.attrs,
            children=tuple(
                normalized_child if child is child_payload else child
                for child in payload.children
            ),
        )
    return _StructuralEndTailStrikeInsert(
        target=target,
        payload=payload,
        normalized_quote_markers=normalized_child_markers or normalized_parent_markers,
        multi_child_payload=multi_child_payload,
    )


# "redesignating paragraphs (3) through (7) as paragraphs (4) through (8)" — a
# contiguous range relabel. The two endpoints define the shift; each member is
# relabelled by the same offset. The lowerer enumerates only bounded, source-
# witnessed label families (numeric, single-letter alpha, and canonical Roman),
# preserving a residual for other forms rather than guessing a sequence.
_REDESIGNATE_RANGE_RE = re.compile(
    rf"redesignating\s+(?P<from_kind>{_KIND_WORDS})s?\s+"
    r"\((?P<from_lo>[0-9A-Za-z]+)\)\s+(?P<from_connector>through|though)\s+\((?P<from_hi>[0-9A-Za-z]+)\)\s*,?\s+as\s+"
    rf"(?P<to_kind>{_KIND_WORDS})s?\s+"
    r"\((?P<to_lo>[0-9A-Za-z]+)\)(?P<to_connector_comma>,?)\s+(?P<to_connector>through|though)\s+\((?P<to_hi>[0-9A-Za-z]+)\)"
    # Some enacted lists omit the comma before ``respectively``. The word is
    # still an explicit list-order marker; punctuation is not a semantic
    # operand, so accept either ``..., respectively`` or ``... respectively``.
    r"(?:,?\s*respectively)?" + _STRUCTURAL_ACTION_TRAIL,
    re.IGNORECASE,
)
_REDESIGNATE_RANGE_THOUGH_RE = compile_classifier_regex(
    r"\([0-9A-Za-z]+\)\s+though\s+\([0-9A-Za-z]+\)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_range_through_typo",
)


def _redesignate_range_has_through_typo(raw_text: str) -> bool:
    """Return whether the canonical range parse captured ``though``.

    The classifier above is only a cheap surface prefilter.  The canonical
    range recognizer owns the connector fields, so this check never promotes a
    free-standing ``though`` elsewhere in the amendment into a finding.
    """
    match = _REDESIGNATE_RANGE_RE.search(_strip_redesignate_modifiers(raw_text))
    return match is not None and (
        match.group("from_connector") == "though"
        or match.group("to_connector") == "though"
    )


def _redesignate_range_has_connector_comma(raw_text: str) -> bool:
    """Return whether the typed range captured a comma before ``through``.

    The comma is a source-published punctuation pathology, not an arbitrary
    punctuation cleanup: the canonical range recognizer owns the destination
    endpoint and exposes the exact comma capture for the named tolerance lane.
    """
    match = _REDESIGNATE_RANGE_RE.search(_strip_redesignate_modifiers(raw_text))
    return match is not None and bool(match.group("to_connector_comma"))


# "redesignating paragraphs (2) and (4) as paragraphs (4) and (5), respectively" —
# a non-contiguous paired relabel.  Each from-label maps in source order to the
# corresponding to-label (the enacted order is authoritative).  The source and
# destination kinds are taken from the prose; when they differ the operation is
# still emitted as a RENUMBER whose target/destination kinds differ, leaving the
# materialization layer to validate.
_REDESIGNATE_PAIRS_RE = re.compile(
    rf"redesignating\s+(?P<from_kind>{_KIND_WORDS})s?\s+"
    r"(?P<from_labels>\((?:[0-9A-Za-z]+)\)(?:\s*(?:,\s*and\s+|,\s*|\s+and\s+)\((?:[0-9A-Za-z]+)\))+)(?:\s+|,\s+)"
    r"as\s+"
    rf"(?P<to_kind>{_KIND_WORDS})s?\s+"
    r"(?P<to_labels>\((?:[0-9A-Za-z]+)\)(?:\s*(?:,\s*and\s+|,\s*|\s+and\s+)\((?:[0-9A-Za-z]+)\))+)"
    r"(?:,?\s*respectively)?" + _STRUCTURAL_ACTION_TRAIL,
    re.IGNORECASE,
)
# A source-published two-member list may repeat the singular clause noun on the
# from side (``clause (x) and clause (xi) as clauses (xi) and (xii)``). Keep
# this exact source-witnessed recognizer inside the typed pair family; a
# different repeated noun remains residual rather than widening the grammar.
# Source witness: PL 114-10 §501(a)(2).
# This is a canonical operand parser, not a surface classifier: the action
# family and target have already been typed before ``_redesignate_pairs`` is
# called.  Keep the parser core suffix-free so the structural tail can be
# checked deterministically below rather than weakening the classifier regex
# safety gate with nested optional whitespace quantifiers.
_REDESIGNATE_REPEATED_KIND_PAIRS_RE = re.compile(
    r"redesignating\s+clause\s+"
    r"\((?P<from_label_1>[0-9A-Za-z]+)\)\s+and\s+clause\s+"
    r"\((?P<from_label_2>[0-9A-Za-z]+)\)\s+as\s+clauses\s+"
    r"\((?P<to_label_1>[0-9A-Za-z]+)\)\s+and\s+"
    r"\((?P<to_label_2>[0-9A-Za-z]+)\)",
    re.IGNORECASE,
)
# Mixed range/list redesignation: a small surface router identifies the
# redesignation head and the destination-kind marker.  Operand ownership is
# deliberately left to the typed scanner below; a broad ``.*?`` classifier here
# would trip the regex safety gate and would blur the parser's proof boundary.
_REDESIGNATE_MIXED_LIST_HEAD_RE = compile_classifier_regex(
    rf"redesignating\s+(?P<from_kind>{_KIND_WORDS})s?\s+",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_mixed_list_head",
)
_REDESIGNATE_MIXED_LIST_AS_RE = compile_classifier_regex(
    rf"\s+as\s+(?P<to_kind>{_KIND_WORDS})s?\s+",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_mixed_list_destination",
)
# Single-unit redesignation: "redesignating subsection (a) as subsection (b)".
# Pattern hoisted from the per-call ``re.search`` in ``_redesignate_destination`` per
# AGENTS.md §2.4 (backtracking discipline: a per-op ``re.search`` with a *constant*
# pattern will be re-compiled by Python's internal regex cache lookup on every call;
# hoisting to module scope removes that lookup and routes the pattern through
# ``compile_classifier_regex`` so the backtracking lint and required-literal prefilter
# are enforced). The ``redesignating`` literal anchors the prefilter; the two label
# groups are bounded parenthesised tokens.
_REDESIGNATE_DESTINATION_RE = compile_classifier_regex(
    rf"redesignating\s+(?P<from_kind>{_KIND_WORDS})\s+"
    r"\((?P<from_label>[0-9A-Za-z]+)\)\s+as\s+"
    rf"(?P<to_kind>{_KIND_WORDS})\s+\((?P<to_label>[0-9A-Za-z]+)\)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_destination_re",
)
# Singular redesignations sometimes name the previously relabelled unit with
# a bare, comma-bounded ``as so redesignated`` marker.  This separate recognizer
# is intentionally exact: it runs on the raw text (before parent-context
# normalization), so ``of/in/each/thereof`` forms cannot be widened into the
# enclosing target by the generic modifier stripper.
_REDESIGNATE_BARE_CONTEXT_DESTINATION_RE = compile_classifier_regex(
    rf"redesignating\s+(?:{_KIND_WORDS})\s+"
    r"\(([0-9A-Za-z]+)\),\s+as\s+so\s+redesignated,\s+as\s+"
    rf"(?:{_KIND_WORDS})\s+\(([0-9A-Za-z]+)\)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_bare_context_destination_re",
)
# A single explicit parent scope can be carried into the operand addresses when
# the enclosing target resolves only to a section: ``clauses (i) and (ii) of
# paragraph (3) ...``.  The parser requires a singular parent; ``of paragraphs
# (1) and (2)`` and ``each of subparagraphs ...`` remain residual because their
# cross-product ownership cannot be inferred from one target address.
_REDESIGNATE_EXPLICIT_PARENT_RE = compile_classifier_regex(
    rf"\s+(?:of|in)\s+(?P<kind>{_KIND_WORDS})\s+"
    r"\((?P<label>[0-9A-Za-z]+)\)\s*,?",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_explicit_parent_context",
)
_REDESIGNATE_BARE_LINEAGE_MODIFIER_RE = compile_classifier_regex(
    r"(?:,\s+|\s+)as\s+so\s+redesignated,\s+",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_bare_lineage_modifier",
)
_REDESIGNATE_BARE_ADDED_BY_RE = compile_classifier_regex(
    r"\s+added\s+by\s+section\s+[0-9A-Za-z]{1,8}"
    r"\([0-9A-Za-z]{1,8}\)\s+of\s+Public\s+Law\s+"
    r"\d{1,3}[‐‑‒–—-]\d{1,4}\s+as\s+",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_bare_added_by_lineage",
)
_REDESIGNATE_DESIGNATION_CONTEXT_RE = compile_classifier_regex(
    r"(?:,\s+|\s+)as\s+designated\s+by\s+the\s+amendment\s+made\s+by\s+"
    r"subparagraph\s+\([0-9A-Za-z]+\),\s+",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_designation_context",
)
_REDESIGNATE_OPERAND_DESCRIPTOR_RE = compile_classifier_regex(
    r"\s+\(relating\x20to\x20[^()]{1,240}\)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_operand_descriptor",
)
# A singular source unit may carry an unparenthesized OLRC descriptor plus a
# relative placement clause: ``subsection (h), relating to ..., that follows
# subsection (j) as subsection (k)``.  The target resolver already owns the
# explicit source label; strip only this bounded descriptor so the canonical
# destination parser can consume the typed ``as`` connector. Source witness:
# PL 114-255 §2038(f)(1).
_REDESIGNATE_FOLLOWING_DESCRIPTOR_RE = re.compile(
    rf"\s*,\s*relating\s+to\s+[^,;]{{1,240}},\s+that\s+follows\s+"
    rf"(?:{_KIND_WORDS})s?\s+\([0-9A-Za-z]+\)",
    re.IGNORECASE,
)
_REDESIGNATE_COMPOUND_CHAIN_SPLIT_RE = compile_classifier_regex(
    r",\s+redesignating\s+",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_compound_chain_split",
)
# ``redesignating subsection (b)(1) as subsection (a) and subparagraphs ...`` —
# the family prefilter is deliberately only a fixed-shape predicate.  The
# parenthesised child lists are parsed by ``_redesignate_nested_compound`` below
# so the classifier cannot become replay authority (§1.11) and the regex-safety
# gate is not asked to reason about a nested list grammar.
_REDESIGNATE_NESTED_COMPOUND_PREFILTER_RE = compile_classifier_regex(
    r"\bredesignating\s+[A-Za-z]{1,24}\s+"
    r"\([0-9A-Za-z]{1,16}\)\([0-9A-Za-z]{1,16}\)\s+as\s+"
    r"[A-Za-z]{1,24}\s+\([0-9A-Za-z]{1,16}\)\s+and\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_nested_compound",
)
_REDESIGNATE_NESTED_SIMPLE_PREFILTER_RE = compile_classifier_regex(
    r"\bredesignating\s+[A-Za-z]{1,24}\s+"
    r"\([0-9A-Za-z]{1,16}\)\([0-9A-Za-z]{1,16}\)\s+as\s+"
    r"[A-Za-z]{1,24}\s+\([0-9A-Za-z]{1,16}\)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_nested_simple",
)
_REDESIGNATE_NESTED_SIMPLE_RE = re.compile(
    rf"redesignating\s+(?P<outer_kind>{_KIND_WORDS})\s+"
    r"\((?P<outer_label>[0-9A-Za-z]{1,16})\)"
    r"\((?P<inner_label>[0-9A-Za-z]{1,16})\)\s+as\s+"
    rf"(?P<destination_kind>{_KIND_WORDS})\s+"
    r"\((?P<destination_label>[0-9A-Za-z]{1,16})\)",
    re.IGNORECASE,
)
_REDESIGNATE_NESTED_COMPOUND_HEAD_RE = re.compile(
    rf"redesignating\s+(?P<outer_kind>{_KIND_WORDS})\s+"
    r"\((?P<outer_label>[0-9A-Za-z]{1,16})\)"
    r"\((?P<inner_label>[0-9A-Za-z]{1,16})\)\s+as\s+"
    rf"(?P<destination_kind>{_KIND_WORDS})\s+"
    r"\((?P<destination_label>[0-9A-Za-z]{1,16})\)\s+and\s+"
    rf"(?P<child_kind>{_KIND_WORDS})s?\s+",
    re.IGNORECASE,
)
_REDESIGNATE_NESTED_COMPOUND_PARENT_RE = re.compile(
    rf"\s+of\s+that\s+(?P<parent_kind>{_KIND_WORDS})\s+as\s+",
    re.IGNORECASE,
)
_REDESIGNATE_NESTED_COMPOUND_DESTINATION_HEAD_RE = re.compile(
    rf"(?P<child_destination_kind>{_KIND_WORDS})s?\s+",
    re.IGNORECASE,
)
_REDESIGNATE_NESTED_COMPOUND_RESPECTIVELY_RE = re.compile(
    r"\brespectively\b",
    re.IGNORECASE,
)
_REDESIGNATE_SUCH_PARENT_RE = compile_classifier_regex(
    rf"\s+of\s+such\s+(?P<kind>{_KIND_WORDS})\s+"
    r"\((?P<label>[0-9A-Za-z]+)\)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_such_parent",
)
_REDESIGNATE_PAIRED_PARENT_HEAD_RE = compile_classifier_regex(
    rf"redesignating\s+(?P<child_kind>{_KIND_WORDS})s?\s+",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_paired_parent_head",
)
_REDESIGNATE_PAIRED_PARENT_OF_RE = compile_classifier_regex(
    rf"\s+of\s+(?P<parent_kind>{_KIND_WORDS})s?\s+",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_paired_parent_of",
)
_REDESIGNATE_PAIRED_PARENT_AS_RE = compile_classifier_regex(
    r"\s+\(as\x20so\x20redesignated\)\s+as\s+",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_paired_parent_marker",
)
_REDESIGNATE_PAIRED_PARENT_DESTINATION_HEAD_RE = compile_classifier_regex(
    rf"^(?P<destination_kind>{_KIND_WORDS})s?\s+",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_paired_parent_destination_head",
)
_REDESIGNATE_PAIRED_PARENT_RESPECTIVELY_RE = compile_classifier_regex(
    r"\brespectively\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_paired_parent_respectively",
)
_REDESIGNATE_EACH_PARENT_HEAD_RE = compile_classifier_regex(
    rf"redesignating\s+(?P<child_kind>{_KIND_WORDS})s?\s+",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_each_parent_head",
)
_REDESIGNATE_EACH_PARENT_OF_RE = compile_classifier_regex(
    rf"\s+of\s+each\s+of\s+(?P<parent_kind>{_KIND_WORDS})s?\s+",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_each_parent_of",
)
_REDESIGNATE_EACH_PARENT_AS_RE = compile_classifier_regex(
    r"\s+as\s+",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_each_parent_as",
)


@dataclass(frozen=True, slots=True)
class _ExplicitRedesignateContext:
    """Typed singular parent scope and normalized operand text."""

    target: LegalAddress
    normalized_text: str


# "redesignating clauses (i) and (ii) and subclauses (I) and (II) as subclauses
# (I) and (II) and items (aa) and (bb), respectively" — a compound of two
# paired relabel groups whose source/destination kinds cycle within a single
# instruction (e.g. clauses→subclauses AND subclauses→items in parallel). The
# from-side and to-side are each a sequence of "<kind> <label-list>" groups,
# joined by ``and`` / ``,``. The parser zips the flattened (kind, label) tuples
# in source order. Source witness: PL 108-136 §1073.
_MULTI_KIND_GROUP = (
    rf"(?:{_KIND_WORDS})s?\s+"
    r"\((?:[0-9A-Za-z]+)\)(?:\s*(?:,\s*and\s+|,\s*|\s+and\s+)\([0-9A-Za-z]+\))+"
)
_REDESIGNATE_MULTI_KIND_PAIRS_RE = re.compile(
    rf"redesignating\s+(?P<from_groups>(?:{_MULTI_KIND_GROUP})(?:\s*(?:,\s*and\s+|,\s*|\s+and\s+){_MULTI_KIND_GROUP})+)\s+"
    r"as\s+"
    rf"(?P<to_groups>(?:{_MULTI_KIND_GROUP})(?:\s*(?:,\s*and\s+|,\s*|\s+and\s+){_MULTI_KIND_GROUP})+)\s*,?\s*respectively"
    + _STRUCTURAL_ACTION_TRAIL,
    re.IGNORECASE,
)
# Compound "redesignating X AND <other-action> Y" — the redesignate clause is
# lowerable on its own; the rest is held out. We cut at the connector that
# introduces a SECONDARY action (``and by inserting``, ``and by transferring``,
# ``and inserting``, ``and transferring``), keeping only the redesignate prefix
# so the recognizers can match. The dispatch emits a typed finding on the held-
# out portion (RULE_REDESIGNATE_COMPOUND_HELD_OUT) so it doesn't silently
# disappear (§1.8).
_REDESIGNATE_COMPOUND_CUT_RE = re.compile(
    r"\s+and\s+(?:by\s+)?(?:inserting|transferring|adding|striking|renumbering|designating|redesignating|amending)\b.*$",
    re.IGNORECASE,
)
# A source-owned vacate/reinsert compound.  The exact single-unit shape is
# intentionally narrower than the generic held-out detector: the typed payload
# must later prove that it starts with the vacated source label before an INSERT
# is admitted.
_REDESIGNATE_INSERT_COMPOUND_RE = compile_classifier_regex(
    rf"redesignating\s+(?P<src_kind>{_KIND_WORDS})\s+"
    rf"\((?P<src_label>[0-9A-Za-z]{{1,16}})\)\s+as\s+"
    rf"(?P<dst_kind>{_KIND_WORDS})\s+\((?P<dst_label>[0-9A-Za-z]{{1,16}})\)"
    rf"(?P<secondary>[ \t]+and[ \t]+(?:by[ \t]+inserting|inserting)[ \t]+"
    rf"(?P<where>after|before)[ \t]+(?P<anchor_kind>{_KIND_WORDS})[ \t]+"
    rf"\((?P<anchor_label>[0-9A-Za-z]{{1,16}})\)[ \t]+the[ \t]+following)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_insert_compound",
)
# An insert-first compound has the redesignation in a bounded parenthetical
# immediately after the typed "the following" anchor. This prefilter only locates
# the parenthetical; balanced scanning plus _redesignate_pairs owns the operands.
_INSERT_REDESIGNATE_PARENT_RE = compile_classifier_regex(
    r"\(\s*and\s+redesignating\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_redesignate_parenthetical",
)
# "redesignating section 311 as section 312" (and the plural pairs form
# ``redesignating sections 624 (...), 625 (...), and 626 (...) as sections 625,
# 626, and 627, respectively``) — section labels are BARE numerals, never
# parenthesised like the lower-rung kind labels. The optional ``(N U.S.C. M)``
# parenthetical carries govinfo's OLRC classification for each section but is
# NOT a redesignation operand. Source witnesses: PL 108-177 §302 "(A) by
# redesignating section 311 as section 312; and" / PL 109-58 §1 "(1) by
# redesignating section 514 (42 U.S.C. 13264) as section 515; and" / PL 114-328
# §1241(a)(2), which has 23 source/destination labels plus one shared lineage
# parenthetical. Includes the single-pair and multiple-pair forms (the latter
# zipped ``respectively``).
# Quantifiers bounded: ``[0-9]{1,5}`` covers real USC section numbers (max
# 5 digits); U.S.C. cite is bounded to 80 chars; each section list is capped at
# 32 labels (the largest source-witnessed list is 23) so the regex cannot run
# away on a malformed tail.
_SECTION_LABEL_NUM = r"\d{1,5}[A-Za-z]?"
# A source list may carry one shared citation after the final bare label, e.g.
# ``sections 432 and 433 (42 U.S.C. 11387, 11388)``. Keep the citation token
# bounded and require a complete comma-separated number list; a dangling comma
# or arbitrary parenthetical remains outside the section parser's proof.
_USC_CITE = (
    r"\([^)]{0,5}?\d{1,5}\s*U\.S\.C\.\s*"
    r"[0-9A-Za-z\u2013\-]{1,30}"
    r"(?:\s*,\s*[0-9A-Za-z\u2013\-]{1,30})*\)"
)
_REDESIGNATE_SECTION_RENUMBER_RE = re.compile(
    rf"redesignating\s+sections?\s+"
    rf"(?P<from_list>{_SECTION_LABEL_NUM}(?:\s+{_USC_CITE})?"
    rf"(?:\s*(?:,\s*and\s+|,\s*|\s+and\s+){_SECTION_LABEL_NUM}(?:\s+{_USC_CITE})?){{0,31}})"
    rf"\s+as\s+sections?\s+"
    rf"(?P<to_list>{_SECTION_LABEL_NUM}(?:\s*(?:,\s*and\s+|,\s*|\s+and\s+){_SECTION_LABEL_NUM}){{0,31}})"
    r"(?:,\s*respectively)?" + _STRUCTURAL_ACTION_TRAIL,
    re.IGNORECASE,
)
# "redesignating chapter 107 as chapter 106A" — chapter-level renumber. Bare
# numeral (with possible trailing letter for chapters-designated-as-letter
# subchapters), no parens. Source witness: PL 108-375 §1074.
_CHAPTER_LABEL_NUM = r"\d{1,4}[A-Za-z]?"
# Plural chapter redesignations carry a source-order list and an explicit
# ``respectively`` marker. Keep the list bounded; a malformed or unbounded
# chapter sequence stays on the typed residual lane instead of becoming an
# accidental cross-title sweep.
_REDESIGNATE_CHAPTER_LIST_RENUMBER_RE = re.compile(
    rf"redesignating\s+chapters?\s+"
    rf"(?P<from_list>{_CHAPTER_LABEL_NUM}(?:\s*(?:,\s*and\s+|,\s*|\s+and\s+){_CHAPTER_LABEL_NUM}){{1,8}})"
    rf"\s+as\s+chapters?\s+"
    rf"(?P<to_list>{_CHAPTER_LABEL_NUM}(?:\s*(?:,\s*and\s+|,\s*|\s+and\s+){_CHAPTER_LABEL_NUM}){{1,8}})"
    r"\s*,?\s*respectively"
    + _STRUCTURAL_ACTION_TRAIL,
    re.IGNORECASE,
)
_REDESIGNATE_CHAPTER_RENUMBER_RE = re.compile(
    rf"redesignating\s+chapters?\s+(?P<from_label>{_CHAPTER_LABEL_NUM})"
    rf"\s+as\s+chapters?\s+(?P<to_label>{_CHAPTER_LABEL_NUM})"
    + _STRUCTURAL_ACTION_TRAIL,
    re.IGNORECASE,
)
# "redesignating subchapter II as subchapter III" — a chapter-scoped
# subchapter renumber. Labels are bounded alphanumeric tokens (Roman numerals
# in the source witness, but some USC titles use lettered subchapter labels).
# The helper below owns the chapter-scope proof before constructing addresses.
_SUBCHAPTER_LABEL = r"[0-9A-Za-z]{1,20}"
_REDESIGNATE_SUBCHAPTER_RENUMBER_RE = compile_classifier_regex(
    rf"redesignating\s+subchapters?\s+(?P<from_label>{_SUBCHAPTER_LABEL})"
    rf"\s+as\s+subchapters?\s+(?P<to_label>{_SUBCHAPTER_LABEL})",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_subchapter_renumber",
)
# "redesignating such subsection as subsection (b)" — the source unit is named
# by ``such <kind>`` (the just-discussed unit in the preceding clause), so the
# from-address is the resolved target itself. The destination label may be
# parenthesised (``subsection (b)``) or bare (``section 2722``) for
# section-level destinations. Provenance modifiers ``as so redesignated`` /
# ``(as amended by this paragraph)`` are stripped via ``_strip_redesignate_modifiers``.
_KIND_WORDS_WITH_SECTION = "section|subsection|paragraph|subparagraph|clause|subclause"
_REDESIGNATE_SUCH_RENUMBER_RE = re.compile(
    rf"redesignating\s+such\s+(?P<src_kind>{_KIND_WORDS_WITH_SECTION})"
    r"(?:\s*\((?P<src_label>[0-9A-Za-z]+)\))?"
    r"(?:\s*\(as\s+amended\s+by[^)]*?\))?"
    r"(?:\s*\([^)]{0,100}?\))?"  # tolerate a trailing short parenthetical descriptor
    rf"\s+as\s+(?P<dst_kind>{_KIND_WORDS_WITH_SECTION})\s+"
    r"(?:\((?P<dst_label_p>[0-9A-Za-z]+)\)|(?P<dst_label_s>[0-9A-Za-z]+))"
    + _STRUCTURAL_ACTION_TRAIL,
    re.IGNORECASE,
)
# "inserting/adding after section (N) / paragraph (N) / subsection (N) the following[ new
# <kind>]: <block>" — splice the quoted block as a NEW node positioned after the
# named anchor unit. Section anchors appear when the resolved target is a chapter/
# subchapter/part container.
_INSERT_NODE_AFTER_RE = re.compile(
    rf"(?:inserting|adding)\s*,?\s+(?P<where>after|before)\s+(?P<kind>section|{_KIND_WORDS})\s+"
    r"(?:\((?P<label_p>[0-9A-Za-z]+)\)|(?P<label_s>[0-9A-Za-z]+))"
    r"(?:\s*\([0-9A-Za-z]+\))*"
    # A section anchor may be qualified by the title whose section ladder is
    # being amended (``after section 2890 of such title`` / ``of title 10``).
    # This is still only a surface route into the typed node/payload proof below;
    # the qualifier does not authorize a target or make a bare label legal.
    r"(?:\s+of\s+(?:such\s+)?title(?:\s+[0-9]{1,5})?)?"
    # Optional enacted qualifier in ONE of two drafting forms between the anchor
    # label and "the following":
    #   (a) comma-bounded: ", as redesignated and transferred by paragraph (N),"
    #       (the closing comma is mandatory so the connector comma in
    #       "(B), the following:" is not absorbed).
    #   (b) a single parenthesised group, possibly with one level of nested
    #       parens: " (as so redesignated and transferred under subsection (N))" /
    #       " (16 U.S.C. 2103a)" / " (as redesignated by subparagraph (N))" /
    #       " (as added by subsection (b))". Bounded to 200 chars to keep the
    #       tempered-greedy group cheap (AGENTS.md §2.4).
    r"(?:"
    r"\s*,\s+[^,]{1,160},"
    r"|"
    r"\s*\((?:[^()]|\([^)]*\)){0,200}\)"
    r")?"
    # Separator may be whitespace, comma, OR em dash (the em-dash form
    # "label (qualifier)—the following" appears in PL 114-94 §1411). The trailing
    # optional "(as so redesignated)" mark is the bare-non-parens form (PL 108-36
    # §508: "... (as so redesignated), the following:"); the paren-bounded form
    # above already covers it when the parens are present.
    # Some USLM publishers omit the words ``the following`` when the new
    # structural payload is the next quotedContent child (``... paragraph (8)
    # (as so redesignated)—“(9) ...”``).  The lookahead admits only that direct
    # quote form; the lowerer still requires the payload's leading label before
    # minting a node INSERT.
    r"[\s,\u2014]+(?:\(as\s+so\s+redesignated\)\s+)?"
    r"(?:the\s+following|(?=[\"“]))",
    re.IGNORECASE,
)
# ``inserting after section 713 a new section 714 consisting of`` is a bounded
# section-sibling placement family.  The ordinary node-anchor regex owns the
# ``the following`` spelling, but this chapeau uses the explicit created-section
# label and a typed payload block instead.  The source permits bounded
# parenthetical/comma qualifiers between the predecessor and created labels, so
# the surface route is split into two safe prefilters.  These prefilters never
# authorize the INSERT; the lowerer requires the ordered pair plus a
# chapter/subchapter/part host and one matching typed section child.
_INSERT_NODE_AFTER_CONSISTING_HEAD_RE = compile_classifier_regex(
    r"\binserting[ \t]{1,20}(?P<where>after|before)[ \t]{1,20}section[ \t]{1,20}"
    r"(?P<anchor>[0-9A-Za-z-‐‑‒–]{1,24})\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_node_after_consisting_head",
)
_INSERT_NODE_AFTER_CONSISTING_TAIL_RE = compile_classifier_regex(
    r"\ba[ \t]{1,20}new[ \t]{1,20}section[ \t]{1,20}"
    r"(?P<new>[0-9A-Za-z-‐‑‒–]{1,24})[ \t]{1,20}"
    r"consisting[ \t]{1,20}of\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_node_after_consisting_tail",
)
_INSERT_NODE_AFTER_CONSISTING_SEPARATOR_RE = compile_classifier_regex(
    r"(?:[ \t]{1,20}|[ \t]{0,4},[ \t]{0,4}[^,]{1,180},[ \t]{1,20})",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_node_after_consisting_separator",
)
# ``inserting after such subparagraph (X) the following`` carries a source-owned
# inherited anchor. The bounded prefilter keeps ``such`` visible; the lowerer
# still requires an exact parent host and a typed payload child before emitting
# replay authority.
_INSERT_NODE_AFTER_SUCH_RE = compile_classifier_regex(
    rf"\binserting[ \t]{{1,20}}after[ \t]{{1,20}}such[ \t]{{1,20}}"
    rf"(?P<kind>{_KIND_WORDS})[ \t]{{1,20}}\((?P<label>[0-9A-Za-z]{{1,20}})\)"
    r"[ \t]{1,20}(?:following|the[ \t]{1,20}following)\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_node_after_such",
)
# Source-order sibling splice: ``before subsection (b), as redesignated by
# paragraph (2), by inserting the following``.  This is deliberately a separate
# recognizer from ``_INSERT_NODE_AFTER_RE``: the latter owns the ordinary
# ``inserting before ... the following`` order, while these bounded prefilters
# route the inverted order into the typed anchor/payload proof below.  The
# qualifier and tail are separate predicates so no optional group contains a
# second variable-width matcher (the classifier safety gate rejects that shape).
_INSERT_NODE_BEFORE_PREFIX_HEAD_RE = compile_classifier_regex(
    rf"\bbefore[ \t]{{1,20}}(?P<kind>{_KIND_WORDS})[ \t]{{1,20}}"
    r"(?:\((?P<label_p>[0-9A-Za-z]{1,20})\)|(?P<label_s>[0-9A-Za-z]{1,20}))",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_node_before_prefix_head",
)
_INSERT_NODE_BEFORE_PREFIX_TAIL_RE = compile_classifier_regex(
    r"\bby[ \t]{1,20}inserting[ \t]{1,20}"
    r"(?:following|the[ \t]{1,20}following)\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_node_before_prefix_tail",
)
_INSERT_NODE_BEFORE_PREFIX_QUALIFIER_RE = compile_classifier_regex(
    r"[ \t]{0,20},[ \t]{0,20}as[ \t]{1,20}[^,]{1,160},[ \t]{0,20}",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_node_before_prefix_qualifier",
)


def _insert_node_before_prefix_match(raw_prefix: str) -> re.Match[str] | None:
    """Return the source-order anchor head only for the bounded prefix family."""
    head = _INSERT_NODE_BEFORE_PREFIX_HEAD_RE.search(raw_prefix)
    if head is None:
        return None
    tail = _INSERT_NODE_BEFORE_PREFIX_TAIL_RE.search(raw_prefix, head.end())
    if tail is None or tail.start() - head.end() > 240:
        return None
    between = raw_prefix[head.end() : tail.start()]
    if between.strip(" \t,"):
        if _INSERT_NODE_BEFORE_PREFIX_QUALIFIER_RE.fullmatch(between) is None:
            return None
    return head
# ``inserting after the heading the following new subsection`` is a section-body
# splice, not a phrase-level insert: the heading lives outside the statutory text
# surface and the typed quotedContent payload carries the new subsection node.
# Keep the recognizer exact so editorial forms such as "heading of part IV" do not
# acquire replay authority through this legal-section family.
_INSERT_AFTER_SECTION_HEADING_RE = compile_classifier_regex(
    r"\binserting\s+after\s+the\s+heading\s+the\s+following\s+new\s+subsection\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_after_section_heading",
)
# A statutory container heading can place a new section.  The captured container
# kind/label is checked against the typed target address before an INSERT is
# emitted; the quoted payload's explicit section catchline owns the new section
# identity.  Do not match the broader editorial "heading of part" wording.
_INSERT_AFTER_CONTAINER_HEADING_RE = compile_classifier_regex(
    r"\binserting\s+after\s+the\s+heading\s+for\s+"
    r"(?P<kind>subchapter|subpart|chapter|part)\s+(?P<label>[0-9A-Za-z]{1,20})\s+"
    r"the\s+following\s+new\s+section\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.insert_after_container_heading",
)
# Whole-container placement anchors outside the section/sub-unit ladder. This
# classifier is observation-only: the lowerer routes the recognized subchapter /
# subpart shape to a typed residual and never turns the surface match into a
# replay operation. Source witnesses: PL 116-283 §§1841(a)(1)(B), 8215(c)(2).
_STRUCTURAL_CONTAINER_INSERT_RE = compile_classifier_regex(
    r"\binserting\s(?:after|before)\s(?:the\s)?"
    r"(?P<kind>subchapter|subpart)\s(?P<label>[0-9A-Za-z]{1,20})\b",
    re.IGNORECASE,
    classifier_id="us_amendatory_structural_container_insert",
)
# "inserting the following new subsections (a) through (e)" names a child
# range but no anchor (source witness: PL 116-283 §1055(b)(1)(B)). The classifier
# is observation-only; add-at-end routes the matched source to a typed residual.
_UNANCHORED_SUBSECTION_RANGE_INSERT_RE = compile_classifier_regex(
    r"\binserting\s{1,20}(?:the )?following\s{1,20}new\s{1,20}"
    r"subsections?\s{1,20}\([0-9A-Za-z]{1,20}\)\s{1,20}through\s{1,20}"
    r"\([0-9A-Za-z]{1,20}\)",
    re.IGNORECASE,
    classifier_id="us_amendatory_unanchored_subsection_range_insert",
)
# "inserting after paragraph (1) of subsection (a) of section 4501 ... the
# following new section" carries a nested placement anchor that is distinct
# from the section created by the payload (source witness: PL 116-283 §1856(d)).
# The captures are still only a surface recognizer; the lowerer admits replay
# authority only after the typed target and payload checks below succeed.
_NESTED_SECTION_INSERT_RE = compile_classifier_regex(
    r"\binserting[ \t]{1,20}(?P<where>after|before)[ \t]{1,20}"
    r"(?:the )?paragraph[ \t]{1,20}"
    r"\((?P<paragraph>[0-9A-Za-z]{1,20})\)[ \t]{1,20}of[ \t]{1,20}"
    r"(?:the )?subsection[ \t]{1,20}"
    r"\((?P<subsection>[0-9A-Za-z]{1,20})\)[ \t]{1,20}of[ \t]{1,20}"
    r"(?:the )?section[ \t]{1,20}(?P<section>[0-9A-Za-z]{1,20})\b"
    # A bounded comma-bounded qualifier occurs in enacted forms such as
    # "section 4501, as transferred and redesignated by subsection (c), the
    # following". The alternation keeps the qualifier branch out of a nested
    # optional repeat, while the 240-character bound keeps malformed source
    # inputs cheap to reject.
    r"(?:[ \t]{1,20}the[ \t]{1,20}following\b|"
    r"[ \t]{1,20}of[ \t]{1,20}title[ \t]{1,20}[0-9]{1,5}[ \t]{1,20}the[ \t]{1,20}following\b|"
    r",[^:]{1,240},[ \t]{1,20}the[ \t]{1,20}following\b|"
    r"[ \t]{1,20}of[ \t]{1,20}title[ \t]{1,20}[0-9]{1,5},[^:]{1,240},"
    r"[ \t]{1,20}the[ \t]{1,20}following\b)",
    re.IGNORECASE,
    classifier_id="us_amendatory_nested_anchor_section_insert",
)
# "by striking subsections (a), (c), (f), and (g)" — a multi-unit STRUCTURAL strike
# (each named sub-unit is removed). The plural kind word ("subsections") + a 2+
# member list distinguishes it from the single ``by striking subsection (X)`` form
# and from a quoted-phrase strike (which carries a <quotedText>, never reaching the
# structural branch). Each member lowers to one REPEAL of the named node.
_STRIKE_UNIT_LIST_RE = re.compile(
    rf"by\s+striking\s+(?P<kind>{_KIND_WORDS})s\s+(?P<labels>{_LABEL_LIST})" + _STRUCTURAL_ACTION_TRAIL,
    re.IGNORECASE | re.UNICODE,
)
# A typed scanner handles the witnessed mixed-granularity list
# ``paragraphs (3), (6)(E), (9), (10), and (13)``. The head is only a routing
# prefilter; operand separators, nested labels, terminal suffix, and ladder
# descent are owned by ``_strike_structural_unit_nested_list`` below.
_STRIKE_UNIT_NESTED_LIST_HEAD_RE = compile_classifier_regex(
    rf"by\s+striking\s+(?P<kind>{_KIND_WORDS})s\s+",
    re.IGNORECASE | re.UNICODE,
    classifier_id="us.amendatory.strike_structural_nested_list_head",
)
# ``by striking paragraph (4) of subsection (a)`` / ``by striking clauses (i)
# and (ii) of paragraph (1)(B)`` — a structural strike whose child operand(s)
# are scoped by one explicit parent chain. The child noun must agree with the
# operand cardinality (singular for one child, plural for a list). The parent
# kind is deliberately singular and the chain is bounded: plural parents /
# cross-products and trailing descriptive parentheticals stay residual rather
# than being assigned to one guessed container.
_STRIKE_UNIT_EXPLICIT_PARENT_HEAD_RE = compile_classifier_regex(
    rf"by\s+striking\s+(?P<child_kind>{_KIND_WORDS})(?P<child_plural>s?)\s+",
    re.IGNORECASE | re.UNICODE,
    classifier_id="us.amendatory.strike_structural_explicit_parent_head",
)
_STRIKE_UNIT_EXPLICIT_PARENT_OF_RE = compile_classifier_regex(
    rf"\s+of\s+(?P<parent_kind>{_KIND_WORDS})\s+",
    re.IGNORECASE | re.UNICODE,
    classifier_id="us.amendatory.strike_structural_explicit_parent_of",
)
# "striking subparagraph (I) and inserting the following new subparagraphs (I) and
# (J): <block>" — a structural NODE-RESTRUCTURE: a named sub-unit is struck and one
# OR MORE new sub-units are spliced in its place. This is NOT a whole-node REPLACE of
# the resolved address (which would substitute the WHOLE enclosing node with just the
# new block, dropping its siblings) and NOT a flat phrase swap. We cannot faithfully
# represent the node-level restructure as a single op, so we hold it out as a typed
# residual (the same discipline as the ``inserting after … the following`` compound).
_STRIKE_UNIT_INSERT_NODE_RE = re.compile(
    rf"striking\s+(?P<kind>{_KIND_WORDS})\s+\((?P<label>[0-9A-Za-z]+)\)"
    r"(?:\s*\([0-9A-Za-z]+\))*\s+and\s+inserting\s+the\s+following"
    rf"(?:\s+new)?\s+(?:{_KIND_WORDS})s?\b",
    re.IGNORECASE,
)
# A narrow typed compound lane for the three witnessed forms where a structural
# sibling insertion is accompanied by one exact child-level edit.  The scanner
# below is the single source-language recognizer: it proves the target ladder,
# quoted operands, and direct typed payload children before minting ops.
@dataclass(frozen=True, slots=True)
class _StructuralCompoundAnchor:
    """One source-owned insertion anchor and its typed payload family."""

    chain: tuple[tuple[str, str], ...]
    payload_kind: str
    prefix_end: int


@dataclass(frozen=True, slots=True)
class _StructuralCompoundStrike:
    """One parsed child strike in source order."""

    chain: tuple[tuple[str, str], ...]
    old: str | None
    period: bool


@dataclass(frozen=True, slots=True)
class _StructuralCompoundRedesignate:
    """One parsed child redesignation in source order."""

    source_chain: tuple[tuple[str, str], ...]
    destination_chain: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class _StructuralStrikeInsertCompound:
    """Typed members of one narrow strike/insert structural compound."""

    patches: tuple[tuple[LegalAddress, TextPatchSpec], ...]
    renumber_pairs: tuple[tuple[LegalAddress, LegalAddress], ...]
    anchor: LegalAddress
    target: LegalAddress
    payload: IRNode
    payload_kind: str


def _structural_compound_skip_space(text: str, cursor: int) -> int:
    while cursor < len(text) and text[cursor].isspace():
        cursor += 1
    return cursor


def _structural_compound_word_at(
    text: str,
    cursor: int,
    word: str,
) -> int | None:
    """Consume one case-insensitive grammar word at ``cursor``."""

    start = _structural_compound_skip_space(text, cursor)
    end = start + len(word)
    if text[start:end].casefold() != word.casefold():
        return None
    if end < len(text) and text[end].isalnum():
        return None
    return end


def _structural_compound_words(
    text: str,
    cursor: int,
    words: tuple[str, ...],
) -> int | None:
    for word in words:
        next_cursor = _structural_compound_word_at(text, cursor, word)
        if next_cursor is None:
            return None
        cursor = next_cursor
    return cursor


def _structural_compound_plural_kind_at(
    text: str,
    cursor: int,
    kind: str,
) -> int | None:
    """Consume a singular/plural structural kind (``subclause(s)``)."""

    start = _structural_compound_skip_space(text, cursor)
    end = start + len(kind)
    if text[start:end].casefold() != kind.casefold():
        return None
    if end < len(text) and text[end].casefold() == "s":
        end += 1
    if end < len(text) and text[end].isalnum():
        return None
    return end


def _structural_compound_next_word(
    text: str,
    word: str,
    cursor: int,
) -> int | None:
    """Find the next whole grammar word without rescanning through regex variants."""

    folded = text.casefold()
    needle = word.casefold()
    while True:
        position = folded.find(needle, cursor)
        if position < 0:
            return None
        before_ok = position == 0 or not folded[position - 1].isalnum()
        end = position + len(needle)
        after_ok = end == len(folded) or not folded[end].isalnum()
        if before_ok and after_ok:
            return position
        cursor = position + 1


def _structural_compound_reference_at(
    text: str,
    cursor: int,
) -> tuple[tuple[tuple[str, str], ...], int] | None:
    """Parse ``subparagraph (D)`` / ``clause (ii)(II)`` as one typed ladder."""

    start = _structural_compound_skip_space(text, cursor)
    for kind in ("subparagraph", "subclause", "clause"):
        kind_end = _structural_compound_word_at(text, start, kind)
        if kind_end is None:
            continue
        cursor = _structural_compound_skip_space(text, kind_end)
        labels: list[str] = []
        while cursor < len(text) and text[cursor] == "(":
            close = text.find(")", cursor + 1)
            if close < 0:
                return None
            label = text[cursor + 1 : close]
            if not label or any(
                not (character.isascii() and character.isalnum())
                for character in label
            ):
                return None
            labels.append(label)
            cursor = _structural_compound_skip_space(text, close + 1)
        if not labels:
            return None
        first_level = _USC_LEVELS.index(kind)
        if first_level + len(labels) > len(_USC_LEVELS):
            return None
        chain = tuple(
            (_USC_LEVELS[first_level + offset], label)
            for offset, label in enumerate(labels)
        )
        return chain, cursor
    return None


def _structural_compound_anchor(raw_text: str) -> _StructuralCompoundAnchor | None:
    """Parse the one source anchor before the typed quoted-content payload."""

    cursor = 0
    while True:
        candidates = tuple(
            (position, word)
            for word in ("inserting", "adding")
            if (position := _structural_compound_next_word(raw_text, word, cursor))
            is not None
        )
        if not candidates:
            return None
        action_start, action_word = min(candidates)
        action_end = _structural_compound_word_at(raw_text, action_start, action_word)
        if action_end is None:
            return None
        after_end = _structural_compound_words(raw_text, action_end, ("after",))
        reference = (
            _structural_compound_reference_at(raw_text, after_end)
            if after_end is not None
            else None
        )
        if reference is not None:
            chain, reference_end = reference
            marker_end = _structural_compound_words(
                raw_text,
                reference_end,
                ("the", "following", "new"),
            )
            if marker_end is not None:
                for payload_kind in ("subparagraph", "subclause"):
                    payload_end = _structural_compound_plural_kind_at(
                        raw_text,
                        marker_end,
                        payload_kind,
                    )
                    if payload_end is None:
                        continue
                    if payload_end == len(raw_text) or not raw_text[
                        payload_end
                    ].isalnum():
                        return _StructuralCompoundAnchor(
                            chain=chain,
                            payload_kind=payload_kind,
                            prefix_end=action_start,
                        )
        cursor = action_end


def _structural_compound_strike_at(
    text: str,
    cursor: int,
) -> tuple[_StructuralCompoundStrike, int] | None:
    action_end = _structural_compound_word_at(text, cursor, "striking")
    if action_end is None:
        return None
    cursor = _structural_compound_skip_space(text, action_end)
    old: str | None
    period = False
    if cursor < len(text) and text[cursor] in {'"', "“"}:
        opening = text[cursor]
        closing = '"' if opening == '"' else "”"
        close = text.find(closing, cursor + 1)
        if close < 0:
            return None
        old = text[cursor + 1 : close]
        phrase_end = _structural_compound_words(
            text,
            close + 1,
            ("at", "the", "end", "of"),
        )
        if phrase_end is None:
            return None
        cursor = phrase_end
    else:
        old = None
        period = True
        phrase_end = _structural_compound_words(
            text,
            cursor,
            ("the", "period", "at", "the", "end", "of"),
        )
        if phrase_end is None:
            return None
        cursor = phrase_end
    reference = _structural_compound_reference_at(text, cursor)
    if reference is None:
        return None
    chain, reference_end = reference
    return _StructuralCompoundStrike(chain=chain, old=old, period=period), reference_end


def _structural_compound_redesignate_at(
    text: str,
    cursor: int,
) -> tuple[_StructuralCompoundRedesignate, int] | None:
    action_end = _structural_compound_word_at(text, cursor, "redesignating")
    if action_end is None:
        return None
    source = _structural_compound_reference_at(text, action_end)
    if source is None:
        return None
    source_chain, source_end = source
    as_end = _structural_compound_words(text, source_end, ("as",))
    if as_end is None:
        return None
    destination = _structural_compound_reference_at(text, as_end)
    if destination is None:
        return None
    destination_chain, destination_end = destination
    return (
        _StructuralCompoundRedesignate(
            source_chain=source_chain,
            destination_chain=destination_chain,
        ),
        destination_end,
    )


def _structural_compound_actions(
    prefix: str,
) -> tuple[_StructuralCompoundStrike | _StructuralCompoundRedesignate, ...] | None:
    """Scan one compound prefix once, preserving each typed action in source order."""

    cursor = 0
    parsed: list[_StructuralCompoundStrike | _StructuralCompoundRedesignate] = []
    while True:
        candidates = tuple(
            position
            for word in ("striking", "redesignating")
            if (position := _structural_compound_next_word(prefix, word, cursor))
            is not None
        )
        if not candidates:
            break
        position = min(candidates)
        if (
            _structural_compound_next_word(prefix, "striking", position)
            == position
        ):
            parsed_strike = _structural_compound_strike_at(prefix, position)
            if parsed_strike is None:
                return None
            action, cursor = parsed_strike
        else:
            parsed_redesignate = _structural_compound_redesignate_at(prefix, position)
            if parsed_redesignate is None:
                return None
            action, cursor = parsed_redesignate
        parsed.append(action)
    return tuple(parsed)


def _structural_compound_address(
    base: LegalAddress,
    chain: tuple[tuple[str, str], ...],
) -> LegalAddress | None:
    """Attach a source-named child chain to the resolved typed host."""

    if not chain or not base.path:
        return None
    first_kind, first_label = chain[0]
    first_level = _USC_LEVELS.index(first_kind)
    base_kind = base.leaf_kind()
    base_level = _USC_LEVELS.index(base_kind) if base_kind in _USC_LEVELS else -1
    if base_level > first_level:
        return None
    if base_level == first_level:
        if base.leaf_label().casefold() != first_label.casefold():
            return None
        suffix = chain[1:]
        prefix = base.path
    else:
        suffix = chain
        prefix = base.path
    for offset, (kind, _label) in enumerate(suffix, start=(1 if base_level == first_level else 0)):
        expected_level = first_level + offset
        if expected_level >= len(_USC_LEVELS) or kind != _USC_LEVELS[expected_level]:
            return None
    return LegalAddress(path=(*prefix, *suffix))


def _parse_structural_strike_insert_compound(
    *,
    raw_text: str,
    quoted: list[str],
    actions: list[str],
    payload_node: IRNode | None,
    source_unit: ET.Element | None,
    address: LegalAddress,
) -> _StructuralStrikeInsertCompound | None:
    """Prove the narrow structural compound before it receives replay authority.

    The parser is deliberately limited to the witnessed subparagraph/subclause
    family.  Paragraph-level compounds (including the existing negative fixture)
    remain typed residuals until they have the same exact child-boundary proof.
    """

    if payload_node is None or not payload_node.text or source_unit is None:
        return None
    anchor_witness = _structural_compound_anchor(raw_text)
    if anchor_witness is None:
        return None
    payload_kind = anchor_witness.payload_kind
    anchor = _structural_compound_address(address, anchor_witness.chain)
    if anchor is None or anchor.leaf_kind() not in _USC_LEVELS:
        return None
    prefix = raw_text[: anchor_witness.prefix_end]
    parsed_actions = _structural_compound_actions(prefix)
    if parsed_actions is None:
        return None
    strikes = tuple(
        action
        for action in parsed_actions
        if isinstance(action, _StructuralCompoundStrike)
    )
    redesignates = tuple(
        action
        for action in parsed_actions
        if isinstance(action, _StructuralCompoundRedesignate)
    )
    if len(strikes) != actions.count("delete"):
        return None
    insert_count = actions.count("insert")
    # The structural splice owns one insert action.  A period strike may also
    # carry a second, typed insert action for the replacement punctuation (as in
    # ``striking the period ... and inserting \"; and\"``); no other compound
    # may smuggle an additional insertion through this lane.
    period_strikes = tuple(strike for strike in strikes if strike.period)
    quoted_strikes = tuple(strike for strike in strikes if not strike.period)
    if insert_count not in {1, 2} or (insert_count == 2 and not period_strikes):
        return None
    if len(redesignates) != actions.count("redesignate"):
        return None
    if len(redesignates) > 1:
        return None
    if len(quoted) != (2 if period_strikes else 1):
        return None
    if period_strikes and len(period_strikes) != 1:
        return None
    if not period_strikes and len(quoted_strikes) != 1:
        return None

    payload_members = _quoted_content_structural_members_for_kind(
        source_unit,
        kind=payload_kind,
    )
    if payload_members is None or len(payload_members) != len(payload_node.children):
        return None
    payload_labels: list[str] = []
    for child, member in zip(payload_node.children, payload_members, strict=True):
        child_kind = str(child.attrs.get("source_kind", child.kind.value)).casefold()
        member_label = member.label or ""
        if (
            child_kind != payload_kind
            or not child.label
            or child.label.casefold() != member_label.casefold()
            or not member_label
        ):
            return None
        payload_labels.append(member_label)
    if len(set(label.casefold() for label in payload_labels)) != len(payload_labels):
        return None
    if any(
        label.casefold() == anchor.leaf_label().casefold()
        for label in payload_labels
    ):
        return None

    anchor_parent = anchor.parent()
    if anchor_parent is None:
        return None
    patches: list[tuple[LegalAddress, TextPatchSpec]] = []
    for strike in strikes:
        target = _structural_compound_address(
            address,
            strike.chain,
        )
        if target is None or target.parent() != anchor_parent:
            return None
        if strike.period:
            patches.append(
                (
                    target,
                    TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=TextSelector(
                            match_text=".",
                            occurrence=0,
                            occurrence_mode="Last",
                        ),
                        replacement=quoted[1],
                    ),
                )
            )
        else:
            if not quoted or (strike.old or "").strip() != quoted[0].strip():
                return None
            patches.append(
                (
                    target,
                    TextPatchSpec(
                        kind=TextPatchKindEnum.DELETE,
                        selector=TextSelector(match_text=quoted[0]),
                    ),
                )
            )
    if not patches:
        return None

    renumber_pairs: list[tuple[LegalAddress, LegalAddress]] = []
    if redesignates:
        redesignate = redesignates[0]
        source = _structural_compound_address(
            address,
            redesignate.source_chain,
        )
        destination = _structural_compound_address(
            address,
            redesignate.destination_chain,
        )
        if source is None or destination is None:
            return None
        if (
            source == destination
            or source.parent() != anchor_parent
            or destination.parent() != anchor_parent
            or source.leaf_kind() != payload_kind
            or destination.leaf_kind() != payload_kind
        ):
            return None
        renumber_pairs.append((source, destination))

    target = LegalAddress(
        path=(*anchor_parent.path, (payload_kind, payload_labels[0]))
    )
    return _StructuralStrikeInsertCompound(
        patches=tuple(patches),
        renumber_pairs=tuple(renumber_pairs),
        anchor=anchor,
        target=target,
        payload=payload_node,
        payload_kind=payload_kind,
    )
# "striking paragraph (3) and inserting the following: '(3) ...'" — a single named
# structural sub-unit is removed and one new unit spliced in its place.  The new unit
# is not separately named in the prose (it is the quotedContent payload), so this is
# a whole-node REPLACE of the struck sub-unit, not of the enclosing section/subsection
# and not a flat phrase swap.
_STRIKE_INSERT_UNIT_RE = re.compile(
    rf"striking\s+(?P<kind>{_KIND_WORDS})\s+\((?P<label>[0-9A-Za-z]+)\)"
    # A nested operand such as ``paragraph (2)(A)`` owns the complete target
    # chain.  Capture the additional labels instead of silently dropping them
    # and replacing the parent paragraph.
    r"(?P<nested_labels>(?:\s*\([0-9A-Za-z]+\))*)"
    # A redesignation qualifier can sit between the struck label and the
    # compound connector (``paragraph (6) (as so redesignated) and inserting``).
    # It is lineage context, not a second address segment; admit this exact
    # witnessed phrase so the typed structural target remains paragraph (6).
    r"(?:\s*\(as\s+so\s+redesignated\))*"
    r"\s+and\s+inserting\s+the\s+following"
    # Block the compound "inserting the following new subparagraph(s) ..." form that
    # the rule above holds out as a node-restructure.
    rf"(?!\s+new\s+(?:{_KIND_WORDS})s?\b)",
    re.IGNORECASE,
)
# "by striking paragraphs (1) through (6)" — a contiguous structural-unit RANGE
# strike (each label in [lo..hi] lowers to one REPEAL). Only NUMERIC ranges
# (``1`` through ``6``) and SINGLE-LETTER alpha ranges (``i`` through ``k``) are
# enumerable from arithmetic alone; multi-char roman-numeral ranges (``i``
# through ``iv``) are not, and are left for a more specific finding rather than
# guessed. The parser also admits the separately witnessed historical ``though``
# connector typo; dispatch attaches ``RULE_STRIKE_UNIT_RANGE_THOUGH`` to those
# candidates and emits a strict-rejectable finding.
_STRIKE_UNIT_RANGE_RE = re.compile(
    rf"by\s+striking\s+(?P<kind>{_KIND_WORDS})s\s+"
    r"\((?P<lo>[0-9A-Za-z]+)\)\s+(?:through|though)\s+\((?P<hi>[0-9A-Za-z]+)\)"
    + _STRUCTURAL_ACTION_TRAIL,
    re.IGNORECASE | re.UNICODE,
)
# A mixed range/list structural strike such as ``subsections (d) through (h)
# and subsection (j)``.  This head is only a surface router; the typed parser
# below owns separator, range, suffix, and duplicate-label validation.
_STRIKE_UNIT_MIXED_RANGE_LIST_HEAD_RE = compile_classifier_regex(
    rf"by\s+striking\s+(?P<kind>{_KIND_WORDS})s?\s+",
    re.IGNORECASE | re.UNICODE,
    classifier_id="us.amendatory.strike_structural_mixed_range_list_head",
)
_STRIKE_INSERT_UNIT_RANGE_RE = compile_classifier_regex(
    rf"by[ \t]{{1,20}}striking[ \t]{{1,20}}(?P<kind>{_KIND_WORDS})s[ \t]{{1,20}}"
    r"\((?P<lo>[0-9A-Za-z]{1,20})\)[ \t]{1,20}through[ \t]{1,20}"
    r"\((?P<hi>[0-9A-Za-z]{1,20})\)[ \t]{1,20}and[ \t]{1,20}inserting[ \t]{1,20}"
    r"the[ \t]{1,20}following\b"
    # PL 114-94 §1112(a)(2) omits the optional ``new subsections`` noun and
    # writes ``inserting the following:``.  Keep that transport variant in the
    # same typed range family; the quotedContent child kinds below still prove
    # the payload boundary and prevent a whole-section replacement.
    r"(?>(?:[ \t]{1,20}new[ \t]{1,20}(?P<payload_kind>"
    rf"{_KIND_WORDS})s?))?",
    re.IGNORECASE | re.UNICODE,
    classifier_id="us.amendatory.strike_insert_structural_unit_range",
)
_STRIKE_INSERT_UNIT_LIST_RE = compile_classifier_regex(
    rf"by[ \t]{{1,20}}striking[ \t]{{1,20}}(?P<kind>{_KIND_WORDS})s[ \t]{{1,20}}"
    r"(?P<labels>(?:(?!\band inserting\b)[^.;\n]){1,240})"
    r"[ \t]{1,20}and[ \t]{1,20}inserting[ \t]{1,20}"
    r"the[ \t]{1,20}following\b"
    # PL 114-94 §1109(b)(1) omits the optional ``new subsections`` noun and
    # writes ``inserting the following:``. Keep that transport variant in
    # the same typed list family; the quotedContent child kinds below still
    # prove the payload boundary and prevent a whole-section replacement.
    r"(?>(?:[ \t]{1,20}new[ \t]{1,20}(?P<payload_kind>"
    rf"{_KIND_WORDS})s?))?",
    re.IGNORECASE | re.UNICODE,
    classifier_id="us.amendatory.strike_insert_structural_unit_list",
)
_STRIKE_UNIT_RANGE_THOUGH_RE = compile_classifier_regex(
    rf"by\s+striking\s+(?:{_KIND_WORDS})s\s+"
    r"\([0-9A-Za-z]+\)\s+though\s+\([0-9A-Za-z]+\)",
    re.IGNORECASE | re.UNICODE,
    classifier_id="us.amendatory.strike_structural_range_through_typo",
)
# Compound "striking X AND <other-action> Y" — the strike clause is lowerable on
# its own; the trailing secondary action (insert/redesignate/renumber/transfer/
# etc.) is held out as a typed finding so the held-out portion stays visible
# (§1.8 — no unsupported lane disappears). The cut only fires when the secondary
# verb is a *different* action family from ``strike``, so a genuine list strike
# (``striking paragraphs (a) and (b)``) is NOT cut — ``strike`` is excluded from
# the secondary-verb alternation. ``substituting`` is also recognized as an
# insert-family secondary action (``substitute X for Y``).
_STRIKE_COMPOUND_CUT_RE = re.compile(
    r"\s+and\s+(?:by\s+)?(?:inserting|transferring|adding|renumbering|designating|redesignating|amending|substituting)\b.*$",
    re.IGNORECASE,
)
_STRIKE_REDESIGNATE_TAIL_RE = re.compile(
    r"\s+and\s+(?:by\s+)?redesignating\b",
    re.IGNORECASE,
)
# Reverse-order compound: the source first proves a typed redesignation and
# then scopes a strike/insert phrase to the destination via ``in that
# subsection`` (or the corresponding structural kind). This is only a routing
# predicate; `_redesignate_strike_insert_compound` still requires the canonical
# redesignation parser, the typed action sequence, and exactly two quoted
# operands before emitting replay operations.
_REDESIGNATE_STRIKE_INSERT_COMPOUND_RE = compile_classifier_regex(
    rf"\bredesignating[ \t]{{1,20}}(?:{_KIND_WORDS})[ \t]{{1,20}}"
    r"\([0-9A-Za-z]{1,20}\)[ \t]{1,20}as[ \t]{1,20}"
    rf"(?:{_KIND_WORDS})[ \t]{{1,20}}\([0-9A-Za-z]{{1,20}}\)[ \t]{{0,20}},?"
    rf"[ \t]{{1,20}}and[ \t]{{0,20}},?[ \t]{{1,20}}in[ \t]{{1,20}}"
    rf"(?:that|such)[ \t]{{1,20}}(?P<context_kind>{_KIND_WORDS})"
    r"[ \t]{0,20},?[ \t]{0,20}by[ \t]{1,20}"
    r"striking\b",
    re.IGNORECASE | re.UNICODE,
    classifier_id="us.amendatory.redesignate_strike_insert_compound",
)


@dataclass(frozen=True, slots=True)
class _StrikeRedesignateTail:
    """Typed proof for a compound strike followed by a redesignation."""

    pairs: tuple[tuple[LegalAddress, LegalAddress], ...]
    witness_rule_id: str


@dataclass(frozen=True, slots=True)
class _RedesignateStrikeInsertCompound:
    """Typed proof for a redesignation followed by a destination text patch."""

    source: LegalAddress
    destination: LegalAddress
    old: str
    new: str


def _redesignate_strike_insert_compound(
    raw_text: str,
    *,
    actions: list[str],
    quoted: list[str],
    address: LegalAddress,
) -> _RedesignateStrikeInsertCompound | None:
    """Admit the narrow reverse compound only after all typed lanes agree.

    The connector regex only routes the source shape. Replay authority comes
    from the action carriers, the canonical single-pair redesignation parser,
    and the two typed ``quotedText`` operands. The ``in that <kind>`` witness
    must name the same structural level as the proven destination; otherwise a
    generic strike/insert phrase patch remains on its ordinary target lane.
    """

    normalized_actions = tuple(action.casefold() for action in actions)
    if normalized_actions and normalized_actions[0] == "amend":
        # A flat USLM instruction may carry the enclosing ``is amended``
        # chapeau on the same element; nested source units (including the real
        # §871 witness) carry only the operative child actions. Treat that one
        # leading transport marker as context, never as a redesignation proof.
        normalized_actions = normalized_actions[1:]
    if (
        len(normalized_actions) != 3
        or normalized_actions[0] != "redesignate"
        or normalized_actions[1] not in {"delete", "strike"}
        or normalized_actions[2] != "insert"
    ):
        return None
    if len(quoted) != 2:
        return None
    match = _REDESIGNATE_STRIKE_INSERT_COMPOUND_RE.search(raw_text)
    if match is None:
        return None
    pair = _redesignate_destination(raw_text, address)
    if pair is None:
        return None
    source, destination = pair
    if (
        not source.path
        or not destination.path
        or source.parent() != destination.parent()
        or source.leaf_kind() != destination.leaf_kind()
        or match.group("context_kind").casefold() != destination.leaf_kind()
    ):
        return None
    return _RedesignateStrikeInsertCompound(
        source=source,
        destination=destination,
        old=quoted[0],
        new=quoted[1],
    )


def _extract_strike_redesignate_tail(raw_text: str) -> str | None:
    """Return the secondary redesignation clause of a strike compound, if any."""
    match = _STRIKE_REDESIGNATE_TAIL_RE.search(raw_text)
    if match is None:
        return None
    return raw_text[match.start() :].strip()


def _parse_strike_redesignate_tail(
    raw_text: str, target: LegalAddress
) -> _StrikeRedesignateTail | None:
    """Parse a compound redesignation through the canonical redesignate parsers.

    The strike/secondary boundary is only a routing prefilter.  Replay authority
    comes from the existing typed destination/range/list recognizers, all of
    which must prove explicit source/destination labels under the same target.
    """
    tail = _extract_strike_redesignate_tail(raw_text)
    if tail is None:
        return None
    destination = _redesignate_destination(tail, target)
    if destination is not None:
        return _StrikeRedesignateTail(
            pairs=(destination,), witness_rule_id=RULE_REDESIGNATE
        )
    range_pairs = _redesignate_range(tail, target)
    if range_pairs is not None:
        has_roman = all(
            _roman_to_int(pair[0].path[-1][1]) is not None for pair in range_pairs
        )
        cross_kind = any(
            pair[0].path[-1][0] != pair[1].path[-1][0]
            for pair in range_pairs
        )
        has_connector_comma = _redesignate_range_has_connector_comma(tail)
        rule_id = (
            RULE_REDESIGNATE_RANGE_COMMA
            if has_connector_comma
            else RULE_REDESIGNATE_RANGE_ROMAN
            if has_roman
            else RULE_REDESIGNATE_RANGE_CROSS_KIND
            if cross_kind
            else RULE_REDESIGNATE_RANGE
        )
        return _StrikeRedesignateTail(
            pairs=range_pairs, witness_rule_id=rule_id
        )
    pair_list = _redesignate_pairs(tail, target)
    if pair_list is not None:
        return _StrikeRedesignateTail(
            pairs=pair_list, witness_rule_id=RULE_REDESIGNATE_PAIRS
        )
    return None


def _extract_strike_prefix(raw_text: str) -> tuple[str, bool]:
    """Cut a compound ``striking X AND <other-action> Y`` at the secondary action
    connector, returning just the leading ``striking X`` clause.

    Returns ``(prefix_text, was_cut)``. When ``was_cut`` is ``True`` the dispatch
    emits ``RULE_STRIKE_COMPOUND_HELD_OUT`` so the held-out secondary clause
    stays visible (§1.8 — no unsupported lane disappears). The cut only fires
    when the secondary verb is a *different* action family (insert/redesignate/
    renumber/transfer/amend/substitute/designate); a pure strike-after-strike
    compound (``striking (a) and striking (b)``) is NOT cut — ``strike`` is
    excluded from the secondary-verb alternation.

    Source witness: PL 109-173 §(4) "by striking paragraphs (2) and (3)
    (and any funds resulting from the application of such paragraph ...) shall
    be deposited into the general fund of the Deposit Insurance Fund" — strike
    + parenthetical narrative.
    """
    m = _STRIKE_COMPOUND_CUT_RE.search(raw_text)
    if m is None:
        return raw_text, False
    return raw_text[: m.start()].rstrip(), True


def _strip_strike_ordinal_tiebreaker(raw_text: str) -> tuple[str, bool]:
    """Expose a named structural strike hidden behind an ordinal qualifier.

    ``the first/second/... paragraph (1)`` identifies a labelled node plus a
    positional occurrence. The canonical address can retain only the label, so
    the qualifier is removed for the existing structural recognizer and reported
    through :data:`RULE_STRIKE_UNIT_ORDINAL_DROPPED` by the lowering dispatch.
    """
    stripped = _STRIKE_ORDINAL_TIEBREAKER_PREFIX_RE.sub(r"\1", raw_text, count=1)
    return stripped, stripped != raw_text


def _strike_structural_unit_list_with_explicit_parent(
    raw_text: str, target: LegalAddress
) -> tuple[LegalAddress, ...] | None:
    """Parse one or more child strikes carrying one explicit parent chain.

    The source forms are ``striking paragraph (4) of subsection (a)`` and
    ``striking clauses (i) and (ii) of paragraph (1)(B)``. A section-level
    target is refined to the explicit parent chain before the child REPEAL
    addresses are emitted. The parent kind and every nested label are taken
    from the prose; no live-tree search or label-form guess is used. The parser
    refuses plural parents, child-noun/cardinality mismatches, conflicting
    target scope, non-descending chains, and descriptive tails.

    Source witnesses: PL 116-94 §212(a)(3)(I)(i), ``striking paragraph (4) of
    subsection (a)``; and PL 116-283 §8101(4), ``striking clauses (i) and (ii)
    of paragraph (1)(B)``. These are structural child strikes, not text phrase
    deletions, so each named member receives its own typed REPEAL operation.
    """
    if _FUTURE_EFFECTIVE_RE.search(raw_text):
        return None
    head = _STRIKE_UNIT_EXPLICIT_PARENT_HEAD_RE.search(raw_text)
    if head is None:
        return None
    of_match = _STRIKE_UNIT_EXPLICIT_PARENT_OF_RE.search(raw_text, head.end())
    if of_match is None:
        return None
    child_labels = _redesignate_label_list(
        raw_text[head.end() : of_match.start()].strip(), minimum_count=1
    )
    if child_labels is None:
        return None
    child_plural = head.group("child_plural") == "s"
    if child_plural != (len(child_labels) >= 2):
        # Keep the source grammar typed: a singular noun cannot silently widen
        # to a list, and a plural noun with one operand is not treated as the
        # singular explicit-parent family.
        return None

    parent_kind = of_match.group("parent_kind").lower()
    try:
        parent_level = _USC_LEVELS.index(parent_kind)
    except ValueError:
        return None
    parent_text = raw_text[of_match.end() :].strip()
    for _ in range(2):
        if parent_text.casefold().endswith("and"):
            parent_text = parent_text[:-3].rstrip()
        if parent_text.endswith((".", ",", ";")):
            parent_text = parent_text[:-1].rstrip()
    parent_matches = tuple(_SEGMENT_RE.finditer(parent_text))
    if not parent_matches or parent_text[: parent_matches[0].start()].strip():
        return None
    if parent_text[parent_matches[-1].end() :].strip():
        return None
    if any(
        parent_text[previous.end() : current.start()].strip()
        for previous, current in zip(parent_matches, parent_matches[1:], strict=False)
    ):
        return None
    parent_labels = tuple(match.group(1) for match in parent_matches)

    # The resolved target may be the enclosing section or a shallower USC
    # sub-unit. It may not already be below the explicit parent, and a
    # same-level target must agree exactly rather than being overwritten.
    if not target.path:
        return None
    target_tail = target.path[-1]
    target_kind = target_tail[0]
    if target_kind not in ("title", "section", *_USC_LEVELS):
        return None
    target_structural_level = (
        _USC_LEVELS.index(target_kind) if target_kind in _USC_LEVELS else -1
    )
    if target_structural_level > parent_level:
        return None

    first_parent = (parent_kind, parent_labels[0])
    if target_structural_level == parent_level:
        if target_tail != first_parent:
            return None
        parent_path = target.path
    else:
        parent_path = (*target.path, first_parent)

    # Any further parenthetical labels descend strictly below the named parent
    # through the canonical USC ladder (e.g. paragraph -> subparagraph).
    parent_path = (*parent_path, *_type_usc_segment_chain(
        parent_labels[1:], start_frontier=parent_level
    ))
    final_parent_level = _USC_LEVELS.index(parent_path[-1][0])
    child_kind = head.group("child_kind").lower()
    try:
        child_level = _USC_LEVELS.index(child_kind)
    except ValueError:
        return None
    if child_level <= final_parent_level:
        return None

    return tuple(
        LegalAddress(path=(*parent_path, (child_kind, label)))
        for label in child_labels
    )


def _strike_unit_range(raw_text: str, target: LegalAddress) -> tuple[LegalAddress, ...] | None:
    """Parse ``by striking paragraphs (1) through (6)`` into one address per member.

    Returns a tuple of addresses hanging one level below ``target`` (the
    enclosing section/subsection), or ``None`` when the instruction is not a
    structural-unit range strike. Enumerable forms:

      - numeric → numeric (e.g. ``(1) through (6)``)
      - single-letter alpha → single-letter alpha (e.g. ``(i) through (k)``)

    Multi-char roman-numeral ranges (``(i) through (iv)``) and other
    non-contiguous or non-single-letter forms are NOT enumerable from
    arithmetic alone, so they return ``None`` — a more specific finding can
    then be emitted rather than guessed.

    The USC segment kind is taken from the prose verb (``subsections``,
    ``paragraphs``, etc.) — the enacted text is authoritative, so a
    single-letter roman label is not mis-typed as a clause when the source
    explicitly says ``subsection``.

    The connector ``though`` is accepted only as the separately witnessed
    historical typo lane; callers detect it with
    ``_STRIKE_UNIT_RANGE_THOUGH_RE`` and retain a finding on the candidates.

    Source witness: PL 108-136 §(3) "by striking paragraphs (1) through (6)";
    typo witness: PL 116-283 §845(a)(3)(B).
    """
    if _FUTURE_EFFECTIVE_RE.search(raw_text):
        return None
    m = _STRIKE_UNIT_RANGE_RE.search(raw_text)
    if m is None:
        return None
    lo, hi = m.group("lo"), m.group("hi")
    kind = m.group("kind").lower()
    labels = _enumerate_structural_range_labels(lo, hi)
    if labels is None:
        return None
    return tuple(LegalAddress(path=(*target.path, (kind, label))) for label in labels)


def _strike_structural_unit_nested_list(
    raw_text: str, target: LegalAddress
) -> tuple[LegalAddress, ...] | None:
    """Parse a mixed-granularity structural strike list.

    The source form is ``striking paragraphs (3), (6)(E), (9), (10), and
    (13)``. The first label in every chain is typed by the plural noun in the
    source; any contiguous parenthesised tail descends through the canonical
    USC ladder. Separators, terminal punctuation, and strict ladder descent
    are checked here so a surface list cannot widen into an arbitrary sibling
    or parent operation.

    Source witness: PL 116-94 §1102(a)(1)(B), whose target is subsection (a) of
    17 U.S.C. §119. This is still the existing structural-list family: each
    explicitly named chain receives one typed REPEAL.
    """
    if _FUTURE_EFFECTIVE_RE.search(raw_text):
        return None
    head = _STRIKE_UNIT_NESTED_LIST_HEAD_RE.search(raw_text)
    if head is None:
        return None
    kind = head.group("kind").casefold()
    cursor = head.end()
    chains: list[tuple[str, ...]] = []

    while True:
        while cursor < len(raw_text) and raw_text[cursor].isspace():
            cursor += 1
        operand_labels: list[str] = []
        while cursor < len(raw_text) and raw_text[cursor] == "(":
            close = raw_text.find(")", cursor + 1)
            if close <= cursor + 1:
                return None
            label = raw_text[cursor + 1 : close]
            if len(label) > 20 or not label.isascii() or not label.isalnum():
                return None
            operand_labels.append(label)
            cursor = close + 1
            while cursor < len(raw_text) and raw_text[cursor].isspace():
                cursor += 1
        if not operand_labels:
            return None
        chains.append(tuple(operand_labels))

        while cursor < len(raw_text) and raw_text[cursor].isspace():
            cursor += 1
        if cursor < len(raw_text) and raw_text[cursor] == ",":
            cursor += 1
            while cursor < len(raw_text) and raw_text[cursor].isspace():
                cursor += 1
            if raw_text[cursor : cursor + 3].casefold() == "and":
                after_and = cursor + 3
                if after_and < len(raw_text) and raw_text[after_and].isalnum():
                    return None
                cursor = after_and
                while cursor < len(raw_text) and raw_text[cursor].isspace():
                    cursor += 1
                if cursor < len(raw_text) and raw_text[cursor] == "(":
                    continue
                break
            if cursor < len(raw_text) and raw_text[cursor] == "(":
                continue
            break
        if raw_text[cursor : cursor + 3].casefold() == "and":
            after_and = cursor + 3
            if after_and < len(raw_text) and raw_text[after_and].isalnum():
                return None
            cursor = after_and
            while cursor < len(raw_text) and raw_text[cursor].isspace():
                cursor += 1
            if cursor < len(raw_text) and raw_text[cursor] == "(":
                continue
            return None
        break

    suffix = " ".join(raw_text[cursor:].split()).casefold()
    if suffix not in {
        "",
        ".",
        ",",
        ";",
        "and",
        ". and",
        ", and",
        "; and",
    }:
        return None
    if len(chains) < 2:
        return None

    first_level = _USC_LEVELS.index(kind)
    targets: list[LegalAddress] = []
    for chain_labels in chains:
        typed_chain = (
            (kind, chain_labels[0]),
            *_type_usc_segment_chain(
                list(chain_labels[1:]), start_frontier=first_level
            ),
        )
        levels = tuple(
            _USC_LEVELS.index(segment_kind) for segment_kind, _ in typed_chain
        )
        if any(
            previous >= current
            for previous, current in zip(levels, levels[1:], strict=False)
        ):
            return None
        targets.append(LegalAddress(path=(*target.path, *typed_chain)))
    return tuple(targets)


def _strike_unit_mixed_range_list(
    raw_text: str, target: LegalAddress
) -> tuple[LegalAddress, ...] | None:
    """Parse a mixed range/list structural strike into explicit child targets.

    The repeated singular noun in enacted forms (``... through (h) and
    subsection (j)``) is accepted only when it agrees with the plural head
    kind.  A bounded range, exact terminal suffix, unique labels, and the
    existing structural range enumerator are all required; otherwise the
    caller preserves the ordinary no-quoted-anchor residual.
    """
    if _FUTURE_EFFECTIVE_RE.search(raw_text):
        return None
    head = _STRIKE_UNIT_MIXED_RANGE_LIST_HEAD_RE.search(raw_text)
    if head is None:
        return None
    kind = head.group("kind").lower()
    remainder = raw_text[head.end() :]
    matches = tuple(_SEGMENT_RE.finditer(remainder))
    if not matches or remainder[: matches[0].start()].strip():
        return None
    suffix = " ".join(remainder[matches[-1].end() :].split()).casefold()
    if suffix not in {
        "",
        ".",
        ",",
        ";",
        "and",
        ". and",
        ", and",
        "; and",
    }:
        return None
    result = _expand_mixed_structural_operand_labels(
        remainder[: matches[-1].end()],
        repeated_kind=kind,
    )
    if result is None:
        return None
    labels, has_range = result
    if not has_range or len(labels) < 2:
        return None
    return tuple(
        LegalAddress(path=(*target.path, (kind, label))) for label in labels
    )


def _enumerate_structural_range_labels(
    lo: str, hi: str
) -> tuple[str, ...] | None:
    """Enumerate a bounded numeric or single-letter range in source order."""
    labels: list[str] = []
    if lo.isdigit() and hi.isdigit():
        if int(hi) < int(lo):
            return None
        # Source-order enumeration: [(1), (2), ... (6)]. REPEALs on distinct
        # sibling nodes are non-positional; emit in source order so the
        # possession-order audit trail is faithful to the enacted sequence.
        for n in range(int(lo), int(hi) + 1):
            labels.append(str(n))
    elif (
        len(lo) == 1 and lo.isalpha() and len(hi) == 1 and hi.isalpha()
    ):
        ord_lo, ord_hi = ord(lo.lower()), ord(hi.lower())
        if ord_hi < ord_lo:
            return None
        preserve_case = lo.isupper()
        for ch_ord in range(ord_lo, ord_hi + 1):
            labels.append(chr(ch_ord).upper() if preserve_case else chr(ch_ord))
    else:
        # Multi-char roman-numeral or other — not enumerable from arithmetic
        # alone. Leave for a more specific finding rather than guessed.
        return None
    return tuple(labels)


@dataclass(frozen=True, slots=True)
class _StrikeInsertUnitRange:
    """Typed source range and its proven child targets."""

    kind: str
    lo: str
    hi: str
    labels: tuple[str, ...]
    targets: tuple[LegalAddress, ...]
    payload_kind: str | None


def _strike_insert_unit_range(
    raw_text: str, target: LegalAddress
) -> _StrikeInsertUnitRange | None:
    """Parse a child strike-and-insert range without widening its target."""
    match = _STRIKE_INSERT_UNIT_RANGE_RE.search(raw_text)
    if match is None:
        return None
    kind = match.group("kind").lower()
    lo = match.group("lo")
    hi = match.group("hi")
    labels = _enumerate_structural_range_labels(lo, hi) or ()
    targets = tuple(
        LegalAddress(path=(*target.path, (kind, label))) for label in labels
    )
    payload_kind = match.group("payload_kind")
    return _StrikeInsertUnitRange(
        kind=kind,
        lo=lo,
        hi=hi,
        labels=labels,
        targets=targets,
        payload_kind=payload_kind.lower() if payload_kind is not None else None,
    )


@dataclass(frozen=True, slots=True)
class _StrikeInsertUnitList:
    """Typed child list for a strike-and-insert structural list.

    ``struck_labels`` are the existing siblings named by the strike clause;
    ``payload_kind`` is the source-owned kind of the following quoted block.
    Payload member labels are deliberately read from the typed ``quotedContent``
    tree by :func:`_quoted_content_structural_members_for_kind`, never recovered
    from the flattened prose.
    """

    kind: str
    struck_labels: tuple[str, ...]
    payload_kind: str
    targets: tuple[LegalAddress, ...]


def _strike_insert_unit_list(
    raw_text: str, target: LegalAddress
) -> _StrikeInsertUnitList | None:
    """Parse a non-contiguous child strike followed by a quoted child block.

    The recognizer only supplies the explicitly named struck labels and the
    enacted structural kinds.  It does not grant replay authority: the caller
    must still prove that the quoted payload exposes one typed child for every
    member and that any additional payload labels are ordered new siblings.
    """

    if _FUTURE_EFFECTIVE_RE.search(raw_text):
        return None
    match = _STRIKE_INSERT_UNIT_LIST_RE.search(raw_text)
    if match is None:
        return None
    labels = _redesignate_label_list(match.group("labels").strip())
    if labels is None:
        return None
    kind = match.group("kind").lower()
    payload_kind = match.group("payload_kind")
    # When the source omits ``new subsections`` (the witnessed historical
    # transport variant), the struck kind is the only typed payload-kind
    # evidence available. Preserve that source-owned kind rather than
    # broadening the operation to its enclosing section.
    if payload_kind is None:
        payload_kind = kind
    else:
        payload_kind = payload_kind.lower()
    targets = tuple(
        LegalAddress(path=(*target.path, (kind, label))) for label in labels
    )
    return _StrikeInsertUnitList(
        kind=kind,
        struck_labels=labels,
        payload_kind=payload_kind,
        targets=targets,
    )


def _strike_structural_unit(raw_text: str, target: LegalAddress) -> LegalAddress | None:
    """Parse ``by striking subsection (X)`` into the struck node's address.

    The struck node hangs off ``target`` (the section/sub-section the instruction
    resolved to). Returns ``None`` when the instruction is not a bare structural
    strike (e.g. it strikes a quoted phrase, handled by the text path).
    """
    if _FUTURE_EFFECTIVE_RE.search(raw_text):
        # Deferred / sunset repeal — the temporal layer owns the reversion; never
        # lower it to an immediate REPEAL (it would delete an in-force node).
        return None
    m = _STRIKE_UNIT_RE.search(raw_text)
    if m is None:
        return None
    label = m.group("label")
    # The struck unit hangs ONE level below the resolved target. Index from the
    # target's own depth below the section so "subsection (g)" off a section types
    # as a subsection, not floored to a deeper level by a stale leaf index.
    base_index = max(target.depth() - 2, 0)
    kind = _label_level(label, base_index)
    return LegalAddress(path=(*target.path, (kind, label)))


def _strike_insert_unit_target(raw_text: str, target: LegalAddress) -> LegalAddress | None:
    """Parse ``striking <kind> (X) and inserting the following: ...`` into the
    address of the unit being replaced.

    The resolved ``target`` is typically the enclosing section/subsection named in the
    unit's leading target phrase (e.g. ``section 1102(a)``). The struck unit named in
    the instruction body hangs one level below that.  Returns ``None`` when the form is
    not a single-unit structural strike-insert (e.g. quoted-phrase swaps, compound
    node restructures, or future-effective language).
    """
    if _FUTURE_EFFECTIVE_RE.search(raw_text):
        return None
    m = _STRIKE_INSERT_UNIT_RE.search(raw_text)
    if m is None:
        return None
    kind = m.group("kind").lower()
    label = m.group("label")
    try:
        kind_level = _USC_LEVELS.index(kind)
    except ValueError:
        return None
    nested_labels = tuple(
        segment.group(1)
        for segment in _SEGMENT_RE.finditer(m.group("nested_labels") or "")
    )
    nested_path = _type_usc_segment_chain(
        list(nested_labels), start_frontier=kind_level
    )
    return LegalAddress(path=(*target.path, (kind, label), *nested_path))


# ---------------------------------------------------------------------------
# Bounded roman-numeral enumerator (for clause/subclause ranges)
# ---------------------------------------------------------------------------
# Roman-numeral labels at the clause/subclause level rarely exceed (xx) in
# legislation; we deliberately bound the supported range to 1..20 so we can
# reject non-canonical synthetic shapes like 'iix' (8) that drafting conventions
# do not produce. A static lookup also avoids the production-risks of writing a
# general roman parser (which must be validated against the canonical
# round-trip).
_INT_TO_LOWER_ROMAN: tuple[str, ...] = (
    "", "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x",
    "xi", "xii", "xiii", "xiv", "xv", "xvi", "xvii", "xviii", "xix", "xx",
)
_LOWER_ROMAN_TO_INT: dict[str, int] = {r: n for n, r in enumerate(_INT_TO_LOWER_ROMAN) if r}


def _roman_to_int(label: str) -> int | None:
    """Parse a roman-numeral label (``i``..``xx``) to its integer value.

    Accepts ``i``, ``ii``, ..., ``xx`` (case-insensitive). Returns ``None`` for
    the empty string, digits, multi-char alpha that isn't a roman numeral, or
    roman values out of the supported 1..20 range. The static lookup is
    intentional: it refuses non-canonical synthetic shapes like ``iix`` (which
    a greedy subtractive parser would silently accept), keeping the
    enumerator's output within the form used by real clause/subclause drafting.
    """
    if not label:
        return None
    return _LOWER_ROMAN_TO_INT.get(label.lower())


def _int_to_roman(n: int, *, upper: bool = False) -> str | None:
    """Convert an integer in 1..20 to its roman-numeral label, or ``None``.

    When ``upper`` is ``True`` the result is uppercased (``I``, ``II``, ...) so
    subclause-level destinations render in their USC form. ``None`` for values
    outside 1..20 — the caller refuses such ranges rather than guessing.
    """
    if not 1 <= n < len(_INT_TO_LOWER_ROMAN):
        return None
    roman = _INT_TO_LOWER_ROMAN[n]
    return roman.upper() if upper else roman


def _redesignate_range(raw_text: str, target: LegalAddress) -> tuple[tuple[LegalAddress, LegalAddress], ...] | None:
    """Parse a ``redesignating (a) through (b) as (c) through (d)`` range.

    Returns a tuple of ``(from_addr, to_addr)`` pairs, one per member of the
    contiguous range. Enumerable forms:

      - numeric → numeric (e.g. ``(3) through (7)`` → ``(4) through (8)``)
      - single-letter alpha → single-letter alpha (e.g. ``(i) through (k)`` →
        ``(j) through (l)``)
      - cross-kind digit → single-letter alpha (e.g. paragraphs ``(1) through
        (6)`` → subparagraphs ``(A) through (F)``; the digit maps to its
        alphabet position, 1→A, 2→B, ...). Source witness: PL 109-59 §4141.
      - cross-kind single-letter alpha → digit (e.g. subparagraphs ``(A) through
        (F)`` → paragraphs ``(1) through (6)``; the alphabet position maps back
        to its 1-based digit). Source witness: PL 116-283 §1806(b)(2)(C).
      - cross-kind single-letter alpha → canonical Roman (e.g. subparagraphs
        ``(A) through (C)`` → clauses ``(i) through (iii)``); the equal-span
        alphabet/Roman positions supply the one-to-one mapping. Source witness:
        PL 114-74 §824(c)(2)(A)(ii).
      - cross-kind digit → canonical Roman (e.g. paragraphs ``(1) through
        (4)`` → clauses ``(i) through (iv)``); the destination's bounded Roman
        sequence supplies the source-order mapping. Source witness:
        PL 116-260 §9001(B).

    Non-canonical or out-of-range Roman labels, mismatched spans, and other
    non-contiguous forms are left as ``None`` so a more specific finding can be
    emitted rather than guessed.

    The USC segment kind is taken from the prose verb (``subsections``,
    ``paragraphs``, etc.) — the enacted text is authoritative, so a
    single-letter roman label is not mis-typed as a clause when the source
    explicitly says ``subsection``.
    """
    m = _REDESIGNATE_RANGE_RE.search(_strip_redesignate_modifiers(raw_text))
    if m is None:
        return None
    lo, hi = m.group("from_lo"), m.group("from_hi")
    to_lo, to_hi = m.group("to_lo"), m.group("to_hi")
    from_kind = m.group("from_kind").lower()
    to_kind = m.group("to_kind").lower()
    pairs: list[tuple[LegalAddress, LegalAddress]] = []

    if lo.isdigit() and hi.isdigit() and to_lo.isdigit() and to_hi.isdigit():
        span = int(hi) - int(lo)
        if span < 0 or (int(to_hi) - int(to_lo)) != span:
            return None
        offset = int(to_lo) - int(lo)
        # Relabel from the HIGH end down so an intermediate relabel never collides with
        # a member not yet moved (e.g. (3)->(4),(4)->(5) must move (4) first).
        for n in range(int(hi), int(lo) - 1, -1):
            from_label = str(n)
            to_label = str(n + offset)
            pairs.append(
                (
                    LegalAddress(path=(*target.path, (from_kind, from_label))),
                    LegalAddress(path=(*target.path, (to_kind, to_label))),
                )
            )
        return tuple(pairs)

    # Alphabetic single-letter ranges: e.g. (i) through (k) as (j) through (l).
    if (
        len(lo) == 1
        and lo.isalpha()
        and len(hi) == 1
        and hi.isalpha()
        and len(to_lo) == 1
        and to_lo.isalpha()
        and len(to_hi) == 1
        and to_hi.isalpha()
        # Single-letter Roman endpoints (``(i)`` ... ``(v)``) are still
        # alphabetic surface tokens, but for clause/subclause destinations
        # they belong to the typed alpha→Roman branch below.  Keep this
        # generic alpha→alpha recognizer from pre-empting that branch when
        # both destination endpoints are canonical Roman numerals; otherwise
        # ``(A)`` ... ``(E)`` → ``(i)`` ... ``(v)`` would be measured as an
        # alphabetic span (A→r, ...), fail its cardinality check, and become
        # an unrecognized redesignation despite an explicit source mapping.
        and not (
            to_kind in {"clause", "subclause"}
            and _roman_to_int(to_lo) is not None
            and _roman_to_int(to_hi) is not None
        )
    ):
        span = ord(hi.lower()) - ord(lo.lower())
        if span < 0 or (ord(to_hi.lower()) - ord(to_lo.lower())) != span:
            return None
        offset = ord(to_lo.lower()) - ord(lo.lower())
        for ch_ord in range(ord(hi.lower()), ord(lo.lower()) - 1, -1):
            from_label = chr(ch_ord)
            to_label = chr(ch_ord + offset)
            pairs.append(
                (
                    LegalAddress(path=(*target.path, (from_kind, from_label))),
                    LegalAddress(path=(*target.path, (to_kind, to_label))),
                )
        )
        return tuple(pairs)

    # Cross-kind single-letter alpha -> canonical Roman range: e.g.
    # subparagraphs ``(A) through (C)`` as clauses ``(i) through (iii)``. The
    # source-owned alphabet/roman positions provide the one-to-one mapping;
    # no sentence or positional tree identity is inferred. Source witness:
    # PL 114-74 §824(c)(2)(A)(ii).
    to_lo_roman = _roman_to_int(to_lo)
    to_hi_roman = _roman_to_int(to_hi)
    if (
        len(lo) == 1
        and lo.isalpha()
        and len(hi) == 1
        and hi.isalpha()
        and to_kind in {"clause", "subclause"}
        and from_kind != to_kind
        and to_lo_roman is not None
        and to_hi_roman is not None
    ):
        from_lo_pos = ord(lo.lower()) - ord("a") + 1
        from_hi_pos = ord(hi.lower()) - ord("a") + 1
        span = from_hi_pos - from_lo_pos
        if span < 0 or (to_hi_roman - to_lo_roman) != span:
            return None
        preserve_case = lo.isupper()
        for pos in range(from_hi_pos, from_lo_pos - 1, -1):
            destination_value = to_lo_roman + (pos - from_lo_pos)
            to_label = _int_to_roman(
                destination_value,
                upper=to_lo.isupper(),
            )
            if to_label is None:
                return None
            from_label = chr(ord("a") + pos - 1)
            if preserve_case:
                from_label = from_label.upper()
            pairs.append(
                (
                    LegalAddress(path=(*target.path, (from_kind, from_label))),
                    LegalAddress(path=(*target.path, (to_kind, to_label))),
                )
            )
        return tuple(pairs)

    # Cross-kind single-letter alpha -> digit range: e.g. subparagraphs
    # ``(A) through (F)`` as paragraphs ``(1) through (6)``. The enacted
    # position is an ordinary 1-based alphabet position (A=1, B=2, ...), the
    # inverse of the digit -> alpha branch below. Source witness: PL 116-283
    # §§1806(b)(2)(C), 1810(b)(4)(D), and 1850(i)(2)(B).
    if (
        len(lo) == 1
        and lo.isalpha()
        and len(hi) == 1
        and hi.isalpha()
        and to_lo.isdigit()
        and to_hi.isdigit()
    ):
        from_lo_pos = ord(lo.lower()) - ord("a") + 1
        from_hi_pos = ord(hi.lower()) - ord("a") + 1
        span = from_hi_pos - from_lo_pos
        if span < 0 or (int(to_hi) - int(to_lo)) != span:
            return None
        offset = int(to_lo) - from_lo_pos
        preserve_case = lo.isupper()
        for pos in range(from_hi_pos, from_lo_pos - 1, -1):
            to_label_int = pos + offset
            if to_label_int <= 0:
                return None
            from_label = chr(ord("a") + pos - 1)
            if preserve_case:
                from_label = from_label.upper()
            pairs.append(
                (
                    LegalAddress(
                        path=(*target.path, (from_kind, from_label))
                    ),
                    LegalAddress(
                        path=(*target.path, (to_kind, str(to_label_int)))
                    ),
                )
            )
        return tuple(pairs)

    # Cross-kind digit → canonical Roman range: e.g. paragraphs (1) through (4)
    # as clauses (i) through (iv). The destination endpoints provide a bounded,
    # source-owned Roman sequence; no arithmetic is inferred from an unbounded
    # Roman token. Source witness: PL 116-260 §9001(B).
    to_lo_roman = _roman_to_int(to_lo)
    to_hi_roman = _roman_to_int(to_hi)
    if (
        lo.isdigit()
        and hi.isdigit()
        and to_kind in {"clause", "subclause"}
        and to_lo_roman is not None
        and to_hi_roman is not None
    ):
        span = int(hi) - int(lo)
        if span < 0 or (to_hi_roman - to_lo_roman) != span:
            return None
        for n in range(int(hi), int(lo) - 1, -1):
            destination_value = to_lo_roman + (n - int(lo))
            to_label = _int_to_roman(destination_value, upper=to_lo.isupper())
            if to_label is None:
                return None
            pairs.append(
                (
                    LegalAddress(path=(*target.path, (from_kind, str(n)))),
                    LegalAddress(path=(*target.path, (to_kind, to_label))),
                )
            )
        return tuple(pairs)

    # Cross-kind digit → single-letter alpha range: e.g. paragraphs (1)-(6) as
    # subparagraphs (A)-(F). The digit maps to its alphabet position (1->A, 2->B,
    # ...). Ranges whose destination span extends past 'z' are refused (would
    # require multi-char labels like 'aa', 'bb' — handled separately by the
    # pairs handler). Source witness: PL 109-59 §4141.
    if (
        lo.isdigit()
        and hi.isdigit()
        and len(to_lo) == 1
        and to_lo.isalpha()
        and len(to_hi) == 1
        and to_hi.isalpha()
    ):
        span = int(hi) - int(lo)
        if span < 0 or (ord(to_hi.lower()) - ord(to_lo.lower())) != span:
            return None
        ord_lo = ord(to_lo.lower())
        # Refuse when the destination alphabet span would wrap past 'z'.
        if ord_lo + span > ord('z'):
            return None
        for n in range(int(hi), int(lo) - 1, -1):
            from_label = str(n)
            offset = n - int(lo)
            new_ord = ord_lo + offset
            to_label = chr(new_ord).upper() if to_lo.isupper() else chr(new_ord)
            pairs.append(
                (
                    LegalAddress(path=(*target.path, (from_kind, from_label))),
                    LegalAddress(path=(*target.path, (to_kind, to_label))),
                )
            )
        return tuple(pairs)

    # Roman-numeral range: clauses (i) through (iv) as clauses (ii) through (v),
    # or cross-kind variants (clauses (i)-(iv) as subclauses (I)-(IV), clauses
    # (i)-(iv) as subparagraphs (A)-(D), clauses (iii)-(v) as paragraphs (3)-(5)).
    # Both endpoints must be canonical roman numerals in the 1..20 legislation
    # range; the destination may be roman (same/case-variant), single-letter
    # alpha (cross-kind with digit-equivalent position), or digit (cross-kind to
    # paragraph). Source witness: PL 108-173 §1862 "(A) by redesignating clauses
    # (i) through (v) as clauses (ii) through (vi), respectively; and" and PL
    # 108-458 "(B) by redesignating subparagraphs (A) through (C) as clauses
    # (i) through (iii), respectively;". The lowerer enumerates each member of
    # [from_lo..from_hi] and emits one RENUMBER per member (high-end first so
    # relabels never collide).
    from_lo_int = _roman_to_int(lo)
    from_hi_int = _roman_to_int(hi)
    if from_lo_int is not None and from_hi_int is not None:
        to_lo_int: int | None = None
        to_hi_int: int | None = None
        # Destination label kind. Try roman first, then digit, then single-letter
        # alpha (cross-kind).
        to_lo_roman = _roman_to_int(to_lo)
        to_hi_roman = _roman_to_int(to_hi)
        if to_lo_roman is not None and to_hi_roman is not None:
            to_lo_int, to_hi_int = to_lo_roman, to_hi_roman
        elif to_lo.isdigit() and to_hi.isdigit():
            to_lo_int, to_hi_int = int(to_lo), int(to_hi)
        elif (
            len(to_lo) == 1 and to_lo.isalpha()
            and len(to_hi) == 1 and to_hi.isalpha()
        ):
            to_lo_int = ord(to_lo.lower()) - ord('a') + 1
            to_hi_int = ord(to_hi.lower()) - ord('a') + 1
        if to_lo_int is None or to_hi_int is None:
            return None
        span = from_hi_int - from_lo_int
        if span < 0 or (to_hi_int - to_lo_int) != span:
            return None
        offset = to_lo_int - from_lo_int
        to_lo_is_upper = to_lo.isupper()
        to_lo_is_alpha = to_lo.isalpha()
        to_lo_is_digit = to_lo.isdigit()
        for n in range(from_hi_int, from_lo_int - 1, -1):
            from_label = _int_to_roman(n, upper=lo.isupper())
            if from_label is None:
                return None
            dst = n + offset
            if to_lo_is_digit:
                to_label = str(dst)
            elif to_lo_is_alpha and len(to_lo) == 1:
                # Single-letter alpha destination (cross-kind roman→alpha). The
                # destination's alphabet position (1-based) is ``dst``. Refuse
                # destinations past 'z'.
                if dst > 26:
                    return None
                to_label = chr(ord('a') + dst - 1).upper() if to_lo_is_upper else chr(ord('a') + dst - 1)
            else:
                # Roman-numeral destination (same kind, possibly upper-cased).
                to_label = _int_to_roman(dst, upper=to_lo_is_upper)
                if to_label is None:
                    return None
            pairs.append(
                (
                    LegalAddress(path=(*target.path, (from_kind, from_label))),
                    LegalAddress(path=(*target.path, (to_kind, to_label))),
                )
            )
        return tuple(pairs)

    return None


def _strike_structural_unit_list(raw_text: str, target: LegalAddress) -> tuple[LegalAddress, ...] | None:
    """Parse a structural strike list into one address per named member.

    Flat lists such as ``by striking subsections (a), (c), and (g)`` and the
    nested mixed-granularity form owned by
    :func:`_strike_structural_unit_nested_list` share this typed family. Each
    named chain hangs below ``target``; future-effective / sunset strikes are
    refused because the temporal layer owns the deferred reversion.
    """
    if _FUTURE_EFFECTIVE_RE.search(raw_text):
        return None
    m = _STRIKE_UNIT_LIST_RE.search(raw_text)
    if m is None:
        return _strike_structural_unit_nested_list(raw_text, target)
    labels = _SEGMENT_RE.findall(m.group("labels"))
    if len(labels) < 2:
        return None
    # The enacted prose names the members' level explicitly ("subsections (a), (c)")
    # — use that kind for ALL members rather than typing each label positionally,
    # which would mis-type a roman-ambiguous letter ("(d)" -> clause) among siblings
    # that are all the same kind. The verb is authoritative for the first level.
    kind = m.group("kind").lower()
    return tuple(LegalAddress(path=(*target.path, (kind, label))) for label in labels)


_REDESIGNATE_LAYOUT_SUFFIX_RE = compile_classifier_regex(
    r",?\s+and\s+(?:moving|realigning)\s+"
    # The object must be an explicitly named group introduced by a drafting
    # pronoun ("such/these/those/the").  A bare ``realigning paragraph (2)``
    # is a semantic operation in a compound clause, not this formatting tail.
    r"(?:the\x20margin\x20of\x20(?:such|those|the)|such|those|the)\x20"
    r"(?:subsections?|paragraphs?|subparagraphs?|clauses?|subclauses?|items?)\x20"
    r"(?:(?:one|two|three|four|five|six|seven|eight|nine|ten|\d{1,2})\s+"
    r"ems?\s+(?:to|from)\s+the\s+(?:left|right)(?: margin)?|"
    r"flush\x20to\x20the\x20left\x20margin)\s*(?:[.;]|$)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_layout_suffix",
)
# A small enacted variant places the lineage marker between the moved-unit noun
# and the margin offset (``and by moving such paragraphs, as so redesignated,
# 2 ems to the left``). Keep this as a separate exact classifier instead of an
# optional nested branch in the shared pattern: the regex safety gate rejects
# nested backtracking quantifiers, and the two patterns remain independently
# auditable. Source witness: PL 114-27 §§502/506.
_REDESIGNATE_LAYOUT_SUFFIX_LINEAGE_RE = compile_classifier_regex(
    r",?\s+and\s+(?:moving|realigning)\s+"
    r"(?:the\x20margin\x20of\x20(?:such|those|the)|such|those|the)\x20"
    r"(?:subsections?|paragraphs?|subparagraphs?|clauses?|subclauses?|items?)"
    r",\s+as\s+so\s+redesignated,\s+"
    r"(?:(?:one|two|three|four|five|six|seven|eight|nine|ten|\d{1,2})\s+"
    r"ems?\s+(?:to|from)\s+the\s+(?:left|right)(?: margin)?|"
    r"flush\x20to\x20the\x20left\x20margin)\s*(?:[.;]|$)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_layout_suffix_lineage",
)
# PL 114-27 §§502/506 use the non-parenthesized transport spelling
# ``and by moving such paragraphs, as so redesignated, 2 ems ...``. Keep the
# ``by`` form as an exact sibling classifier rather than an optional branch in
# the shared regex: the safety gate rejects nested backtracking quantifiers and
# each source spelling remains independently auditable.
_REDESIGNATE_LAYOUT_SUFFIX_BY_RE = compile_classifier_regex(
    r",?\x20and\x20by\x20(?:moving|realigning)\x20"
    r"(?:the\x20margin\x20of\x20(?:such|those|the)|such|those|the)\x20"
    r"(?:subsections?|paragraphs?|subparagraphs?|clauses?|subclauses?|items?)\x20"
    r"(?:(?:one|two|three|four|five|six|seven|eight|nine|ten|\d{1,2})\x20"
    r"ems?\x20(?:to|from)\x20the\x20(?:left|right)(?:\x20margin)?|"
    r"flush\x20to\x20the\x20left\x20margin)\s*(?:[.;]|$)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_layout_suffix_by",
)
_REDESIGNATE_LAYOUT_SUFFIX_BY_LINEAGE_RE = compile_classifier_regex(
    r",?\x20and\x20by\x20(?:moving|realigning)\x20"
    r"(?:the\x20margin\x20of\x20(?:such|those|the)|such|those|the)\x20"
    r"(?:subsections?|paragraphs?|subparagraphs?|clauses?|subclauses?|items?)"
    r",\x20as\x20so\x20redesignated,\x20"
    r"(?:(?:one|two|three|four|five|six|seven|eight|nine|ten|\d{1,2})\x20"
    r"ems?\x20(?:to|from)\x20the\x20(?:left|right)(?:\x20margin)?|"
    r"flush\x20to\x20the\x20left\x20margin)\s*(?:[.;]|$)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_layout_suffix_by_lineage",
)
# Some enacted variants name the margin explicitly before the pronoun-led unit
# group (``and realigning the margin of each such subparagraph two ems to the
# left``). This is still a presentation-only tail, but keep it as a separate
# exact classifier so the ordinary semantic ``realigning paragraph (2)`` form
# cannot be swallowed by an optional branch. Source witness: PL 114-328
# §1246(d)(1)(B)(i).
_REDESIGNATE_LAYOUT_SUFFIX_EACH_MARGIN_RE = compile_classifier_regex(
    r",?\x20and\x20realigning\x20the\x20(?:left\x20)?margin\x20of\x20each\x20such\x20"
    r"(?:subsections?|paragraphs?|subparagraphs?|clauses?|subclauses?|items?)\x20"
    r"(?:(?:one|two|three|four|five|six|seven|eight|nine|ten|\d{1,2})\x20"
    r"ems?\x20(?:to|from)\x20the\x20(?:left|right)(?:\x20margin)?|"
    r"flush\x20to\x20the\x20left\x20margin)\s*(?:[.;]|$)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_layout_suffix_each_margin",
)
# A sibling variant carries the same presentation directive with a lineage
# marker between the named unit and the offset (``the left margin of such
# paragraphs, as so redesignated, two ems to the left``). Keep this exact form
# separate from the ``each such`` classifier. Source witness: PL 114-328
# §952(c)(4)(B)(ii).
_REDESIGNATE_LAYOUT_SUFFIX_MARGIN_LINEAGE_RE = compile_classifier_regex(
    r",?\x20and\x20realigning\x20the\x20(?:left|right)\x20margin\x20of\x20"
    r"(?:such|those|the)\x20"
    r"(?:subsections?|paragraphs?|subparagraphs?|clauses?|subclauses?|items?)"
    r",\x20as\x20so\x20redesignated,\x20"
    r"(?:(?:one|two|three|four|five|six|seven|eight|nine|ten|\d{1,2})\x20"
    r"ems?\x20(?:to|from)\x20the\x20(?:left|right)(?:\x20margin)?|"
    r"flush\x20to\x20the\x20left\x20margin)\s*(?:[.;]|$)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_layout_suffix_margin_lineage",
)
# PL 114-94 §1120(a)(1)(A) wraps the same presentation-only direction in a
# parenthetical and inserts ``by`` before the moved-unit noun: ``(and by moving
# the subclauses 2 ems to the right)``. Keep this transport variant separate
# from the pronoun-led form above so a specifically named semantic move cannot
# be swallowed by the layout cleanup.
_REDESIGNATE_LAYOUT_SUFFIX_PAREN_BY_RE = compile_classifier_regex(
    r",?\x20\(and\x20by\x20(?:moving|realigning)\x20the\x20"
    r"(?:subsections?|paragraphs?|subparagraphs?|clauses?|subclauses?|items?)"
    r"\x20(?:one|two|three|four|five|six|seven|eight|nine|ten|\d{1,2})"
    r"\x20ems?\x20(?:to|from)\x20the\x20(?:left|right)(?:\x20margin)?\)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_layout_suffix_parenthetical_by",
)
# ``and conforming the margins accordingly`` is the same terminal OLRC layout
# directive as ``and adjusting the margins accordingly``. Keep the end boundary
# strict: a later semantic connector must not be consumed as presentation text.
# Source witnesses: PL 116-92 §§861(b)(2)(A)(iii) and 870(b)(1).
_REDESIGNATE_CONFORMING_MARGINS_SUFFIX_RE = compile_classifier_regex(
    r",?\s+and\s+conforming\s+the\s+margins\s+accordingly\s*(?:;|\.|$)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_conforming_margins_suffix",
)
_REDESIGNATE_CONFORMING_MARGINS_PAREN_RE = compile_classifier_regex(
    r",?\s*\(\s*and\s+conforming\s+the\s+margins\s+accordingly\s*\)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_conforming_margins_parenthetical",
)
# ``and realigning the margins accordingly`` is the same presentation-only
# directive as ``adjusting``/``conforming`` the margins. Keep the terminal
# boundary strict so a later semantic connector remains visible. Source
# witness: PL 114-255 §8001(b)(1).
_REDESIGNATE_REALIGNING_MARGINS_SUFFIX_RE = compile_classifier_regex(
    r",?\s+and\s+realigning\s+the\s+margins?\s+accordingly\s*(?:;|\.|$)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_realigning_margins_suffix",
)
# A relabel may carry an explicit sibling-ordering tail rather than a margin
# directive: ``and moving those redesignated subsections so as to appear in
# alphabetical order``.  This is only a surface router into the typed
# redesignation parser; the lowerer emits a finding because the current
# LegalOperation waist cannot encode a sibling slot/order. Keep the noun and
# ordering phrase bounded so a semantic ``moving subsection (b)`` clause is not
# swallowed as presentation cleanup.
_REDESIGNATE_ORDERING_SUFFIX_RE = compile_classifier_regex(
    r",?\s+and\s+moving\s+(?:those|the)\s+redesignated\s+"
    r"(?:subsections?|paragraphs?|subparagraphs?|clauses?|subclauses?|items?)\s+"
    r"so\s+as\s+to\s+appear\s+in\s+alphabetical\s+order\s*(?:[.;]|$)",
    re.IGNORECASE,
    classifier_id="us.amendatory.redesignate_ordering_suffix",
)


def _strip_indenting_suffix(raw_text: str) -> str:
    """Strip trailing formatting directives that don't affect the from/to mapping.

    Strips:
      - ``and indenting [the margins] appropriately/accordingly``
      - ``and adjusting the margins accordingly``
      - ``and conforming the margins accordingly`` (including its parenthesized
        ``(and conforming the margins accordingly)`` variant)
      - ``and realigning the margins accordingly``
      - terminal ``and [by] moving/realigning <named units> N ems ...`` layout tails
      - the bounded sibling-ordering tail ``and moving those/the redesignated
        <units> so as to appear in alphabetical order``

    The layout tails change OLRC rendering rather than statutory labels.
    Stripping them lets the redesignate recognizers match the ``respectively``
    tail without a presentation clause interfering with
    ``_STRUCTURAL_ACTION_TRAIL``. The moving/realigning recognizer is deliberately
    restricted to a terminal pronoun-led unit group; semantic ``realigning
    paragraph (2) ... and inserting ...`` clauses remain untouched. The
    alphabetical-order tail is structurally different: it is stripped only to
    expose the label pairs, and the dispatch preserves it as
    ``RULE_REDESIGNATE_ORDERING_HELD_OUT`` rather than treating the move as
    complete.
    """
    t = re.sub(r",?\s+and\s+indenting[^;,]*(?:;|\.|$)", "", raw_text)
    # "and adjusting the margins accordingly" — formatting directive in the same
    # class as indenting (changes rendering, not labels). Source witness: PL
    # 109-59 §4141 "(C) by redesignating subparagraphs (I) through (IV) as
    # clauses (i) through (iv), respectively, and adjusting the margins
    # accordingly;".
    t = re.sub(r",?\s+and\s+adjusting\s+the\s+margins\s+accordingly[^;,]*(?:[;,]|$)", "", t)
    t = _REDESIGNATE_CONFORMING_MARGINS_PAREN_RE.sub("", t)
    t = _REDESIGNATE_CONFORMING_MARGINS_SUFFIX_RE.sub("", t)
    # "and [by] moving/realigning such/those/the <units> N ems ..." — the enacted
    # layout instruction is not a label mutation. Keep the recognizer terminal
    # and pronoun-led so a semantic move of a specifically named unit cannot be
    # swallowed by a broad text-tail cleanup (§1.0 / §1.11).
    t = _REDESIGNATE_LAYOUT_SUFFIX_LINEAGE_RE.sub("", t)
    t = _REDESIGNATE_LAYOUT_SUFFIX_BY_LINEAGE_RE.sub("", t)
    t = _REDESIGNATE_LAYOUT_SUFFIX_EACH_MARGIN_RE.sub("", t)
    t = _REDESIGNATE_LAYOUT_SUFFIX_MARGIN_LINEAGE_RE.sub("", t)
    t = _REDESIGNATE_LAYOUT_SUFFIX_PAREN_BY_RE.sub("", t)
    t = _REDESIGNATE_LAYOUT_SUFFIX_BY_RE.sub("", t)
    t = _REDESIGNATE_LAYOUT_SUFFIX_RE.sub("", t)
    t = _REDESIGNATE_REALIGNING_MARGINS_SUFFIX_RE.sub("", t)
    # The ordering directive is not a margin-only cleanup, but removing its
    # terminal prose here lets the canonical label parser lower the independently
    # proved RENUMBER pairs. The dispatch records RULE_REDESIGNATE_ORDERING_HELD_OUT
    # on every resulting op and emits the source-pathology finding, so the
    # unsupported sibling-slot mutation remains owned and strict-rejectable.
    t = _REDESIGNATE_ORDERING_SUFFIX_RE.sub("", t)
    return t


# Ordinal-tiebreaker prefix: PLAW drafting calls out duplicate-label instance
# selection positionally — "redesignating the second paragraph (6) as paragraph
# (7)" identifies the SECOND node whose label is (6) within its parent. The
# ordinal is a tiebreaker for which duplicate-label instance is being renamed,
# not a separate redesignation operand. The individual-from-kind recognizer
# (`_REDESIGNATE_DESTINATION_RE`) and the list recognizers below require
# ``<kind> (label)`` with no intervening ordinal, so we strip the positional
# tiebreaker before matching. Source witness: PL 108-136 §3016 "(B) by
# redesignating the second paragraph (6) as paragraph (7).".
_ORDINAL_TIEBREAKER_PREFIX_RE = re.compile(
    r"(redesignating\s+)(?:the\s+)?"
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+",
    re.IGNORECASE,
)


def _strip_ordinal_tiebreaker(raw_text: str) -> tuple[str, bool]:
    """Strip the ``the second/third/...`` ordinal tiebreaker before the kind word.

    Returns ``(stripped_text, ordinal_was_present)``. The boolean lets the caller
    emit a witness finding that the ordinal was dropped — LawVM's ``LegalAddress``
    cannot represent duplicate-label instance selection positionally, so the
    lowerer emits RENUMBER on the labelled address and the materializer resolves
    the (typically unique) live node. When duplicate labels exist the live-tree
    pick is non-deterministic from prose alone; the finding preserves that
    uncertainty as a proof-carrying trail (§1.1 / §0).
    """
    stripped = _ORDINAL_TIEBREAKER_PREFIX_RE.sub(r"\1", raw_text, count=1)
    return stripped, stripped != raw_text


def _strip_parenthetical_redesignate_lineage(raw_text: str) -> str:
    """Remove a balanced ``(as added/amended/redesignated by …)`` qualifier.

    Some OLRC section renumberings put the lineage note immediately after the
    bare source section label, without the comma-bounded form handled by the
    ordinary modifier pass.  The note can contain nested citations such as
    ``section 638(b)(1)`` and a Public-Law parenthetical, so a flat regex would
    either stop early or widen into the destination clause.  This scanner owns
    only a parenthetical whose balanced close is followed by the typed ``as``
    destination connector; all other parentheticals remain untouched.
    """
    text = raw_text
    cursor = 0
    markers = (
        "as added by",
        "as amended by",
        "as redesignated by",
        "as so amended by",
        "as so redesignated by",
    )
    while True:
        folded = text.casefold()
        open_at = folded.find("(", cursor)
        if open_at < 0:
            return text
        inside = folded[open_at + 1 :].lstrip()
        if not any(
            inside.startswith(marker)
            and len(inside) > len(marker)
            and inside[len(marker)].isspace()
            for marker in markers
        ):
            cursor = open_at + 1
            continue
        depth = 0
        close_at: int | None = None
        for index in range(open_at, len(text)):
            char = text[index]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    close_at = index
                    break
        if close_at is None:
            return text
        connector_at = close_at + 1
        while connector_at < len(text) and text[connector_at].isspace():
            connector_at += 1
        if connector_at < len(text) and text[connector_at] == ",":
            connector_at += 1
            while connector_at < len(text) and text[connector_at].isspace():
                connector_at += 1
        if not folded[connector_at:].startswith("as "):
            cursor = open_at + 1
            continue
        text = text[:open_at] + " " + text[connector_at:]
        cursor = open_at + 1


def _strip_redesignate_modifiers(raw_text: str) -> str:
    """Strip contextual annotations that interfere with redesignate regex matching.

    Strips:
      1. ``as added by X`` / ``as amended by X`` / ``as redesignated by Y`` /
         ``as so redesignated by Z``
         parentheticals — provenance annotations naming the source Act or
         amendment that added/amended/redesignated the unit; not redesignation
         operands. E.g.
         "redesignating paragraph (8), as added by section 221(a) of BIPA (114
         Stat. 2763A-486), as paragraph (9)".
      2. ``and indenting [the margins] appropriately`` / ``and adjusting the margins
         accordingly`` formatting directives (via ``_strip_indenting_suffix``).
      3. ``(as so amended)`` / ``(as so redesignated)`` parentheticals naming the
         prior-amendment state of the unit; not operands.
      4. ``in order`` filler between the from-label list and ``as`` — names the
         intent of the relabel (to put members in numeric order), not the
         operands. Source witness: PL 108-136 §103 "(1) by redesignating
         paragraphs (2) and (3) in order as paragraphs (3) and (4); and".
      5. ``the second/third/...`` ordinal tiebreaker before the kind word
         (via ``_ORDINAL_TIEBREAKER_PREFIX_RE``). The dispatch handler detects
         the ordinal independently and emits ``RULE_REDESIGNATE_ORDINAL_DROPPED``
         so the residual stays visible (§1.1 — duplicate-label instance
         selection cannot be deterministically resolved from prose alone).

    The ``as added by X`` middleware is stripped together with its trailing
    comma/whitespace so the from-label ``)`` directly abuts the ``as Y`` clause:
    the destination/destination-as operand regex requires ``) as`` not ``), as``.
    """
    t = _strip_parenthetical_redesignate_lineage(raw_text)
    t = _strip_indenting_suffix(t)
    # Provenance: "as added by X" / "as amended by X" / "as redesignated by Y"
    # / "as so redesignated by Z". Consume the trailing comma+whitespace too so
    # the from-label close-paren (or bare section label) directly abuts the
    # following ``as Y`` operand.  The amendment reference is lineage evidence,
    # not a second redesignation operand; keeping it in the raw source witness
    # preserves the clause while allowing the typed destination parser to own the
    # actual from/to labels.
    t = re.sub(
        r",\s*as\s+(?:so\s+)?(?:added|amended|redesignated)\s+by[^,;]*,?\s*",
        " ",
        t,
    )
    # A source-published variant omits the comma before the same provenance
    # phrase. Replace only the bounded citation and retain the operative as
    # connector; an unrecognized citation shape stays residual.
    t = _REDESIGNATE_BARE_ADDED_BY_RE.sub(" as ", t)
    # "(as so amended)" / "(as so redesignated)" parentheticals naming the
    # prior-amendment state of the unit; not operands.
    t = re.sub(r"\s*\(as\s+so\s+(?:amended|redesignated)\)\s*", " ", t)
    # "in order" filler between labels and "as" — names the relabel intent
    # (numeric ordering), not the operands.
    t = re.sub(r"\s+in\s+order\s+(as\b)", r" \1", t)
    # "of paragraph (1)" / "of subsection (a)" parent-context reference between
    # the label list and "as" — names the PARENT container that the labels hang
    # off, not a redesignation operand. The parent is already encoded by the
    # resolved ``target`` address, so the modifier is redundant for matching.
    # Source witness: PL 108-136 §2255 "(D) by redesignating clauses (i), (ii),
    # and (iii) of paragraph (1), as redesignated by subparagraph (C), as
    # subparagraphs (A), (B), and (C), respectively."
    t = re.sub(
        r"\s+of\s+(?:section|subsection|paragraph|subparagraph|clause|subclause)s?\s+\([0-9A-Za-z]+\)",
        "",
        t,
    )
    # Ordinal tiebreaker prefix "the second/third paragraph (X)" — stripped
    # for matching; the dispatch detects the ordinal independently and emits
    # a proof-carrying witness.
    t = _ORDINAL_TIEBREAKER_PREFIX_RE.sub(r"\1", t, count=1)
    return t


def _explicit_redesignate_context(
    raw_text: str, target: LegalAddress
) -> _ExplicitRedesignateContext | None:
    """Resolve one explicit operand parent without broadening sibling scope.

    A resolved target may name only the enclosing section while the operative
    sentence names a child parent (``of paragraph (3)`` / ``in subsection (a)``).
    This helper admits exactly one singular parent and removes only that typed
    context plus the two known lineage annotations that block the existing range
    and pair recognizers.  Multiple parents, ``each of`` cross-products, and
    ``thereof`` references remain unresolved rather than being assigned to one
    guessed container (§1.0 / §1.5).
    """
    matches = tuple(_REDESIGNATE_EXPLICIT_PARENT_RE.finditer(raw_text))
    if len(matches) != 1 or not target.path:
        return None
    folded = raw_text.casefold()
    if "each of" in folded or "thereof" in folded:
        return None
    redesignating_start = folded.find("redesignating")
    if (
        redesignating_start < 0
        or matches[0].start() <= redesignating_start + len("redesignating")
    ):
        return None

    match = matches[0]
    parent_kind = match.group("kind").lower()
    parent_label = match.group("label")
    if not folded[match.end() :].lstrip().startswith("as "):
        return None
    if target.path[-1][0] == parent_kind and target.path[-1][1] != parent_label:
        # An explicit target at the same level but with a different label is a
        # scope conflict, not a reason to append a second parent segment.
        return None
    scoped_target = (
        target
        if target.path[-1] == (parent_kind, parent_label)
        else LegalAddress(path=(*target.path, (parent_kind, parent_label)))
    )
    normalized = _REDESIGNATE_EXPLICIT_PARENT_RE.sub(" ", raw_text, count=1)
    normalized = _REDESIGNATE_BARE_LINEAGE_MODIFIER_RE.sub(" ", normalized, count=1)
    normalized = _REDESIGNATE_DESIGNATION_CONTEXT_RE.sub(" ", normalized, count=1)
    return _ExplicitRedesignateContext(
        target=scoped_target,
        normalized_text=normalized,
    )


def _redesignate_label_list(
    raw_text: str, *, minimum_count: int = 2
) -> tuple[str, ...] | None:
    """Parse a comma/``and``-separated parenthesised label list.

    The existing redesignation regexes own their legacy list grammar. This
    small scanner is used by the paired-parent recognizer so its list spans can
    be validated independently without introducing a second backtracking-heavy
    full-sentence regex. Callers normally require at least two labels; the
    explicit-parent strike lane passes ``minimum_count=1`` because enacted
    singular forms carry the same parent-chain proof.
    """
    matches = tuple(_SEGMENT_RE.finditer(raw_text))
    if len(matches) < minimum_count or raw_text[: matches[0].start()].strip():
        return None
    for previous, current in zip(matches, matches[1:], strict=False):
        separator = raw_text[previous.end() : current.start()].strip().casefold()
        if separator not in {",", ",and", ", and", "and"}:
            return None
    if raw_text[matches[-1].end() :].strip():
        return None
    return tuple(match.group(1) for match in matches)


def _redesignate_paired_parent_shape_present(raw_text: str) -> bool:
    """Route an explicit paired-parent surface into its typed parser only.

    This is a prefilter, not replay authority.  It prevents the legacy generic
    pair normalizer from stripping the parent phrase and accidentally treating
    parent labels as child labels when the paired-parent parser later rejects a
    malformed count or list separator.
    """
    normalized = _strip_indenting_suffix(raw_text)
    head = _REDESIGNATE_PAIRED_PARENT_HEAD_RE.search(normalized)
    if head is None:
        return False
    of_matches = tuple(
        _REDESIGNATE_PAIRED_PARENT_OF_RE.finditer(normalized, head.end())
    )
    if len(of_matches) != 1:
        return False
    marker_matches = tuple(
        _REDESIGNATE_PAIRED_PARENT_AS_RE.finditer(
            normalized, of_matches[0].end()
        )
    )
    if len(marker_matches) != 1:
        return False
    return (
        _redesignate_label_list(
            normalized[of_matches[0].end() : marker_matches[0].start()]
        )
        is not None
    )


def _redesignate_paired_parent_context(
    raw_text: str, target: LegalAddress
) -> tuple[tuple[LegalAddress, LegalAddress], ...] | None:
    """Parse equal-sized child/parent/destination redesignation lists.

    The parent list is paired by source order with the child and destination
    lists.  This lane requires the enacted ``(as so redesignated)`` marker
    immediately after the parent list; without that witness a plural parent
    remains unresolved rather than being treated as a guessed cross-product.
    """
    normalized = _strip_indenting_suffix(raw_text)
    head = _REDESIGNATE_PAIRED_PARENT_HEAD_RE.search(normalized)
    if head is None:
        return None

    of_matches = tuple(
        _REDESIGNATE_PAIRED_PARENT_OF_RE.finditer(normalized, head.end())
    )
    if len(of_matches) != 1:
        return None
    of_match = of_matches[0]
    marker_matches = tuple(
        _REDESIGNATE_PAIRED_PARENT_AS_RE.finditer(normalized, of_match.end())
    )
    if len(marker_matches) != 1:
        return None
    marker = marker_matches[0]
    destination_text = normalized[marker.end() :].lstrip()
    destination_head = _REDESIGNATE_PAIRED_PARENT_DESTINATION_HEAD_RE.match(
        destination_text
    )
    if destination_head is None:
        return None
    respectively_matches = tuple(
        _REDESIGNATE_PAIRED_PARENT_RESPECTIVELY_RE.finditer(
            destination_text, destination_head.end()
        )
    )
    if len(respectively_matches) != 1:
        return None
    respectively = respectively_matches[0]
    trailing = destination_text[respectively.end() :].strip()
    if trailing not in {"", ".", ",", ";", "and", ". and", ", and", "; and"}:
        return None

    child_labels = _redesignate_label_list(
        normalized[head.end() : of_match.start()]
    )
    parent_labels = _redesignate_label_list(
        normalized[of_match.end() : marker.start()]
    )
    destination_label_text = destination_text[
        destination_head.end() : respectively.start()
    ].rstrip()
    if destination_label_text.endswith(","):
        destination_label_text = destination_label_text[:-1].rstrip()
    destination_labels = _redesignate_label_list(destination_label_text)
    if child_labels is None or parent_labels is None or destination_labels is None:
        return None
    if (
        len(child_labels) < 2
        or len(child_labels) != len(parent_labels)
        or len(child_labels) != len(destination_labels)
    ):
        return None
    child_kind = head.group("child_kind").lower()
    parent_kind = of_match.group("parent_kind").lower()
    destination_kind = destination_head.group("destination_kind").lower()
    pairs: list[tuple[LegalAddress, LegalAddress]] = []
    for child_label, parent_label, destination_label in zip(
        child_labels,
        parent_labels,
        destination_labels,
        strict=True,
    ):
        parent_path = (*target.path, (parent_kind, parent_label))
        pairs.append(
            (
                LegalAddress(path=(*parent_path, (child_kind, child_label))),
                LegalAddress(
                    path=(*parent_path, (destination_kind, destination_label))
                ),
            )
        )
    return tuple(pairs)


def _redesignate_each_parent_shape_present(raw_text: str) -> bool:
    """Route an explicit ``each of`` parent list into its typed parser."""
    normalized = _strip_indenting_suffix(raw_text)
    head = _REDESIGNATE_EACH_PARENT_HEAD_RE.search(normalized)
    if head is None:
        return False
    of_matches = tuple(
        _REDESIGNATE_EACH_PARENT_OF_RE.finditer(normalized, head.end())
    )
    if len(of_matches) != 1:
        return False
    marker_matches = tuple(
        _REDESIGNATE_EACH_PARENT_AS_RE.finditer(
            normalized, of_matches[0].end()
        )
    )
    if len(marker_matches) != 1:
        return False
    return (
        _redesignate_label_list(
            normalized[of_matches[0].end() : marker_matches[0].start()]
        )
        is not None
    )


def _redesignate_each_parent_context(
    raw_text: str, target: LegalAddress
) -> tuple[tuple[LegalAddress, LegalAddress], ...] | None:
    """Expand equal child/destination lists under every ``each of`` parent."""
    normalized = _strip_indenting_suffix(raw_text)
    head = _REDESIGNATE_EACH_PARENT_HEAD_RE.search(normalized)
    if head is None:
        return None
    of_matches = tuple(
        _REDESIGNATE_EACH_PARENT_OF_RE.finditer(normalized, head.end())
    )
    if len(of_matches) != 1:
        return None
    of_match = of_matches[0]
    marker_matches = tuple(
        _REDESIGNATE_EACH_PARENT_AS_RE.finditer(normalized, of_match.end())
    )
    if len(marker_matches) != 1:
        return None
    marker = marker_matches[0]
    destination_text = normalized[marker.end() :].lstrip()
    destination_head = _REDESIGNATE_PAIRED_PARENT_DESTINATION_HEAD_RE.match(
        destination_text
    )
    if destination_head is None:
        return None
    respectively_matches = tuple(
        _REDESIGNATE_PAIRED_PARENT_RESPECTIVELY_RE.finditer(
            destination_text, destination_head.end()
        )
    )
    if len(respectively_matches) != 1:
        return None
    respectively = respectively_matches[0]
    trailing = destination_text[respectively.end() :].strip()
    if trailing not in {"", ".", ",", ";", "and", ". and", ", and", "; and"}:
        return None

    child_labels = _redesignate_label_list(
        normalized[head.end() : of_match.start()]
    )
    parent_labels = _redesignate_label_list(
        normalized[of_match.end() : marker.start()]
    )
    destination_label_text = destination_text[
        destination_head.end() : respectively.start()
    ].rstrip()
    if destination_label_text.endswith(","):
        destination_label_text = destination_label_text[:-1].rstrip()
    destination_labels = _redesignate_label_list(destination_label_text)
    if child_labels is None or parent_labels is None or destination_labels is None:
        return None
    if len(child_labels) < 2 or len(child_labels) != len(destination_labels):
        return None

    child_kind = head.group("child_kind").lower()
    parent_kind = of_match.group("parent_kind").lower()
    destination_kind = destination_head.group("destination_kind").lower()
    pairs: list[tuple[LegalAddress, LegalAddress]] = []
    for parent_label in parent_labels:
        parent_path = (*target.path, (parent_kind, parent_label))
        for child_label, destination_label in zip(
            child_labels,
            destination_labels,
            strict=True,
        ):
            pairs.append(
                (
                    LegalAddress(path=(*parent_path, (child_kind, child_label))),
                    LegalAddress(
                        path=(*parent_path, (destination_kind, destination_label))
                    ),
                )
            )
    return tuple(pairs)


def _strip_redesignate_operand_descriptors(raw_text: str) -> str:
    """Remove bounded, source-witnessed descriptors from redesignation operands."""

    normalized = _REDESIGNATE_OPERAND_DESCRIPTOR_RE.sub(" ", raw_text)
    return _REDESIGNATE_FOLLOWING_DESCRIPTOR_RE.sub(" ", normalized)


def _redesignate_nested_compound(
    raw_text: str, target: LegalAddress
) -> tuple[tuple[LegalAddress, LegalAddress], ...] | None:
    """Parse the witnessed nested two-stage redesignation form.

    The first clause writes a two-level source with one noun (for example,
    ``subsection (b)(1)``).  Its inner level is *not* inferred from the label:
    the resolved target must end in the named outer pair followed by the named
    inner label.  The first migration therefore moves the exact target to the
    new subsection.  ``that subsection`` then refers to that new destination,
    so the second-stage source children are rooted there and the same typed
    migration chain can be projected by replay/timeline consumers.

    Missing target footing, mismatched parent kind, or unequal child lists stays
    unresolved.  No sibling or parent is admitted by a live-tree search.
    """
    normalized = _strip_redesignate_modifiers(raw_text).strip()
    if len(target.path) < 2:
        return None
    compound_prefilter = _REDESIGNATE_NESTED_COMPOUND_PREFILTER_RE.search(normalized)
    simple_prefilter = _REDESIGNATE_NESTED_SIMPLE_PREFILTER_RE.search(normalized)
    if compound_prefilter is None and simple_prefilter is not None:
        simple = _REDESIGNATE_NESTED_SIMPLE_RE.search(normalized)
        if simple is None:
            return None
        trailing = normalized[simple.end() :].strip()
        if trailing not in {"", ".", ",", ";", "and", ". and", ", and", "; and"}:
            return None
        outer_kind = simple.group("outer_kind").casefold()
        outer_label = simple.group("outer_label")
        inner_label = simple.group("inner_label")
        if target.path[-2] != (outer_kind, outer_label):
            return None
        if target.path[-1][1] != inner_label:
            return None
        destination_kind = simple.group("destination_kind").casefold()
        destination_label = simple.group("destination_label")
        destination = LegalAddress(
            path=target.path[:-2] + ((destination_kind, destination_label),)
        )
        return ((target, destination),)
    if _REDESIGNATE_NESTED_COMPOUND_PREFILTER_RE.search(normalized) is None:
        return None
    match = _REDESIGNATE_NESTED_COMPOUND_HEAD_RE.search(normalized)
    if match is None:
        return None
    parent_match = _REDESIGNATE_NESTED_COMPOUND_PARENT_RE.search(
        normalized,
        match.end(),
    )
    if parent_match is None:
        return None
    child_labels = _redesignate_label_list(
        normalized[match.end() : parent_match.start()]
    )
    destination_head = _REDESIGNATE_NESTED_COMPOUND_DESTINATION_HEAD_RE.match(
        normalized,
        parent_match.end(),
    )
    if destination_head is None:
        return None
    respectively_matches = tuple(
        _REDESIGNATE_NESTED_COMPOUND_RESPECTIVELY_RE.finditer(
            normalized,
            destination_head.end(),
        )
    )
    if len(respectively_matches) != 1:
        return None
    respectively = respectively_matches[0]
    destination_labels = _redesignate_label_list(
        normalized[destination_head.end() : respectively.start()].rstrip(" ,")
    )
    trailing = normalized[respectively.end() :].strip()
    if trailing not in {"", ".", ",", ";", "and", ". and", ", and", "; and"}:
        return None
    if child_labels is None or destination_labels is None:
        return None
    if len(child_labels) != len(destination_labels):
        return None

    outer_kind = match.group("outer_kind").casefold()
    outer_label = match.group("outer_label")
    inner_label = match.group("inner_label")
    if target.path[-2] != (outer_kind, outer_label):
        return None
    if target.path[-1][1] != inner_label:
        return None

    destination_kind = match.group("destination_kind").casefold()
    destination_label = match.group("destination_label")
    parent_kind = parent_match.group("parent_kind").casefold()
    if parent_kind != destination_kind:
        return None

    destination = LegalAddress(
        path=target.path[:-2] + ((destination_kind, destination_label),)
    )
    child_kind = match.group("child_kind").casefold()
    child_destination_kind = destination_head.group("child_destination_kind").casefold()
    pairs: list[tuple[LegalAddress, LegalAddress]] = [(target, destination)]
    for child_label, destination_child_label in zip(
        child_labels,
        destination_labels,
        strict=True,
    ):
        source_child = LegalAddress(
            path=destination.path + ((child_kind, child_label),)
        )
        destination_child = LegalAddress(
            path=destination.path
            + ((child_destination_kind, destination_child_label),)
        )
        pairs.append((source_child, destination_child))
    return tuple(pairs)


def _redesignate_compound_chain(
    raw_text: str, target: LegalAddress
) -> tuple[tuple[LegalAddress, LegalAddress], ...] | None:
    """Parse one explicit two-stage redesignation chain.

    The first paired relabel is parsed at the resolved target.  The second
    paired relabel must name exactly one ``of such <kind> (label)`` parent, and
    that parent must be the first destination from the first relabel.  Removing
    only that typed context makes the second parser run at the newly-created
    parent without broadening it to a sibling or to the enclosing section.

    This deliberately admits the witnessed chain shape only after all ordinary
    single-stage recognizers miss.  Missing, plural, or mismatched parent
    context remains a typed residual instead of being split into guessed ops.
    """
    normalized = _strip_indenting_suffix(raw_text)
    split_matches = tuple(_REDESIGNATE_COMPOUND_CHAIN_SPLIT_RE.finditer(normalized))
    if len(split_matches) != 1:
        return None
    split = split_matches[0]
    first_text = normalized[: split.start()].rstrip()
    second_text = "redesignating " + normalized[split.end() :].lstrip()
    first_pairs = _redesignate_pairs(first_text, target)
    if first_pairs is None or len(first_pairs) < 2:
        return None

    parent_matches = tuple(_REDESIGNATE_SUCH_PARENT_RE.finditer(second_text))
    if len(parent_matches) != 1:
        return None
    parent_match = parent_matches[0]
    if not second_text[parent_match.end() :].lstrip().startswith("as "):
        return None
    parent = (
        parent_match.group("kind").lower(),
        parent_match.group("label"),
    )
    first_destination = first_pairs[0][1]
    if not first_destination.path or first_destination.path[-1] != parent:
        return None

    second_text = (
        second_text[: parent_match.start()]
        + " "
        + second_text[parent_match.end() :]
    )
    second_pairs = _redesignate_pairs(second_text, first_destination)
    if second_pairs is None or len(second_pairs) != len(first_pairs):
        return None
    return (*first_pairs, *second_pairs)


def _expand_mixed_structural_operand_labels(
    operand_text: str,
    *,
    repeated_kind: str | None = None,
) -> tuple[tuple[str, ...], bool] | None:
    """Expand one typed mixed structural label/range operand list.

    The scanner accepts only parenthesised labels separated by ``,``/``and``
    or one bounded ``through`` range.  It deliberately does not infer a
    sequence from arbitrary prose: a range is delegated to the existing
    numeric/single-letter enumerator, and every other token must be a label or
    an explicit list separator.  The boolean reports whether this side used a
    range so the caller can keep the ordinary pair/range recognizers distinct.
    """
    matches = tuple(_SEGMENT_RE.finditer(operand_text))
    if not matches or operand_text[: matches[0].start()].strip():
        return None
    if operand_text[matches[-1].end() :].strip():
        return None

    list_separators = {",", ",and", ", and", "and"}
    if repeated_kind is not None:
        repeated = repeated_kind.casefold()
        list_separators.update(
            {
                f"and {repeated}",
                f"and {repeated}s",
                f", and {repeated}",
                f", and {repeated}s",
            }
        )
    labels: list[str] = []
    saw_range = False
    index = 0
    while index < len(matches):
        current = matches[index].group(1)
        if index + 1 == len(matches):
            labels.append(current)
            index += 1
            continue
        separator = " ".join(
            operand_text[matches[index].end() : matches[index + 1].start()].split()
        ).casefold()
        if separator == "through":
            expanded = _enumerate_structural_range_labels(
                current, matches[index + 1].group(1)
            )
            if expanded is None:
                return None
            labels.extend(expanded)
            saw_range = True
            index += 2
            if index < len(matches):
                after_range = " ".join(
                    operand_text[matches[index - 1].end() : matches[index].start()].split()
                ).casefold()
                if after_range not in list_separators:
                    return None
            continue
        if separator not in list_separators:
            return None
        labels.append(current)
        index += 1

    if not labels or len({label.casefold() for label in labels}) != len(labels):
        return None
    return tuple(labels), saw_range


def _redesignate_mixed_list(
    raw_text: str, target: LegalAddress
) -> tuple[tuple[LegalAddress, LegalAddress], ...] | None:
    """Parse a mixed range/list redesignation with explicit source-order proof.

    Source witness: PL 116-94 §§302(a)(3) and 1102(a)(1)(C).  Both clauses
    spell out ``respectively`` and pair a mixed source list with a mixed or
    contiguous destination list.  We admit the mapping only when both sides
    contain fully parsed labels, at least one bounded range, unique members,
    and equal expanded cardinality.  Any mismatch remains the typed
    ``unrecognized_redesignate_shape`` residual.
    """
    normalized = _strip_redesignate_modifiers(raw_text)
    head = _REDESIGNATE_MIXED_LIST_HEAD_RE.search(normalized)
    if head is None:
        return None
    remainder = normalized[head.end() :]
    destination = _REDESIGNATE_MIXED_LIST_AS_RE.search(remainder)
    if destination is None:
        return None
    from_result = _expand_mixed_structural_operand_labels(
        remainder[: destination.start()].strip().rstrip(" ,"),
        repeated_kind=head.group("from_kind"),
    )
    destination_tail = remainder[destination.end() :]
    respectively_at = destination_tail.casefold().rfind("respectively")
    if respectively_at < 0:
        return None
    to_result = _expand_mixed_structural_operand_labels(
        destination_tail[:respectively_at].rstrip(" ,"),
        repeated_kind=destination.group("to_kind"),
    )
    tail = " ".join(destination_tail[respectively_at:].split()).casefold()
    while True:
        previous = tail
        if tail.endswith(" and"):
            tail = tail[:-4].rstrip()
        while tail.endswith((".", ",", ";")):
            tail = tail[:-1].rstrip()
        if tail == previous:
            break
    if tail != "respectively":
        return None
    if from_result is None or to_result is None:
        return None
    from_labels, from_has_range = from_result
    to_labels, to_has_range = to_result
    if not (from_has_range or to_has_range) or len(from_labels) != len(to_labels):
        return None
    from_kind = head.group("from_kind").lower()
    to_kind = destination.group("to_kind").lower()
    return tuple(
        (
            LegalAddress(path=(*target.path, (from_kind, from_label))),
            LegalAddress(path=(*target.path, (to_kind, to_label))),
        )
        for from_label, to_label in zip(from_labels, to_labels, strict=True)
    )


def _redesignate_pairs(raw_text: str, target: LegalAddress) -> tuple[tuple[LegalAddress, LegalAddress], ...] | None:
    """Parse ``redesignating (a) and (b) as (c) and (d), respectively`` relabel.

    Handles any equal-length list of source and destination labels (two or more),
    including Oxford/comma forms such as ``(1), (2), and (3) as (a), (b), and (c)``.
    Returns a tuple of ``(from_addr, to_addr)`` pairs in source order, or ``None``
    when the form is not a listed non-contiguous redesignation. The source and
    destination kinds come from the prose (e.g. ``paragraphs`` -> ``paragraph``);
    mismatched kinds are honoured because the enacted text may change nesting level.

    Strips the ``and indenting [the margins] appropriately`` trailing clause
    before matching — it is a formatting directive, not a redesignation operand.
    """
    normalized = _strip_redesignate_modifiers(raw_text)
    m = _REDESIGNATE_PAIRS_RE.search(normalized)
    repeated = False
    if m is None:
        m = _REDESIGNATE_REPEATED_KIND_PAIRS_RE.search(normalized)
        if m is not None:
            # The parser core owns only the four typed operands.  Require the
            # remainder to be the same punctuation/``respectively`` tail that
            # the established pair recognizer admits; otherwise a compound or
            # partially matched sentence must remain a residual.
            tail = normalized[m.end() :].strip()
            if tail.startswith(","):
                tail = tail[1:].lstrip()
            if tail.casefold().startswith("respectively"):
                tail = tail[len("respectively") :].strip()
            if tail.startswith((".", ",", ";")):
                tail = tail[1:].strip()
            if tail.casefold() == "and":
                tail = ""
            if tail:
                m = None
            else:
                repeated = True
    if m is None:
        return None
    if repeated:
        from_kind = "clause"
        return (
            (
                LegalAddress(path=(*target.path, (from_kind, m.group("from_label_1")))),
                LegalAddress(path=(*target.path, (from_kind, m.group("to_label_1")))),
            ),
            (
                LegalAddress(path=(*target.path, (from_kind, m.group("from_label_2")))),
                LegalAddress(path=(*target.path, (from_kind, m.group("to_label_2")))),
            ),
        )
    from_kind = m.group("from_kind").lower()
    to_kind = m.group("to_kind").lower()
    from_labels = _SEGMENT_RE.findall(m.group("from_labels"))
    to_labels = _SEGMENT_RE.findall(m.group("to_labels"))
    if not from_labels or len(from_labels) != len(to_labels):
        return None
    pairs: list[tuple[LegalAddress, LegalAddress]] = []
    for from_label, to_label in zip(from_labels, to_labels, strict=True):
        pairs.append(
            (
                LegalAddress(path=(*target.path, (from_kind, from_label))),
                LegalAddress(path=(*target.path, (to_kind, to_label))),
            )
        )
    return tuple(pairs)


# Bare-numeral section labels (no parens) used in ``redesignating section N as
# section M`` — distinct from the paren-list ``_SEGMENT_RE`` used by the
# subsection/paragraph/... recognizers.
_SECTION_BARE_LABEL_RE = re.compile(r"\d{1,5}[A-Za-z]?")


def _redesignate_section_renumber(
    raw_text: str, target: LegalAddress
) -> tuple[tuple[LegalAddress, LegalAddress], ...] | None:
    """Parse ``redesignating section N as section M`` (single or multi-pair).

    Section-level renumbers use BARE numeral labels (no parentheses), unlike
    subsection/paragraph/... labels. Supports the single-pair form (one RENUMBER)
    and the ``respectively`` multi-pair form (``redesignating sections N1, N2, N3
    as sections M1, M2, M3, respectively``). The optional ``(N U.S.C. M)``
    parentheticals are stripped before label extraction (provenance annotations,
    not operands).

    Source/destination addresses are emitted at title-level because section
    numbers hang directly under the title root, NOT under a deeper target path
    (the resolved ``target`` may be the area-tree root, a chapter, or a sibling
    section context node — never the parent of the section being renumbered).

    Returns ``None`` when the form is not a section-level redesignation or when
    the from/to label lists have mismatched lengths.
    """
    m = _REDESIGNATE_SECTION_RENUMBER_RE.search(_strip_redesignate_modifiers(raw_text))
    if m is None:
        return None
    title_segments = tuple(p for p in target.path if p[0] == "title")
    if len(title_segments) != 1:
        return None
    title_path = title_segments[0]
    from_text = m.group("from_list")
    to_text = m.group("to_list")
    from_clean = re.sub(_USC_CITE, "", from_text)
    to_clean = re.sub(_USC_CITE, "", to_text)
    from_labels = _SECTION_BARE_LABEL_RE.findall(from_clean)
    to_labels = _SECTION_BARE_LABEL_RE.findall(to_clean)
    if not from_labels or len(from_labels) != len(to_labels):
        return None
    pairs: list[tuple[LegalAddress, LegalAddress]] = []
    for from_label, to_label in zip(from_labels, to_labels, strict=True):
        pairs.append(
            (
                LegalAddress(path=(title_path, ("section", from_label))),
                LegalAddress(path=(title_path, ("section", to_label))),
            )
        )
    return tuple(pairs)


def _redesignate_chapter_renumber(
    raw_text: str, target: LegalAddress
) -> tuple[tuple[LegalAddress, LegalAddress], ...] | None:
    """Parse singular or bounded paired chapter redesignations.

    Chapter labels are bare numerals with optional trailing letter (``106A``).
    A plural list is admitted only with equal, unique source/destination lists
    and the explicit ``respectively`` marker; source order is the enacted
    mapping. Addresses are emitted at title-level because chapters hang directly
    off the title root. Source witnesses: PL 108-375 §1074 (single) and
    PL 114-328 §1241(a)(1) (paired list).
    """
    normalized = _strip_redesignate_modifiers(raw_text)
    list_match = _REDESIGNATE_CHAPTER_LIST_RENUMBER_RE.search(normalized)
    if list_match is not None:
        from_labels = tuple(
            re.findall(_CHAPTER_LABEL_NUM, list_match.group("from_list"))
        )
        to_labels = tuple(re.findall(_CHAPTER_LABEL_NUM, list_match.group("to_list")))
        if (
            len(from_labels) < 2
            or len(from_labels) != len(to_labels)
            or len({label.casefold() for label in from_labels}) != len(from_labels)
            or len({label.casefold() for label in to_labels}) != len(to_labels)
        ):
            return None
    else:
        single_match = _REDESIGNATE_CHAPTER_RENUMBER_RE.search(normalized)
        if single_match is None:
            return None
        from_labels = (single_match.group("from_label"),)
        to_labels = (single_match.group("to_label"),)
    title_segments = tuple(p for p in target.path if p[0] == "title")
    if len(title_segments) != 1:
        return None
    title_path = title_segments[0]
    return tuple(
        (
            LegalAddress(path=(title_path, ("chapter", from_label))),
            LegalAddress(path=(title_path, ("chapter", to_label))),
        )
        for from_label, to_label in zip(from_labels, to_labels, strict=True)
    )


def _redesignate_subchapter_renumber(
    raw_text: str, target: LegalAddress
) -> tuple[LegalAddress, LegalAddress] | None:
    """Parse ``redesignating subchapter N as subchapter M``.

    Unlike chapter renumbering, the source unit is a child of the resolved
    chapter. Requiring ``target.leaf_kind() == "chapter"`` is the typed scope
    proof: it prevents a surface label from being appended beneath a section or
    title when the source did not identify its containing chapter. Source
    witness: PL 116-283 §8215(c)(1).
    """
    normalized = _strip_redesignate_modifiers(raw_text)
    m = _REDESIGNATE_SUBCHAPTER_RENUMBER_RE.search(normalized)
    if m is None or target.leaf_kind() != "chapter":
        return None
    # Keep the classifier body safety-simple and own the bounded structural
    # terminator here. A semantic tail such as ``and inserting ...`` therefore
    # cannot be admitted merely because its prefix matched the labels.
    tail = " ".join(normalized[m.end() :].split())
    if tail not in {
        "",
        ".",
        ",",
        ";",
        "and",
        ". and",
        ", and",
        "; and",
        ",and",
        ";and",
        ".and",
    }:
        return None
    if not target.path:
        return None
    return (
        LegalAddress(path=(*target.path, ("subchapter", m.group("from_label")))),
        LegalAddress(path=(*target.path, ("subchapter", m.group("to_label")))),
    )


def _redesignate_such_renumber(
    raw_text: str, target: LegalAddress
) -> tuple[LegalAddress, LegalAddress] | None:
    """Parse ``redesignating such <kind> as <kind> (label)`` renumber.

    The source unit is named by ``such <kind>`` — a back-reference to the
    just-discussed unit in the preceding clause. The from-address is the
    resolved ``target`` itself, but only when its leaf kind proves the named
    source kind. A parent-only target cannot authorize a child relabel: using
    it as the source would manufacture a destination such as
    ``title:10/subsection:b`` and silently drop the section scope. Source
    witnesses: PL 110-289 §1651 ``(E) by redesignating such subsection as
    subsection (b);`` (accepted exact-leaf form), and PL 116-283 §1846(e)(1)(A)
    (parent-only target held out).
    """
    m = _REDESIGNATE_SUCH_RENUMBER_RE.search(_strip_redesignate_modifiers(raw_text))
    if m is None:
        return None
    dst_kind = m.group("dst_kind").lower()
    dst_label = m.group("dst_label_p") or m.group("dst_label_s")
    if not dst_label:
        return None
    if not target.path:
        return None
    src_kind = m.group("src_kind").lower()
    if target.leaf_kind() != src_kind:
        return None
    # Source is the resolved target's leaf; we replace the leaf kind/label with
    # the new (dst_kind, dst_label). Keeping the parent path means an
    # (a)→(b) relabel lives at the same level as the source leaf, never
    # silently jumping up or down the address tree (§1.0 mutation boundary).
    from_addr = target
    to_addr = LegalAddress(path=(*target.path[:-1], (dst_kind, dst_label)))
    return from_addr, to_addr


# Group splitter for ``_REDESIGNATE_MULTI_KIND_PAIRS_RE``: a group is
# "<kind> <label-list>" where the kind word introduces a member of the same
# level. The kind word repeats for each group within a side.
_MULTI_KIND_GROUP_HEAD_RE = re.compile(
    rf"(?P<kind>{_KIND_WORDS})s?\s+", re.IGNORECASE
)


def _parse_multi_kind_groups(groups_text: str) -> list[tuple[str, list[str]]] | None:
    """Split a multi-kind from/to side into ``(kind, [labels])`` tuples.

    The groups are formed by walking the side text and partitioning at each
    kind-word start. E.g. ``"clauses (i) and (ii) and subclauses (I) and (II)"``
    yields ``[("clause", ["i", "ii"]), ("subclause", ["I", "II"])]``. Returns
    ``None`` on malformed input — the caller treats it as an unmatched shape.
    """
    # Walk the text and split at every kind-word start. We must avoid matching
    # the kind word as a substring of a longer word; the ``\b`` word-boundary
    # anchor handles this; the ``\s+`` after ensures a real kind word, not
    # parenthesised reference noise.
    starts: list[tuple[int, str]] = []
    for m in _MULTI_KIND_GROUP_HEAD_RE.finditer(groups_text):
        starts.append((m.start(), m.group("kind").lower()))
    if not starts:
        return None
    groups: list[tuple[str, list[str]]] = []
    for i, (start, kind) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else len(groups_text)
        segment = groups_text[start:end]
        labels = _SEGMENT_RE.findall(segment)
        if not labels:
            return None
        groups.append((kind, labels))
    return groups


def _redesignate_multi_kind_pairs(
    raw_text: str, target: LegalAddress
) -> tuple[tuple[LegalAddress, LegalAddress], ...] | None:
    """Parse a multi-kind compound pair relabel.

    Handles the shape ``redesignating <kind_a> (L1) and (L2) and <kind_b> (L3)
    and (L4) as <kind_c> (L5) and (L6) and <kind_d> (L7) and (L8), respectively``
    where the source and destination kinds cycle within a single instruction.
    The pairs are zipped by source position: each from-side (kind, label) is
    paired with the corresponding to-side (kind, label) in source order.

    Source witness: PL 108-136 §1073 "(A) by redesignating clauses (i) and (ii)
    and subclauses (I) and (II) as subclauses (I) and (II) and items (aa) and
    (bb), respectively;".

    Returns ``None`` when the form is not a multi-kind compound (i.e. single-kind
    pairs — let ``_redesignate_pairs`` handle that case).
    """
    m = _REDESIGNATE_MULTI_KIND_PAIRS_RE.search(_strip_redesignate_modifiers(raw_text))
    if m is None:
        return None
    from_groups = _parse_multi_kind_groups(m.group("from_groups"))
    to_groups = _parse_multi_kind_groups(m.group("to_groups"))
    if from_groups is None or to_groups is None:
        return None
    from_flat: list[tuple[str, str]] = []
    to_flat: list[tuple[str, str]] = []
    for kind, labels in from_groups:
        from_flat.extend((kind, label) for label in labels)
    for kind, labels in to_groups:
        to_flat.extend((kind, label) for label in labels)
    # Require >1 group on each side AND different kinds across groups —
    # single-kind pairs are owned by ``_redesignate_pairs``.
    if len(from_groups) < 2 or len(to_groups) < 2:
        return None
    if len(from_flat) != len(to_flat):
        return None
    pairs: list[tuple[LegalAddress, LegalAddress]] = []
    for (fk, fl), (tk, tl) in zip(from_flat, to_flat, strict=True):
        pairs.append(
            (
                LegalAddress(path=(*target.path, (fk, fl))),
                LegalAddress(path=(*target.path, (tk, tl))),
            )
        )
    return tuple(pairs)


# Detectors used by the dispatch to emit distinct witness_rule_ids when a
# compound instruction's prefixes were stripped before matching.
_ORDINAL_TIEBREAKER_DETECT_RE = re.compile(
    r"redesignating\s+(?:the\s+)?"
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+",
    re.IGNORECASE,
)
_REDESIGNATE_COMPOUND_CUT_DETECT_RE = re.compile(
    r"\s+and\s+(?:by\s+)?(?:inserting|transferring|adding|striking|renumbering|designating|amending)\b",
    re.IGNORECASE,
)


def _extract_redesignate_prefix(raw_text: str) -> tuple[str, bool]:
    """Cut a compound ``redesignating X AND <other-action> Y`` at the secondary
    action connector, returning just the leading ``redesignating X`` clause.

    Returns ``(prefix_text, was_cut)``. When ``was_cut`` is ``True`` the dispatch
    emits ``RULE_REDESIGNATE_COMPOUND_HELD_OUT`` so the held-out secondary clause
    stays visible (§1.8 — no unsupported lane disappears). The cut only fires
    when the secondary action is a *different* action family (insert/transferring/
    adding/striking/renumbering/designating/amending); a pure redesignate compound
    ("redesignating X and redesignating Y") is NOT cut.

    Source witness: PL 109-59 §4141 "(b) ... is amended by redesignating
    paragraphs (12) through (24) as paragraphs (14) through (26) and by
    inserting after paragraph (3) the following new paragraph:".
    """
    m = _REDESIGNATE_COMPOUND_CUT_RE.search(raw_text)
    if m is None:
        return raw_text, False
    prefix = raw_text[: m.start()].rstrip()
    # Re-attach a trailing period if the prefix now ends at the redesignate
    # operand tail — preserves the ``_STRUCTURAL_ACTION_TRAIL`` match shape
    # (the recognizers' regex requires ``[.,;]? and? $`` at end-of-string).
    return prefix, True


@dataclass(frozen=True, slots=True)
class _RedesignateInsertCompound:
    """Typed proof for the narrow vacate/reinsert redesignation family."""

    redesignate_prefix: str
    source_kind: str
    source_label: str
    destination_kind: str
    destination_label: str
    where: str
    anchor_kind: str
    anchor_label: str


def _redesignate_insert_compound(
    raw_text: str,
    *,
    payload_node: IRNode | None,
    address: LegalAddress,
) -> _RedesignateInsertCompound | None:
    """Admit a source-label reinsertion only after all typed witnesses agree.

    The surface recognizer identifies the compound connector; the address and
    typed payload still have to prove one same-kind source/destination pair and
    a payload whose leading label is exactly the vacated source label. Generic
    redesignate-plus-insert prose therefore remains on the held-out lane.
    """
    if payload_node is None or not payload_node.text:
        return None
    match = _REDESIGNATE_INSERT_COMPOUND_RE.search(raw_text)
    if match is None:
        return None
    source_kind = match.group("src_kind").lower()
    source_label = match.group("src_label")
    destination_kind = match.group("dst_kind").lower()
    destination_label = match.group("dst_label")
    anchor_kind = match.group("anchor_kind").lower()
    anchor_label = match.group("anchor_label")
    if not (
        source_kind == destination_kind == anchor_kind
        and source_kind in _USC_LEVELS
        and address.path
    ):
        return None
    payload_label = _leading_payload_label(payload_node.text)
    if payload_label is None or payload_label.casefold() != source_label.casefold():
        return None
    if address.path[-1] == (source_kind, source_label):
        host = address.parent()
    elif address.path[-1][0] == "section":
        host = address
    else:
        return None
    if host is None or anchor_label.casefold() == source_label.casefold():
        return None
    return _RedesignateInsertCompound(
        redesignate_prefix=raw_text[: match.start("secondary")].rstrip(),
        source_kind=source_kind,
        source_label=source_label,
        destination_kind=destination_kind,
        destination_label=destination_label,
        where=(match.group("where") or "after").lower(),
        anchor_kind=anchor_kind,
        anchor_label=anchor_label,
    )


@dataclass(frozen=True, slots=True)
class _InsertRedesignateCompound:
    """Typed proof for an insert followed by a sibling redesignation list."""

    pairs: tuple[tuple[LegalAddress, LegalAddress], ...]
    anchor: LegalAddress
    target: LegalAddress
    where: str


def _insert_redesignate_compound(
    raw_text: str,
    *,
    payload_node: IRNode | None,
    address: LegalAddress,
) -> _InsertRedesignateCompound | None:
    """Admit the witnessed insert-first compound only after both lanes agree.

    The source shape is "inserting after subsection (d) the following (and
    redesignating subsections (f) and (g) as subsections (g) and (h),
    respectively): <payload>". A balanced scan isolates the parenthetical;
    the canonical pair-list parser owns the redesignation operands, while the
    existing node-insert recognizer owns the anchor and payload placement.
    """
    if payload_node is None or not payload_node.text:
        return None
    node_match = _INSERT_NODE_AFTER_RE.search(raw_text)
    if node_match is None:
        return None
    marker = _INSERT_REDESIGNATE_PARENT_RE.search(raw_text, node_match.end())
    if marker is None or raw_text[node_match.end() : marker.start()].strip():
        return None

    depth = 0
    close: int | None = None
    scan_end = min(len(raw_text), marker.start() + 1200)
    for index in range(marker.start(), scan_end):
        char = raw_text[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                close = index
                break
            if depth < 0:
                return None
    if close is None:
        return None
    parenthetical = raw_text[marker.start() + 1 : close].strip()
    if not parenthetical.casefold().startswith("and redesignating "):
        return None
    redesignate_text = parenthetical[len("and ") :]
    pairs = _redesignate_pairs(redesignate_text, address)
    if pairs is None:
        return None

    anchor_kind = (node_match.group("kind") or "").lower()
    anchor_label = node_match.group("label_p") or node_match.group("label_s") or ""
    if anchor_kind not in _USC_LEVELS or not address.path:
        return None
    anchor = LegalAddress(path=(*address.path, (anchor_kind, anchor_label)))
    payload_label = _leading_payload_label(payload_node.text)
    if (
        payload_label is None
        or payload_label.casefold() == anchor_label.casefold()
        or any(
            source.path[:-1] != address.path
            or destination.path[:-1] != address.path
            or source.path[-1][0] != anchor_kind
            or destination.path[-1][0] != anchor_kind
            for source, destination in pairs
        )
    ):
        return None
    target = LegalAddress(path=(*address.path, (anchor_kind, payload_label)))
    return _InsertRedesignateCompound(
        pairs=pairs,
        anchor=anchor,
        target=target,
        where=(node_match.group("where") or "after").lower(),
    )


def _redesignate_table_pairs(
    unit_element: ET.Element,
    section_element: ET.Element,
) -> tuple[tuple[str, str], ...] | None:
    """Extract ``(before, after)`` section-number pairs from a sibling
    ``<xhtml:table>`` for the ``redesignating the sections as described in the
    table`` amendatory family.

    The instruction element (``unit``) lives at a sub-unit ID like
    ``/us/pl/115/282/tI/s103/b/1/A`` -- a subparagraph inside paragraph (1)
    inside subsection (b). The table lives in a SIBLING paragraph (e.g.
    ``/s103/b/2``) inside the SAME subsection ``b``. Walking up two segments
    of the unit identifier gives the parent subsection identifier; searching
    the section subtree for that subsection element scopes the table scan to
    the same parent (no cross-section leakage -- §1.1 no silent target
    hijacking).

    The table's columns are typically:
      1. ``Title X section number before redesignation``
      2. ``Section heading (provided for identification purposes only - not amended)``
      3. ``Title X section number after redesignation``

    Returns ``None`` when no data rows are extractable -- the caller falls
    through to ``UNLOWERED_FINDING_RULE_ID`` so the residual stays visible.

    Source witness: PL 115-282 §103(b) — title-14 sections 1, 2, 3, 652, 4, 5
    are redesignated to 101, 102, 103, 104, 105, 106 respectively in a 6-row
    table.
    """
    unit_id = unit_element.get("identifier")
    if not unit_id:
        return None
    parts = unit_id.rstrip("/").split("/")
    if len(parts) < 3:
        return None
    subsection_id = "/".join(parts[:-2])
    sub_el: ET.Element | None = None
    for e in section_element.iter():
        if e.get("identifier") == subsection_id:
            sub_el = e
            break
    if sub_el is None:
        return None
    pairs: list[tuple[str, str]] = []
    for tbl in sub_el.iter():
        if _localname(tbl.tag).lower() != "table":
            continue
        for tr in tbl.iter():
            if _localname(tr.tag).lower() != "tr":
                continue
            cells = [c for c in tr if _localname(c.tag).lower() in ("td", "th")]
            if not cells:
                continue
            # Header rows use <th> exclusively; data rows use <td>.
            if all(_localname(c.tag).lower() == "th" for c in cells):
                continue
            td_cells: list[ET.Element] = [
                c for c in cells if _localname(c.tag).lower() == "td"
            ]
            if len(td_cells) < 3:
                continue
            before = (td_cells[0].text or "").strip()
            after = (td_cells[2].text or "").strip()
            if before and after:
                pairs.append((before, after))
    return tuple(pairs) if pairs else None


# A quoted "add at the end" payload that OPENS with a new section / chapter head —
# "§ 2328. Mandatory forfeiture…", "CHAPTER 37—NONPOSTAL SERVICES", "SUBCHAPTER V…"
# — is a whole-new-unit CREATE, not an append to the inherited section's body. The
# leading curly/straight quote the USLM wraps the block in is allowed before the
# head. A bare "(a)"/"(1)" enumerator (a real subsection/paragraph append) does NOT
# match, so a legitimate add-at-end of section content is never mis-held-out.
_NEW_SECTION_PAYLOAD_HEAD_RE = re.compile(
    r'^\s*(?:["“]\s*)?(?:§+\s*\d|CHAPTER\s+\d|SUBCHAPTER\s+[IVXLC]|PART\s+[A-Z]\b)',
    re.IGNORECASE,
)

# Capture the leading "§ <num>. " of a replacement/insert payload so we can address a
# newly inserted section by its enacted section number rather than its parent
# container.  The number pattern mirrors the oracle-side catchline parser in
# :mod:`lawvm.us_federal.source_tree`; the optional leading quote mirrors the USLM
# quotedContent wrapper.
_SECTION_CATCHLINE_PREFIX_RE = re.compile(
    r'^\s*(?:["“]\s*)?\[?\s*§+\s*(?P<num>[0-9]+[A-Za-z]*(?:[-‐‑–][0-9]+[A-Za-z]*)?)\.\s*'
)


# Find each enacted section head inside a multi-section add-at-end payload so the
# single instruction can lower to one INSERT per new section.
_MULTI_SECTION_HEAD_RE = re.compile(
    r"§+\s*(?P<num>[0-9]+[A-Za-z]*(?:[-‐‑–][0-9]+[A-Za-z]*)?)\.\s*",
    re.IGNORECASE,
)


def _split_new_section_payload(payload_text: str) -> list[tuple[str, str]]:
    """Split a block like ``"§ 1181. ... § 1182. ..."`` into per-section slices.

    Returns ``[]`` when no ``§ <num>.`` heads are found, so the caller falls back to
    the existing residual/finding path. The returned slices preserve their leading
    catchline; the dry-run materializer strips the catchline by section number.
    """
    starts: list[tuple[int, str]] = []
    for m in _MULTI_SECTION_HEAD_RE.finditer(payload_text):
        starts.append((m.start(), m.group("num")))
    if not starts:
        return []
    slices: list[tuple[str, str]] = []
    end = len(payload_text)
    for idx, (start, num) in enumerate(starts):
        next_start = starts[idx + 1][0] if idx + 1 < len(starts) else end
        section_payload = payload_text[start:next_start].strip()
        # Drop a trailing sentence-final quote that wraps the whole quotedContent.
        if section_payload and section_payload[-1] in '"”':
            section_payload = section_payload[:-1].rstrip()
        # Discard a leading wrapper quote if the body is independently quoted.
        if section_payload and section_payload[0] in '"“':
            rest = section_payload[1:].lstrip()
            if rest.startswith("§"):
                section_payload = rest
        slices.append((num, section_payload))
    return slices


def _single_typed_new_section_payload(
    payload_node: IRNode | None,
) -> tuple[str, IRNode] | None:
    """Return one source-owned section payload when its catchline is typed.

    Some USLM quoted sections carry a ``<section><num value=...>`` child whose
    flattened ``§ <num>`` catchline has no terminal period.  The text splitter
    intentionally does not guess that boundary.  When the quoted-content
    carrier exposes exactly one structural section child, that child owns the
    identity and body boundary, so the lowerer may create the section INSERT
    without re-deriving either fact from prose (AGENTS.md §1.11/§1.12).

    Heterogeneous or multi-child payloads return ``None``; they remain on the
    existing residual lane until a family-specific structural proof exists.
    """
    if payload_node is None or len(payload_node.children) != 1:
        return None
    candidate = payload_node.text.lstrip()
    if candidate[:1] in {'"', "“"}:
        candidate = candidate[1:].lstrip()
    # A nested Statutes-at-Large ``SEC. N`` child can be structurally typed too,
    # but its number is not the codified USC section identity.  Only a payload
    # whose own head is the USC ``§`` form may cross this section-creation seam;
    # part/chapter/table containers stay on their registered residual lanes.
    if not candidate.startswith("§"):
        return None
    child = payload_node.children[0]
    if (
        child.kind is not IRNodeKind.SECTION
        or not child.label
        or not child.text
    ):
        return None
    return child.label, payload_node


def _payload_opens_new_section(payload_text: str) -> bool:
    """True when an add-at-end payload opens with a new section/chapter/part head."""
    return _NEW_SECTION_PAYLOAD_HEAD_RE.match(payload_text or "") is not None


def _new_section_number_from_payload(payload_text: str) -> str | None:
    """Return the new section number from a payload catchline (``§ 111. ...``), or None."""
    m = _SECTION_CATCHLINE_PREFIX_RE.match(payload_text or "")
    return m.group("num") if m is not None else None


def _leading_payload_label(payload_text: str) -> str | None:
    """Return a structural sibling label at the start of a typed insert payload.

    Node-insert payloads are already owned by the parsed ``IRNode``. Reading
    only its leading enumerator is structural elaboration, not a raw-text replay
    fallback: the source's node kind comes from the typed anchor and the payload
    supplies the new sibling's label. Wrapper quotes emitted by USLM are
    presentation noise and are peeled before the label check.
    """
    candidate = (payload_text or "").lstrip()
    if candidate[:1] in {'"', "“"}:
        candidate = candidate[1:].lstrip()
    match = _SEGMENT_RE.match(candidate)
    return match.group(1) if match is not None else None


def _instruction_target_scope_text(
    source_unit: ET.Element | None,
    raw_text: str,
) -> str:
    """Return the typed operative chapeau used for target-scope refinement.

    A flat USLM instruction is carried on a ``<section>`` whose ``<num>`` and
    ``<heading>`` are editorial catchline text before the operative ``<content>``.
    Target prose such as ``Subsection (f) of section 2484 ... is amended`` starts
    in that content element; feeding the flattened section text to the singular
    scope recognizer hides the explicit child behind ``SEC. N. HEADING.``. Read
    only the first direct content carrier when the typed source exposes one, and
    retain the flattened witness as the conservative fallback for malformed XML.
    A nested unit is narrowed to that direct content only for the source-owned
    case where a quoted editorial heading precedes a ``of such title`` relative
    section head; broad content replacement would discard enclosing scope evidence.
    """
    if source_unit is None:
        return raw_text
    content = next(
        (
            child
            for child in source_unit
            if _localname(child.tag) == "content"
        ),
        None,
    )
    if content is None:
        return raw_text
    if _localname(source_unit.tag) != "section":
        # Nested units normally need their flattened chapeau/ancestor context.
        # Narrow only when a typed direct-content target is visibly hidden behind
        # an earlier editorial quote (the real ``“Exchange System”.—Section
        # 2481(a) of such title`` shape).  Match the same section/segments on both
        # projections before admitting this source-owned target witness; a quote
        # inside a payload cannot authorize a new target.
        content_text = _unquoted_instruction_text(content, "")
        if content_text:
            content_relative = _RELATIVE_PROSE_TARGET_RE.search(content_text)
            raw_relative = _RELATIVE_PROSE_TARGET_RE.search(raw_text)
            first_quote = min(
                (position for position in (raw_text.find("“"), raw_text.find('"')) if position >= 0),
                default=-1,
            )
            hidden_relative = (
                content_relative is not None
                and raw_relative is not None
                and first_quote >= 0
                and raw_relative.start() > first_quote
                and content_relative.group("section") == raw_relative.group("section")
                and (content_relative.group("segments") or "")
                == (raw_relative.group("segments") or "")
                and (
                    "of such title" in content_relative.group(0).casefold()
                    or "of such code" in content_relative.group(0).casefold()
                )
            )
            if hidden_relative:
                return content_text
        return raw_text
    content_text = _text_of(content)
    return content_text if content_text.strip() else raw_text


def _lower_instruction(
    *,
    statute_id: str,
    enacted: str,
    instruction_id: str,
    sequence: int,
    target_phrase: str,
    target_href: str,
    raw_text: str,
    effective_text: str = "",
    applicability_scope: _ApplicabilityAtEnactmentScope | None = None,
    expires_text: str = "",
    quoted: list[str],
    actions: list[str],
    payload_node: IRNode | None,
    source_unit: ET.Element | None = None,
    inherited_address: LegalAddress | None = None,
    sibling_title_scope: LegalAddress | None = None,
    inherited_via_classification: bool = False,
    inherited_via_sibling_title: bool = False,
    inherited_via_prior_sibling: bool = False,
    prior_sibling_target_ambiguous: bool = False,
    paragraph_heading_body_source_witness: bool = False,
    definition_body_source_target: LegalAddress | None = None,
    scope_text: str = "",
    plaw_title_scope: str = "",
    proof_title: str = "11",
    table_redesignate_pairs: tuple[tuple[str, str], ...] = (),
    classification_index: Any = None,
    cross_act_effective_dates: Mapping[tuple[str, str], str] | None = None,
    codification_body_payloads: Mapping[str, USCodificationBodyPayload] | None = None,
) -> USAmendmentInstruction:
    # The section-level applicability recognizer deliberately suppresses the
    # sibling heading from ``effective_text``.  Keep the ordinary leaf prose as
    # the parser input, and only expose the observation when no concrete/future
    # effective date was found on the leaf itself.
    applicability_scope_applied = applicability_scope is not None and not effective_text
    effective_scope_text = raw_text if applicability_scope_applied else effective_text or raw_text
    has_conditional_no_force_scope = (
        _NO_FORCE_EFFECT_SCOPE_RE.search(effective_scope_text) is not None
    )
    effective = _parse_effective_date(
        effective_scope_text,
        enacted,
        cross_act_effective_dates,
    )
    effective_after_match = _EFFECTIVE_OR_TAKE_EFFECT_AFTER_RE.search(
        effective_scope_text
    )
    effective_as_of_after_enactment = (
        effective != ""
        and effective_after_match is not None
        and effective_after_match.group(0).casefold().startswith("effective as of")
    )
    if effective:
        applicability_scope_applied = False
    cross_act_effective_date = _cross_act_effective_date(
        effective_scope_text,
        cross_act_effective_dates,
    )
    has_cross_act_effective_condition = bool(
        _cross_act_effective_date_matches(effective_scope_text)
    )
    has_local_effective_date_reference = (
        _LOCAL_EFFECTIVE_DATE_REFERENCE_RE.search(effective_scope_text) is not None
    )
    expires = _parse_sunset_expiry(expires_text or raw_text, enacted)
    # An effective-date scope was recognized (ancestor or sibling) but could not be
    # reduced to a concrete ISO date.  Mark the operation as pending a condition
    # rather than defaulting to the enactment date, which would make a future-
    # conditional amendment look immediately in force.
    legal_status = (
        PENDING_CONDITION_STATUS
        if (
            effective_text
            or has_conditional_no_force_scope
            or has_cross_act_effective_condition
            or has_local_effective_date_reference
        )
        and not effective
        else COMMENCED_STATUS
    )
    source = OperationSource(
        statute_id=statute_id,
        enacted=enacted,
        effective=effective,
        expires=expires,
        raw_text=raw_text,
        legal_status=legal_status,
    )
    target_scope_text = _instruction_target_scope_text(source_unit, raw_text)
    address, resolution_status = _resolve_target(
        target_phrase,
        target_href,
        raw_text=target_scope_text,
        inherited_address=inherited_address,
        sibling_title_scope=sibling_title_scope,
        plaw_title_scope=plaw_title_scope,
        classification_index=classification_index,
        instruction_id=instruction_id,
        statute_id=statute_id,
        inherited_via_prior_sibling=inherited_via_prior_sibling,
    )
    amend_to_read_typed_child_scope: _AmendToReadTypedChildScope | None = None
    sentence_parent_scope_applied = False
    if address is not None:
        # A nested leaf may inherit the enclosing section from a sibling/ref
        # lane while the intermediate chapeau owns the child scope (for example,
        # ``Subsection (e)(2) of such section is amended—``).  The scope carrier
        # is typed source structure; apply only its proven singular chain and
        # never broaden or overwrite a conflicting same-level target.  The full
        # target-scope witness is also checked for heading clauses such as
        # ``The heading for subsection (c) of such section ...``; quoted operands
        # remain excluded by the typed scope parser.
        for scope_candidate in (scope_text, target_scope_text):
            if scope_candidate:
                address, _ = _refine_with_explicit_subunit_scope(
                    address, scope_candidate
                )
                address, sentence_scope_applied = _refine_with_sentence_parent_scope(
                    address, scope_candidate
                )
                sentence_parent_scope_applied = (
                    sentence_parent_scope_applied or sentence_scope_applied
                )
        if set(actions) == {"amend"}:
            address, amend_to_read_typed_child_scope = (
                _amend_to_read_typed_child_scope(
                    address,
                    source_unit=source_unit,
                    raw_text=raw_text,
                    payload_node=payload_node,
                )
            )
    raw_scope_prefix = (
        re.split(r'["“]', target_scope_text, maxsplit=1)[0]
        if target_scope_text
        else ""
    )
    relative_plural_target = False
    relative_match = _RELATIVE_PROSE_TARGET_RE.search(raw_scope_prefix)
    if relative_match is not None:
        relative_plural_target = (
            relative_match.group("section_word").casefold() == "sections"
        )
    explicit_scope_provenance = (
        (RULE_EXPLICIT_SUBUNIT_SCOPE,)
        if _parse_explicit_subunit_scope(target_scope_text) is not None
        or _parse_explicit_subunit_scope(scope_text) is not None
        or _ADD_AT_END_SUBUNIT_ANCHOR_RE.search(target_scope_text) is not None
        or _ADD_AT_END_SUBUNIT_ANCHOR_RE.search(scope_text) is not None
        or _ADD_AT_END_PUNCT_SUBUNIT_SCOPE_RE.search(target_scope_text) is not None
        or _ADD_AT_END_PUNCT_SUBUNIT_SCOPE_RE.search(scope_text) is not None
        or _has_direct_singular_subunit_anchor(raw_scope_prefix)
        else ()
    )
    family = _classify_action(actions, raw_text)
    codification_reference = _parse_codification_text_reference(
        raw_text,
        source_instruction_id=instruction_id,
    )
    codification_payload = (
        codification_body_payloads.get(instruction_id)
        if codification_reference is not None and codification_body_payloads is not None
        else None
    )
    codification_rule_active = False
    if codification_reference is not None:
        codification_matches = (
            codification_payload is not None
            and codification_payload.source_instruction_id == instruction_id
            and codification_payload.source_statute_id == statute_id
            and codification_payload.underlying_statute_id
            == codification_reference.underlying_statute_id
            and codification_payload.underlying_section.casefold()
            == codification_reference.underlying_section.casefold()
            and codification_payload.first_subsection.casefold()
            == codification_reference.first_subsection.casefold()
            and codification_payload.last_subsection.casefold()
            == codification_reference.last_subsection.casefold()
            and codification_payload.payload_section.casefold()
            == codification_reference.new_section.casefold()
            and codification_payload.rule_id
            == RULE_CODIFICATION_TEXT_FROM_UNDERLYING_ACT
        )
        if codification_matches:
            assert codification_payload is not None
            payload_node = codification_payload.payload
            codification_rule_active = True
        else:
            family = "codification_body_unavailable"
    flat_section_paragraph_scope = (
        _flat_section_paragraph_amend_to_read(source_unit)
        if source_unit is not None
        and _localname(source_unit.tag) == "section"
        else None
    )
    amend_to_read_classifier_provenance: tuple[str, ...] = ()
    # ``_classify_action`` normally uses the prose before the first quote as its
    # action prefix.  A quoted Act title can precede the action verb, however,
    # so that prefix ends too early (PL 116-94 §212(a)(3)(D): ``Act entitled
    # “...” ... is amended to read ...``).  Re-run only this one family against
    # the parsed source prose with typed quoted operands removed; a sole typed
    # ``amend`` action plus the unquoted ``amended to read`` chapeau is enough to
    # route into the existing payload/target proof.  Payload text cannot trigger
    # this lane because ``_unquoted_instruction_text`` drops its container.
    if (
        family == "unknown"
        and set(actions) == {"amend"}
        and _AMENDED_TO_READ_RE.search(
            _unquoted_instruction_text(source_unit, raw_text)
        )
        is not None
    ):
        family = "amend_to_read"
        amend_to_read_classifier_provenance = (
            RULE_AMEND_TO_READ_QUOTED_TARGET_PREFIX,
        )
    # ``is amended as follows`` is not the same classifier family as the
    # established ``to read as follows`` chapeau.  Route it only when the
    # typed payload/target recognizer proves a single matching structural child;
    # otherwise keep the generic residual (a list or an untyped payload cannot
    # authorize a whole-node REPLACE).
    if family == "unknown" and address is not None and _structural_amend_as_follows_witness(
        actions=actions,
        raw_text=raw_text,
        address=address,
        payload_node=payload_node,
    ):
        family = "amend_as_follows"

    def _finding(rule_id: str, message: str) -> USAmendatoryFinding:
        return USAmendatoryFinding(
            rule_id=rule_id,
            message=message,
            statute_id=statute_id,
            instruction_id=instruction_id,
            target_phrase=target_phrase,
            target_href=target_href,
            raw_text=raw_text,
        )

    # Target gate: never hijack. Unresolved target → unsupported finding.
    if address is None:
        unresolved_rule = (
            PRIOR_SIBLING_TARGET_AMBIGUOUS_FINDING_RULE_ID
            if prior_sibling_target_ambiguous
            else NAMED_ACT_SUBUNIT_SCOPE_UNPROVEN_FINDING_RULE_ID
            if resolution_status == "named_act_subunit_unproven"
            else NAMED_ACT_TARGET_UNRESOLVED_FINDING_RULE_ID
            if resolution_status == "named_act_unresolved"
            else TARGET_UNRESOLVED_FINDING_RULE_ID
        )
        unresolved_message = (
            "prior amendatory siblings name conflicting USC targets for the source "
            "'Such section' branch; target selection remains unresolved"
            if prior_sibling_target_ambiguous
            else (
                "named Act Table III mapping proves only the Act section root; the "
                "separately stated structural child scope lacks an exact "
                "codification witness and was held out"
            )
            if resolution_status == "named_act_subunit_unproven"
            else (
                "named Act section could not be proven as a codified USC body; "
                "the amending Public Law's classification row was not used as a "
                "fallback target"
            )
            if resolution_status == "named_act_unresolved"
            else (
                f"could not resolve amendment target for {family!r} instruction "
                f"(phrase={target_phrase!r}, href={target_href!r})"
            )
        )
        finding = _finding(
            unresolved_rule,
            unresolved_message,
        )
        return USAmendmentInstruction(
            instruction_id=instruction_id,
            instruction_status=USInstructionStatus.UNSUPPORTED,
            witness_rule_id=unresolved_rule,
            action=family,
            target_phrase=target_phrase,
            target_href=target_href,
            finding=finding,
            parse_witness=ParseWitness(rule_id=unresolved_rule),
            raw_text=raw_text,
        )

    assert address is not None

    # Off-proof-title targets are resolvable but out of this surface's scope; record
    # them as needs_review rather than emit a candidate into the wrong corpus. The
    # proof title is threaded by the caller (default "11" preserves the original
    # Title-11-only surface; non-Title-11 benchmarks like the Title 42 ACA window
    # pass their actual proof title so on-title ops are not mis-flagged as
    # out-of-scope and produce misleading finding noise).
    if address.path and address.path[0] == ("title", proof_title):
        on_title_11 = True
    else:
        on_title_11 = False

    op: LegalOperation | None = None
    extra_ops: list[LegalOperation] = []
    payload_structural_quote_normalized = False
    witness_rule_id = UNRECOGNIZED_AMENDATORY_FORM_FINDING_RULE_ID
    status = USInstructionStatus.UNSUPPORTED
    finding: USAmendatoryFinding | None = None

    # Tagged provenance suffix for target resolutions that used a non-local source
    # lane (currently the PLAW metadata title fallback). Appended to all operations
    # built by this instruction so the title-supply mechanism is visible.
    _metadata_provenance = (
        (TARGET_TITLE_FROM_PLAW_METADATA,)
        if resolution_status in {"metadata_title", "metadata_bare_section_strike"}
        else ()
    ) + ((RULE_RELATIVE_PLURAL_SECTION_TARGET,) if relative_plural_target else ())
    (
        undesignated_occurrence,
        undesignated_occurrence_mode,
        has_undesignated_occurrence,
    ) = _undesignated_paragraph_occurrence(raw_text, scope_text)
    explicit_text_occurrence = _explicit_text_occurrence(raw_text, scope_text)
    definition_body_anchor_source_witness = (
        definition_body_source_target is not None
        and address == definition_body_source_target
        and family == "strike_insert"
        and len(quoted) >= 2
    )
    definition_body_anchor_rule_active = (
        definition_body_anchor_source_witness
        and len(quoted[0].split()) >= 2
    )

    def _definition_body_anchor(match_text: str) -> bool:
        # The definition witness owns only the first typed OLD operand of a
        # strike/insert pair.  Other quoted operands in the same paragraph
        # (including a later ``before`` anchor) retain ordinary occurrence
        # semantics and cannot inherit this rule by proximity.
        return (
            definition_body_anchor_rule_active
            and bool(quoted)
            and match_text == quoted[0]
        )

    def _text_selector(
        match_text: str,
        *,
        end_match_text: str | None = None,
        each_place: bool | None = None,
        occurrence: int | None = None,
    ) -> TextSelector:
        each = _is_each_place_instruction(raw_text) if each_place is None else each_place
        if each:
            return TextSelector(
                match_text=match_text,
                occurrence=-1,
                end_match_text=end_match_text,
            )
        if occurrence is None and explicit_text_occurrence is not None:
            return TextSelector(
                match_text=match_text,
                occurrence=explicit_text_occurrence.occurrence,
                end_match_text=end_match_text,
                occurrence_mode=explicit_text_occurrence.occurrence_mode,
            )
        if occurrence is None and _definition_body_anchor(match_text):
            return TextSelector(
                match_text=match_text,
                occurrence=1,
                end_match_text=end_match_text,
            )
        return TextSelector(
            match_text=match_text,
            occurrence=undesignated_occurrence if occurrence is None else occurrence,
            end_match_text=end_match_text,
            occurrence_mode=undesignated_occurrence_mode,
        )

    def _selector_provenance(extra: tuple[str, ...] = ()) -> tuple[str, ...]:
        provenance = extra
        if has_undesignated_occurrence:
            provenance = (*provenance, UNDESIGNATED_PARAGRAPH_OCCURRENCE_PROVENANCE)
        if explicit_text_occurrence is not None:
            provenance = (*provenance, EXPLICIT_TEXT_OCCURRENCE_PROVENANCE)
        if definition_body_anchor_rule_active:
            provenance = (*provenance, DEFINITION_BODY_ANCHOR_OCCURRENCE_PROVENANCE)
        if _is_each_place_instruction(raw_text):
            provenance = (*provenance, EACH_PLACE_APPLIES_RULE_ID)
        return provenance

    def _make_op(
        action: StructuralAction,
        *,
        rule_id: str,
        operation_id: str | None = None,
        payload: IRNode | None = None,
        anchor: LegalAddress | None = None,
        destination: LegalAddress | None = None,
        text_patch: TextPatchSpec | None = None,
        target: LegalAddress | None = None,
        extra_provenance_tags: tuple[str, ...] = (),
    ) -> LegalOperation:
        provenance: list[str] = [
            "us_amendatory",
            f"target_resolution:{resolution_status}",
        ]
        if inherited_via_classification:
            provenance.append(TARGET_TITLE_FROM_SECTION_CLASSIFICATION)
        if resolution_status in {"metadata_title", "metadata_bare_section_strike"}:
            provenance.append(TARGET_TITLE_FROM_PLAW_METADATA)
        if resolution_status == "sibling_title_relative":
            provenance.append(RULE_RELATIVE_SIBLING_TITLE_SCOPE)
        if resolution_status == "container_relative_prose":
            provenance.append(RULE_RELATIVE_CONTAINER_TITLE_SCOPE)
        if inherited_via_sibling_title:
            provenance.append(RULE_RELATIVE_SIBLING_TITLE_SCOPE)
        if inherited_via_prior_sibling:
            provenance.append(RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING)
        if cross_act_effective_date:
            provenance.append(RULE_CROSS_ACT_EFFECTIVE_DATE_RESOLVED)
        if codification_rule_active:
            provenance.append(RULE_CODIFICATION_TEXT_FROM_UNDERLYING_ACT)
        if applicability_scope_applied:
            provenance.append(APPLICABILITY_AT_ENACTMENT_RULE_ID)
        if has_conditional_no_force_scope:
            provenance.append(CONDITIONAL_NO_FORCE_EFFECT_SCOPE_RULE_ID)
        if _SUBSECTION_EFFECTIVE_SCOPE_RE.search(effective_scope_text) is not None:
            provenance.append(RULE_SIBLING_SUBSECTION_EFFECTIVE_SCOPE)
        if relative_plural_target:
            provenance.append(RULE_RELATIVE_PLURAL_SECTION_TARGET)
        if roman_subunit_explicit_scope:
            provenance.append(RULE_ROMAN_SUBUNIT_EXPLICIT_SCOPE)
        if flat_section_paragraph_scope is not None:
            provenance.append(RULE_FLAT_SECTION_PARAGRAPH_AMEND_TO_READ)
        return LegalOperation(
            op_id=operation_id or instruction_id,
            sequence=sequence,
            action=action,
            target=target if target is not None else address,
            payload=payload,
            anchor=anchor,
            destination=destination,
            source=source,
            text_patch=text_patch,
            witness_rule_id=rule_id,
            provenance_tags=(*provenance, *extra_provenance_tags),
        )

    # A PRECISE-text strike (a quoted match_text, not a whole-node operand) is
    # located by its match_text, not by its sub-section node. When the target's
    # leading sub-section letter is a roman-form letter the source-tree split flags
    # as ambiguous (and may duplicate, e.g. ``10 U.S.C. 284(i)(3)``), scope the
    # strike to the section so the dry-run anchors on the unique match_text instead
    # of risking a locate onto the phantom duplicate node. Whole-node ops keep the
    # full ladder path (they genuinely need the located node). This trades nothing:
    # the precise quoted string is the strike's real, unambiguous anchor.
    roman_subunit_explicit_scope = _has_explicit_subunit_scope_witness(
        address,
        (scope_text, target_scope_text),
    )
    _text_strike_target = (
        _section_scoped(address)
        if _has_roman_ambiguous_subsection_head(address)
        and not roman_subunit_explicit_scope
        else None
    )
    compound_punctuation_inserts = _parse_compound_punctuation_inserts(source_unit)
    compound_punctuation_candidate = _compound_punctuation_insert_candidate(source_unit)
    inverted_tail_match = _INVERTED_TAIL_STRIKE_RE.search(raw_text)
    inverted_tail_anchor_match = _INVERTED_TAIL_STRIKE_ANCHOR_RE.search(raw_text)
    inverted_tail = _parse_inverted_tail_strike_insert(inverted_tail_match, quoted)

    if family == "codification_body_unavailable":
        finding = _finding(
            CODIFICATION_TEXT_FROM_UNDERLYING_ACT_UNAVAILABLE_FINDING_RULE_ID,
            "codification clause names an underlying Public Law subsection range, "
            "but the exact cited source payload was unavailable or mismatched; "
            "held out rather than replaying a catchline-only insert; "
            f"witness={raw_text[:400]!r}",
        )
    elif _HEADING_CAPITALIZATION_RE.search(raw_text) is not None:
        # ``the heading of section N ... is amended by capitalizing ...`` edits
        # the heading surface, which is outside the statutory body text owned by
        # this section-level dry-run. Preserve the source clause as a typed
        # residual rather than treating its word list as a body replacement.
        finding = _finding(
            HEADING_CAPITALIZATION_FINDING_RULE_ID,
            "heading capitalization is not section-representable; held out "
            "rather than applying its word-level edit to statutory text",
        )
    elif _HEADING_INSERT_RE.search(raw_text) is not None:
        # ``the heading of such section is amended by inserting ...`` edits the
        # heading surface, which is outside the statutory body text owned by this
        # dry-run.  Preserve the source clause as a typed residual rather than
        # letting the generic insert-after parser patch the first matching body
        # phrase and duplicate the enacted change.
        finding = _finding(
            HEADING_INSERT_FINDING_RULE_ID,
            "heading-only insert is not section-representable; held out rather "
            "than applying its operand to statutory text",
        )
    elif _IN_HEADING_INSERT_RE.search(raw_text) is not None:
        # Statutes-at-Large also publish the compact ``in the section heading,
        # by inserting ...`` spelling.  It has the same heading-only ownership
        # boundary as the longer ``heading of such section`` form; do not let
        # the generic anchor parser apply the heading operand to the first body
        # occurrence.
        finding = _finding(
            HEADING_INSERT_FINDING_RULE_ID,
            "heading-only insert is not section-representable; held out rather "
            "than applying its operand to statutory text",
        )
    elif compound_punctuation_inserts is not None:
        # A parent source clause may contain several direct child items, each
        # owning one punctuation-word insertion.  The child action/quotedText
        # carriers are the semantic proof; source order is the enacted order,
        # and the final instruction epilogue stamps one atomic group over all
        # members.  Do not let the generic two-quoted-operand branch swap two
        # anchors into one unrelated phrase replacement.
        members: list[LegalOperation] = []
        for edit in compound_punctuation_inserts:
            replacement = (
                _join_insert_before(edit.anchor, edit.punctuation)
                if edit.where == "before"
                else _join_insert_after(edit.anchor, edit.punctuation)
            )
            members.append(
                _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_COMPOUND_PUNCTUATION_INSERT,
                    operation_id=f"{instruction_id}#{edit.operation_suffix}",
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(edit.anchor),
                        replacement=replacement,
                    ),
                    extra_provenance_tags=_selector_provenance(
                        (
                            RULE_COMPOUND_PUNCTUATION_INSERT,
                            RULE_INSERT_PUNCT_WORD_ANCHOR,
                        )
                    ),
                )
            )
        op = members[0]
        extra_ops.extend(members[1:])
        witness_rule_id = RULE_COMPOUND_PUNCTUATION_INSERT
    elif compound_punctuation_candidate:
        finding = _finding(
            COMPOUND_PUNCTUATION_INSERT_FINDING_RULE_ID,
            "compound punctuation insertion carried multiple direct source "
            "children, but every child did not prove one typed quoted anchor and "
            "punctuation-word operand; held out rather than swapping anchors",
        )
    elif family == "strike_insert" and _STRIKE_PUNCT_WORD_ANCHOR_RE.search(raw_text) is not None:
        # The punctuation-anchor parser found a recognizable prefix, but its
        # deterministic suffix check rejected the instruction because another
        # action follows.  Keep the whole compound visible rather than letting
        # the generic two-quoted swap consume only the first clause.
        finding = _finding(
            STRIKE_PUNCT_WORD_ANCHOR_COMPOUND_FINDING_RULE_ID,
            "punctuation-word anchor is followed by another action clause; "
            "the compound is held out instead of dropping its tail",
        )
    elif family == "strike_insert_punct_word_anchor":
        # "striking the colon after 'funds' and inserting a period" — the
        # punctuation words are semantic operands and the quoted phrase is the
        # exact anchor. Match the old punctuation together with the anchor so
        # replay cannot replace a bare word elsewhere in the node.
        m = _strike_punct_word_anchor_match(raw_text)
        if m is None:
            finding = _finding(
                PUNCT_WORD_UNRECOGNIZED_FINDING_RULE_ID,
                "punctuation-word anchor classified but its typed recognizer did "
                "not capture both punctuation operands",
            )
        else:
            old_char = _punctuation_word_to_char(m.group("old_punct"))
            new_char = _punctuation_word_to_char(m.group("new_punct"))
            if old_char is None or new_char is None:
                finding = _finding(
                    PUNCT_WORD_UNRECOGNIZED_FINDING_RULE_ID,
                    "punctuation-word anchor contained an unmapped punctuation "
                    f"operand ({m.group('old_punct')!r}, {m.group('new_punct')!r})",
                )
            else:
                anchor_text = m.group("anchor")
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_STRIKE_PUNCT_WORD_ANCHOR,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(anchor_text + old_char),
                        replacement=anchor_text + new_char,
                    ),
                    target=_text_strike_target,
                    extra_provenance_tags=_selector_provenance(
                        (RULE_STRIKE_PUNCT_WORD_ANCHOR,)
                    ),
                )
                witness_rule_id = RULE_STRIKE_PUNCT_WORD_ANCHOR
    elif (
        family in {"strike_insert", "strike"}
        and _flush_matter_strike_match(raw_text) is not None
        and _FUTURE_EFFECTIVE_RE.search(raw_text) is None
    ):
        finding = _finding(
            FLUSH_MATTER_FINDING_RULE_ID,
            "strike names flush matter, an unlabeled source-tree continuation "
            "whose exact child boundary is not proven; held out rather than "
            "deleting a sibling or widening the target",
        )
    elif (
        family == "strike"
        and _terminal_punctuation_strike_match(raw_text) is not None
        and _FUTURE_EFFECTIVE_RE.search(raw_text) is None
        and _IN_HEADING_STRIKE_RE.search(
            re.split(r'["“‘]', raw_text, maxsplit=1)[0]
        )
        is None
        and _HEADING_STRIKE_RE.search(
            re.split(r'["“]', raw_text, maxsplit=1)[0]
        )
        is None
    ):
        finding = _finding(
            TERMINAL_PUNCTUATION_STRIKE_FINDING_RULE_ID,
            "pure strike names a terminal punctuation endpoint without a typed "
            "old literal or child scope; held out rather than guessing the last "
            "period-like character in the target",
        )
    elif (
        family == "strike_insert"
        and _flush_sentence_match(raw_text) is not None
        and _FUTURE_EFFECTIVE_RE.search(raw_text) is None
    ):
        finding = _finding(
            FLUSH_SENTENCE_FINDING_RULE_ID,
            "strike-and-insert names a flush sentence, an unlabeled source-tree "
            "continuation whose exact child boundary is not proven; held out "
            "rather than widening the target or deleting a sibling",
        )
    elif (
        family == "strike_insert"
        and _positional_word_strike_match(raw_text) is not None
        and _FUTURE_EFFECTIVE_RE.search(raw_text) is None
    ):
        finding = _finding(
            POSITIONAL_WORD_STRIKE_FINDING_RULE_ID,
            "strike-and-insert names a positional word span without a typed old "
            "literal; held out rather than guessing a rendered-text selector",
        )
    elif family == "strike_insert":
        # A strike-and-insert unit that ALSO splices a whole new structural node
        # ("striking 'and' at the end of paragraph (1), … and by inserting after
        # paragraph (2) the following new paragraph: <block>") is a positional
        # COMPOUND, not a single phrase swap. The 2-operand text_replace below would
        # grab an arbitrary quotedText pair (e.g. strike 'and' / insert ', and') and
        # silently drop the structural block insert AND mis-apply the conjunction
        # edits at the wrong positions (26:6050I: ', and' spliced after an existing
        # comma → 'business,, and'). We cannot represent the compound as one op, so
        # we refuse it as a typed residual rather than emit a corrupt patch.
        #
        # For a named structural unit strike-insert, the target is the unit named in
        # the body (e.g. "striking paragraph (3)"), not the enclosing node the unit's
        # leading target phrase resolved to. The helper returns ``None`` for quoted-
        # phrase swaps, which stay anchored on their match_text.
        structural_target = _strike_insert_unit_target(raw_text, address)
        contextual_match = _CONTEXTUAL_STRIKE_INSERT_RE.search(raw_text)
        unquoted_reference_match = _UNQUOTED_REFERENCE_STRIKE_INSERT_RE.search(raw_text)
        unquoted_old_section_list_match = (
            _UNQUOTED_OLD_SECTION_LIST_STRIKE_INSERT_RE.search(raw_text)
        )
        redesignate_strike_insert = _redesignate_strike_insert_compound(
            raw_text,
            actions=actions,
            quoted=quoted,
            address=address,
        )
        heading_strike_prefix = re.split(r'["“]', raw_text, maxsplit=1)[0]
        if (
            _IN_HEADING_STRIKE_RE.search(heading_strike_prefix) is not None
            or _HEADING_STRIKE_RE.search(heading_strike_prefix) is not None
        ):
            # ``in the heading, by striking ... and inserting ...`` edits the
            # section/subsection heading surface, which is outside the statutory
            # body text owned by this dry-run.  Keep the typed heading finding and
            # do not emit a body TEXT_PATCH that would be refused after mutating
            # the running composition accounting. The prefix fence prevents a
            # quoted operand from manufacturing the heading classification.
            finding = _finding(
                HEADING_STRIKE_FINDING_RULE_ID,
                "heading strike not section-representable",
            )
        elif redesignate_strike_insert is not None:
            # ``redesignating subsection (d) as subsection (e), and in that
            # subsection by striking OLD and inserting NEW`` is an enacted
            # two-stage mutation. The phrase edit belongs to the destination
            # created by the RENUMBER, not to the source label that is still
            # present in the pre-amendment tree. Emit both members in source
            # order and let the common compound seam stamp one atomic group.
            op = _make_op(
                StructuralAction.RENUMBER,
                rule_id=RULE_REDESIGNATE_STRIKE_INSERT_COMPOUND,
                target=redesignate_strike_insert.source,
                destination=redesignate_strike_insert.destination,
                extra_provenance_tags=(RULE_REDESIGNATE_STRIKE_INSERT_COMPOUND,),
            )
            extra_ops.append(
                _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_REDESIGNATE_STRIKE_INSERT_COMPOUND,
                    operation_id=f"{instruction_id}#patch",
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(redesignate_strike_insert.old),
                        replacement=redesignate_strike_insert.new,
                    ),
                    target=redesignate_strike_insert.destination,
                    extra_provenance_tags=(RULE_REDESIGNATE_STRIKE_INSERT_COMPOUND,),
                )
            )
            witness_rule_id = RULE_REDESIGNATE_STRIKE_INSERT_COMPOUND
            finding = _finding(
                RULE_REDESIGNATE_STRIKE_INSERT_COMPOUND,
                "redesignation and destination strike/insert were split into a "
                "typed RENUMBER followed by a destination TEXT_PATCH and grouped "
                "atomically",
            )
        elif unquoted_old_section_list_match is not None:
            unquoted_old_section_list = _parse_unquoted_old_section_list_strike_insert(
                unquoted_old_section_list_match,
                quoted,
                payload_node,
                address,
            )
            if unquoted_old_section_list is None:
                finding = _finding(
                    STRIKE_INSERT_UNQUOTED_SECTION_LIST_UNPARSED_FINDING_RULE_ID,
                    "source-quoted section-list strike-insert matched the bounded "
                    "shape but its typed replacement, list cardinality, or text "
                    "target did not prove the phrase patch",
                )
            else:
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_STRIKE_INSERT_UNQUOTED_SECTION_LIST,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(unquoted_old_section_list.old),
                        replacement=unquoted_old_section_list.new,
                    ),
                    target=_text_strike_target,
                    extra_provenance_tags=_selector_provenance(
                        (RULE_STRIKE_INSERT_UNQUOTED_SECTION_LIST,)
                    ),
                )
                witness_rule_id = RULE_STRIKE_INSERT_UNQUOTED_SECTION_LIST
        elif unquoted_reference_match is not None:
            unquoted_reference = _parse_unquoted_reference_strike_insert(
                unquoted_reference_match,
                quoted,
                payload_node,
                address,
            )
            if unquoted_reference is None:
                finding = _finding(
                    STRIKE_INSERT_UNQUOTED_REFERENCE_UNPARSED_FINDING_RULE_ID,
                    "quoted-old/bare-section-reference strike-insert matched the "
                    "surface shape but its extracted quotedText, payload channel, "
                    "or resolved text target did not prove the bounded patch",
                )
            else:
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_STRIKE_INSERT_UNQUOTED_REFERENCE,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(unquoted_reference.old),
                        replacement=unquoted_reference.new,
                    ),
                    target=_text_strike_target,
                    extra_provenance_tags=_selector_provenance(
                        (RULE_STRIKE_INSERT_UNQUOTED_REFERENCE,)
                    ),
                )
                witness_rule_id = RULE_STRIKE_INSERT_UNQUOTED_REFERENCE
        elif contextual_match is not None:
            contextual = _parse_contextual_strike_insert(contextual_match, quoted)
            if contextual is None:
                finding = _finding(
                    CONTEXTUAL_STRIKE_INSERT_UNPARSED_FINDING_RULE_ID,
                    "contextual strike-and-insert matched the surface grammar but "
                    "its three quoted operands did not match the extracted "
                    "<quotedText> sequence; held out instead of using the generic "
                    "two-operand strike/insert lowering",
                )
            else:
                if contextual.direction == "after":
                    selector_text = _join_insert_after(
                        contextual.context, contextual.struck
                    )
                    replacement = _join_insert_after(
                        contextual.context, contextual.inserted
                    )
                else:
                    selector_text = _join_insert_before(
                        contextual.context, contextual.struck
                    )
                    replacement = _join_insert_before(
                        contextual.context, contextual.inserted
                    )
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_STRIKE_INSERT_CONTEXTUAL,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(selector_text),
                        replacement=replacement,
                    ),
                    target=_text_strike_target,
                    extra_provenance_tags=_selector_provenance(
                        (RULE_STRIKE_INSERT_CONTEXTUAL,)
                    ),
                )
                witness_rule_id = RULE_STRIKE_INSERT_CONTEXTUAL
        elif (strike_insert_range := _strike_insert_unit_range(raw_text, address)) is not None:
            # ``striking paragraphs (1) through (4) and inserting the following
            # new paragraphs`` owns only the named child nodes.  Replacing the
            # enclosing subsection with the flattened quoted block would delete
            # its unmentioned lead-in and siblings, so require a typed payload
            # prefix for every struck range member and anchor any additional
            # payload siblings after the preceding member.
            if _FUTURE_EFFECTIVE_RE.search(raw_text) is not None:
                finding = _finding(
                    DEFERRED_AMEND_TO_READ_FINDING_RULE_ID,
                    "strike-and-insert structural range carries future-effective "
                    "language; owned by the temporal layer, not lowered as immediate",
                )
            elif not strike_insert_range.targets:
                finding = _finding(
                    STRIKE_INSERT_UNIT_RANGE_PAYLOAD_FINDING_RULE_ID,
                    "strike-and-insert structural range is not an enumerable "
                    f"numeric/single-letter range ({strike_insert_range.lo!r} "
                    f"through {strike_insert_range.hi!r}); held out rather than "
                    "guessing its members",
                )
            elif (
                strike_insert_range.payload_kind is not None
                and strike_insert_range.payload_kind != strike_insert_range.kind
            ):
                finding = _finding(
                    STRIKE_INSERT_UNIT_RANGE_PAYLOAD_FINDING_RULE_ID,
                    "strike-and-insert structural range names different struck "
                    "and payload kinds; held out rather than crossing the typed "
                    "USC level boundary",
                )
            else:
                payload_members = _quoted_content_structural_members_for_kind(
                    source_unit,
                    kind=strike_insert_range.kind,
                )
                payload_labels = tuple(
                    member.label or "" for member in (payload_members or ())
                )
                struck_labels = strike_insert_range.labels
                struck_set = set(struck_labels)
                payload_proof = (
                    payload_members is not None
                    and len(payload_labels) >= len(struck_labels)
                    and payload_labels[: len(struck_labels)] == struck_labels
                    and all(
                        label not in struck_labels
                        for label in payload_labels[len(struck_labels) :]
                    )
                )
                partial_payload_proof = (
                    payload_members is not None
                    and 0 < len(payload_labels) < len(struck_labels)
                    and all(label in struck_set for label in payload_labels)
                    and tuple(
                        label for label in struck_labels if label in set(payload_labels)
                    )
                    == payload_labels
                )
                if partial_payload_proof:
                    # A source may strike an explicit range and replace only a
                    # source-ordered prefix/subset (PL 116-260 §1011(a):
                    # paragraphs (1)–(5) struck, typed payload for (1)–(2)).
                    # The remaining named range members are not ambiguous: the
                    # strike independently owns their REPEALs.  Emit one atomic
                    # group so replay cannot retain a struck sibling while
                    # applying the typed replacements.
                    assert payload_members is not None
                    payload_by_label: dict[str, IRNode] = {
                        (member.label or "").casefold(): member
                        for member in payload_members
                    }
                    members: list[LegalOperation] = []
                    for index, label in enumerate(struck_labels):
                        member_target = LegalAddress(
                            path=(*address.path, (strike_insert_range.kind, label))
                        )
                        payload = payload_by_label.get(label.casefold())
                        if payload is None:
                            members.append(
                                _make_op(
                                    StructuralAction.REPEAL,
                                    rule_id=RULE_STRIKE_INSERT_UNIT_RANGE_PARTIAL_PAYLOAD,
                                    operation_id=f"{instruction_id}#p{index}",
                                    target=member_target,
                                    extra_provenance_tags=(
                                        RULE_COMPOUND_GROUP_ATOMIC,
                                        RULE_STRIKE_INSERT_UNIT_RANGE_PARTIAL_PAYLOAD,
                                    ),
                                )
                            )
                        else:
                            members.append(
                                _make_op(
                                    StructuralAction.REPLACE,
                                    rule_id=RULE_STRIKE_INSERT_UNIT_RANGE_PARTIAL_PAYLOAD,
                                    operation_id=f"{instruction_id}#r{index}",
                                    payload=payload,
                                    target=member_target,
                                    extra_provenance_tags=(
                                        RULE_COMPOUND_GROUP_ATOMIC,
                                        RULE_STRIKE_INSERT_UNIT_RANGE_PARTIAL_PAYLOAD,
                                    ),
                                )
                            )
                    lowered_group = _lower_atomic_group(
                        instruction_id,
                        accepted_members=tuple(members),
                    )
                    if lowered_group is None:
                        finding = _finding(
                            STRIKE_INSERT_UNIT_RANGE_PAYLOAD_FINDING_RULE_ID,
                            "partial strike-and-insert structural range could not be "
                            "adjudicated as one atomic replacement/repeal group",
                        )
                    else:
                        op = lowered_group[0]
                        extra_ops.extend(lowered_group[1:])
                        address = strike_insert_range.targets[0]
                        witness_rule_id = RULE_STRIKE_INSERT_UNIT_RANGE_PARTIAL_PAYLOAD
                elif not payload_proof:
                    finding = _finding(
                        STRIKE_INSERT_UNIT_RANGE_PAYLOAD_FINDING_RULE_ID,
                        "strike-and-insert structural range requires a typed "
                        "quotedContent child for every struck member, in source "
                        "order, with any additional members following as new "
                        "siblings; held out rather than replacing the enclosing "
                        "node",
                    )
                else:
                    assert payload_members is not None
                    struck_set = set(struck_labels)
                    members: list[LegalOperation] = []
                    for index, (label, payload) in enumerate(
                        zip(payload_labels, payload_members, strict=True)
                    ):
                        member_target = LegalAddress(
                            path=(*address.path, (strike_insert_range.kind, label))
                        )
                        if label in struck_set:
                            members.append(
                                _make_op(
                                    StructuralAction.REPLACE,
                                    rule_id=RULE_STRIKE_INSERT_UNIT_RANGE,
                                    operation_id=f"{instruction_id}#p{index}",
                                    payload=payload,
                                    target=member_target,
                                    extra_provenance_tags=(
                                        RULE_COMPOUND_GROUP_ATOMIC,
                                        RULE_STRIKE_INSERT_UNIT_RANGE,
                                    ),
                                )
                            )
                            continue
                        previous_label = payload_labels[index - 1]
                        anchor = LegalAddress(
                            path=(
                                *address.path,
                                (strike_insert_range.kind, previous_label),
                            )
                        )
                        members.append(
                            _make_op(
                                StructuralAction.INSERT,
                                rule_id=RULE_STRIKE_INSERT_UNIT_RANGE,
                                operation_id=f"{instruction_id}#i{index}",
                                payload=payload,
                                anchor=anchor,
                                target=member_target,
                                extra_provenance_tags=(
                                    RULE_COMPOUND_GROUP_ATOMIC,
                                    RULE_STRIKE_INSERT_UNIT_RANGE,
                                    RULE_INSERT_NODE_EXPLICIT_SUBUNIT_SCOPE,
                                ),
                            )
                        )
                    lowered_group = _lower_atomic_group(
                        instruction_id,
                        accepted_members=tuple(members),
                    )
                    if lowered_group is None:
                        finding = _finding(
                            STRIKE_INSERT_UNIT_RANGE_PAYLOAD_FINDING_RULE_ID,
                            "strike-and-insert structural range could not be "
                            "adjudicated as one atomic child replacement group",
                        )
                    else:
                        op = lowered_group[0]
                        extra_ops.extend(lowered_group[1:])
                        address = strike_insert_range.targets[0]
                        witness_rule_id = RULE_STRIKE_INSERT_UNIT_RANGE
        elif (strike_insert_list := _strike_insert_unit_list(raw_text, address)) is not None:
            # ``striking subsections (e), (f), and (g) and inserting the
            # following new subsections`` is a child-list compound.  The source
            # payload may continue with new siblings (here ``(h)`` and ``(i)``),
            # but it does not authorize replacing the enclosing section.  Require
            # a typed direct child for every payload member, preserve the source
            # order, and admit only a prefix equal to the struck list followed by
            # genuinely new siblings.  Any other layout stays a residual instead
            # of guessing an anchor or silently deleting an unmentioned sibling.
            if strike_insert_list.kind != strike_insert_list.payload_kind:
                finding = _finding(
                    STRIKE_INSERT_UNIT_LIST_PAYLOAD_FINDING_RULE_ID,
                    "strike-and-insert structural list names different struck and "
                    "payload kinds; held out rather than crossing the typed USC "
                    "level boundary",
                )
            else:
                payload_members = _quoted_content_structural_members_for_kind(
                    source_unit,
                    kind=strike_insert_list.payload_kind,
                )
                payload_labels = tuple(
                    member.label or "" for member in (payload_members or ())
                )
                struck_labels = strike_insert_list.struck_labels
                payload_proof = (
                    payload_members is not None
                    and len(payload_labels) >= len(struck_labels)
                    and payload_labels[: len(struck_labels)] == struck_labels
                    and all(
                        label not in struck_labels
                        for label in payload_labels[len(struck_labels) :]
                    )
                )
                struck_set = set(struck_labels)
                partial_payload_proof = (
                    payload_members is not None
                    and 0 < len(payload_labels) < len(struck_labels)
                    and all(label in struck_set for label in payload_labels)
                    and tuple(
                        label for label in struck_labels if label in set(payload_labels)
                    )
                    == payload_labels
                )
                if partial_payload_proof:
                    # Some enactments deliberately replace only the first
                    # member of a struck list and repeal the remaining named
                    # siblings (PL 116-92 §581(a)(3)(A): strike paragraphs
                    # (1)–(4), insert a new paragraph (1), then redesignate
                    # the old (5)–(8)).  The typed payload owns the replacement
                    # member; the strike list independently owns the REPEALs.
                    # Emit one atomic group so replay cannot apply the
                    # replacement while silently retaining a struck sibling.
                    assert payload_members is not None
                    payload_by_label: dict[str, IRNode] = {
                        (member.label or "").casefold(): member
                        for member in payload_members
                    }
                    member_ops: list[LegalOperation] = []
                    for index, label in enumerate(struck_labels):
                        member_target = LegalAddress(
                            path=(*address.path, (strike_insert_list.kind, label))
                        )
                        payload = payload_by_label.get(label.casefold())
                        if payload is None:
                            member_ops.append(
                                _make_op(
                                    StructuralAction.REPEAL,
                                    rule_id=RULE_STRIKE_INSERT_UNIT_LIST_PARTIAL_PAYLOAD,
                                    operation_id=f"{instruction_id}#p{index}",
                                    target=member_target,
                                    extra_provenance_tags=(
                                        RULE_COMPOUND_GROUP_ATOMIC,
                                        RULE_STRIKE_INSERT_UNIT_LIST_PARTIAL_PAYLOAD,
                                    ),
                                )
                            )
                        else:
                            member_ops.append(
                                _make_op(
                                    StructuralAction.REPLACE,
                                    rule_id=RULE_STRIKE_INSERT_UNIT_LIST_PARTIAL_PAYLOAD,
                                    operation_id=f"{instruction_id}#r{index}",
                                    payload=payload,
                                    target=member_target,
                                    extra_provenance_tags=(
                                        RULE_COMPOUND_GROUP_ATOMIC,
                                        RULE_STRIKE_INSERT_UNIT_LIST_PARTIAL_PAYLOAD,
                                    ),
                                )
                            )
                    lowered_group = _lower_atomic_group(
                        instruction_id,
                        accepted_members=tuple(member_ops),
                    )
                    if lowered_group is None:
                        finding = _finding(
                            STRIKE_INSERT_UNIT_LIST_PAYLOAD_FINDING_RULE_ID,
                            "partial strike-and-insert structural list could not be "
                            "adjudicated as one atomic replacement/repeal group",
                        )
                    else:
                        op = lowered_group[0]
                        extra_ops.extend(lowered_group[1:])
                        address = strike_insert_list.targets[0]
                        witness_rule_id = RULE_STRIKE_INSERT_UNIT_LIST_PARTIAL_PAYLOAD
                elif not payload_proof:
                    finding = _finding(
                        STRIKE_INSERT_UNIT_LIST_PAYLOAD_FINDING_RULE_ID,
                        "strike-and-insert structural list requires a typed "
                        "quotedContent child for each struck label, in source "
                        "order, with any additional members following as new "
                        "siblings; held out rather than replacing the enclosing "
                        "section",
                    )
                else:
                    assert payload_members is not None
                    member_ops = []
                    for index, (label, payload) in enumerate(
                        zip(payload_labels, payload_members, strict=True)
                    ):
                        member_target = LegalAddress(
                            path=(*address.path, (strike_insert_list.kind, label))
                        )
                        if label in struck_set:
                            member_ops.append(
                                _make_op(
                                    StructuralAction.REPLACE,
                                    rule_id=RULE_STRIKE_INSERT_UNIT_LIST,
                                    operation_id=f"{instruction_id}#r{index}",
                                    payload=payload,
                                    target=member_target,
                                    extra_provenance_tags=(
                                        RULE_COMPOUND_GROUP_ATOMIC,
                                        RULE_STRIKE_INSERT_UNIT_LIST,
                                    ),
                                )
                            )
                            continue
                        previous_label = payload_labels[index - 1]
                        anchor = LegalAddress(
                            path=(*address.path, (strike_insert_list.kind, previous_label))
                        )
                        member_ops.append(
                            _make_op(
                                StructuralAction.INSERT,
                                rule_id=RULE_STRIKE_INSERT_UNIT_LIST,
                                operation_id=f"{instruction_id}#i{index}",
                                payload=payload,
                                anchor=anchor,
                                target=member_target,
                                extra_provenance_tags=(
                                    RULE_COMPOUND_GROUP_ATOMIC,
                                    RULE_STRIKE_INSERT_UNIT_LIST,
                                    RULE_INSERT_NODE_EXPLICIT_SUBUNIT_SCOPE,
                                ),
                            )
                        )
                    lowered_group = _lower_atomic_group(
                        instruction_id,
                        accepted_members=tuple(member_ops),
                    )
                    if lowered_group is None:
                        finding = _finding(
                            STRIKE_INSERT_UNIT_LIST_PAYLOAD_FINDING_RULE_ID,
                            "strike-and-insert structural list could not be "
                            "adjudicated as one atomic child replacement/insert "
                            "group",
                        )
                    else:
                        op = lowered_group[0]
                        extra_ops.extend(lowered_group[1:])
                        address = strike_insert_list.targets[0]
                        witness_rule_id = RULE_STRIKE_INSERT_UNIT_LIST
        elif (
            _INSERT_NODE_AFTER_RE.search(raw_text) is not None
            and (
                structural_compound := _parse_structural_strike_insert_compound(
                    raw_text=raw_text,
                    quoted=quoted,
                    actions=actions,
                    payload_node=payload_node,
                    source_unit=source_unit,
                    address=address,
                )
            )
            is not None
        ):
            # The source owns an ordered compound: exact child-level strike(s),
            # an optional redesignation, and one typed sibling insertion.  Keep
            # every member in the source order and pass the complete group
            # through the shared atomicity transform so no partial compound can
            # reach replay.
            members: list[LegalOperation] = []
            for index, (patch_target, patch) in enumerate(
                structural_compound.patches
            ):
                members.append(
                    _make_op(
                        StructuralAction.TEXT_PATCH,
                        rule_id=RULE_STRIKE_INSERT_STRUCTURAL_COMPOUND,
                        operation_id=f"{instruction_id}#p{index}",
                        text_patch=patch,
                        target=patch_target,
                        extra_provenance_tags=(
                            RULE_STRIKE_INSERT_STRUCTURAL_COMPOUND,
                        ),
                    )
                )
            for index, (from_address, to_address) in enumerate(
                structural_compound.renumber_pairs
            ):
                members.append(
                    _make_op(
                        StructuralAction.RENUMBER,
                        rule_id=RULE_STRIKE_INSERT_STRUCTURAL_COMPOUND,
                        operation_id=f"{instruction_id}#r{index}",
                        target=from_address,
                        destination=to_address,
                        extra_provenance_tags=(
                            RULE_STRIKE_INSERT_STRUCTURAL_COMPOUND,
                        ),
                    )
                )
            members.append(
                _make_op(
                    StructuralAction.INSERT,
                    rule_id=RULE_STRIKE_INSERT_STRUCTURAL_COMPOUND,
                    operation_id=f"{instruction_id}#i0",
                    payload=structural_compound.payload,
                    anchor=structural_compound.anchor,
                    target=structural_compound.target,
                    extra_provenance_tags=(
                        RULE_STRIKE_INSERT_STRUCTURAL_COMPOUND,
                        RULE_INSERT_NODE_EXPLICIT_SUBUNIT_SCOPE,
                    ),
                )
            )
            lowered_group = _lower_atomic_group(
                instruction_id,
                accepted_members=tuple(members),
            )
            if lowered_group is None:
                finding = _finding(
                    COMPOUND_STRIKE_INSERT_FINDING_RULE_ID,
                    "typed structural strike/insert compound failed atomic "
                    "member adjudication; the whole group is held",
                )
            else:
                op = lowered_group[0]
                extra_ops.extend(lowered_group[1:])
                address = structural_compound.patches[0][0]
                witness_rule_id = RULE_STRIKE_INSERT_STRUCTURAL_COMPOUND
        elif _INSERT_NODE_AFTER_RE.search(raw_text) is not None:
            finding = _finding(
                COMPOUND_STRIKE_INSERT_FINDING_RULE_ID,
                "strike-and-insert is a positional compound that also splices a new "
                "structural node ('inserting after … the following'); not lowerable "
                "to a single text_replace",
            )
        elif (_strike_node_m := _STRIKE_UNIT_INSERT_NODE_RE.search(raw_text)) is not None:
            # "striking subparagraph (I) and inserting the following new
            # subparagraph(s) (I) [and (J)]: <block>" — a node-level restructure
            # (#186 follow-up): a named sub-unit is struck and the following block
            # (which carries the new sub-unit(s) that take its place) is spliced in.
            #
            # This lowers to an ATOMIC compound group of member ops sharing a
            # purpose-built ``group_id`` (``us_compound_<instruction_id>``). The
            # kernel ``enforce_group_atomicity`` transform (Fable UNIVERSAL_ALGEBRA
            # §5.5 / §7 delta #7) adjudicates the members as ONE legal act: if any
            # member cannot be built the WHOLE group is held (the finding is kept),
            # so there is never a half-applied compound. The member op is a
            # whole-node REPLACE of the struck sub-unit's OWN address (one level
            # below the resolved node, from the struck label) — NOT of the enclosing
            # node — so the block takes the struck unit's place without dropping its
            # siblings. Future-effective language is owned by the temporal layer (the
            # same shared guard the sibling strike-insert branches apply): route to a
            # typed finding, never an immediate state change.
            # lawvm-regex: diagnostic future-effective guard, routes deferred language to the temporal layer
            if _FUTURE_EFFECTIVE_RE.search(raw_text) is not None:
                finding = _finding(
                    DEFERRED_AMEND_TO_READ_FINDING_RULE_ID,
                    "strike-and-insert node-restructure carries future-effective "
                    "language; owned by the temporal layer, not lowered as immediate",
                )
            elif payload_node is not None and payload_node.text:
                struck_kind = _strike_node_m.group("kind").lower()
                struck_label = _strike_node_m.group("label")
                struck_addr = LegalAddress(
                    path=(*address.path, (struck_kind, struck_label))
                )
                normalized_payload_text, reconstituted = _reconstitute_target_label(
                    payload_node.text, struck_addr
                )
                member_payload = (
                    IRNode(kind=payload_node.kind, text=normalized_payload_text)
                    if reconstituted
                    else payload_node
                )
                group_member = _make_op(
                    StructuralAction.REPLACE,
                    rule_id=RULE_STRIKE_INSERT,
                    payload=member_payload,
                    target=struck_addr,
                    extra_provenance_tags=(
                        RULE_COMPOUND_GROUP_ATOMIC,
                        *((RULE_RECONSTITUTED_TARGET_LABEL,) if reconstituted else ()),
                    ),
                )
                # Route the (currently single) member through the SAME kernel
                # atomicity transform the rest of the codebase uses, keyed by the
                # purpose-built group id, so the compound is stamped as one atomic
                # unit at the seam. A single accepted member is byte-identical
                # (§5.5 common case); the transform is what makes the group atomic
                # once >1 member (or a failing member) is present.
                lowered_group = _lower_atomic_group(
                    instruction_id, accepted_members=(group_member,)
                )
                if lowered_group is not None:
                    op = lowered_group[0]
                    extra_ops.extend(lowered_group[1:])
                    address = struck_addr
                    witness_rule_id = RULE_STRIKE_INSERT
                else:
                    finding = _finding(
                        COMPOUND_STRIKE_INSERT_FINDING_RULE_ID,
                        "strike-and-insert node-restructure group could not lower "
                        "all members atomically; the whole group is held (no "
                        "half-applied compound instruction)",
                    )
            else:
                finding = _finding(
                    COMPOUND_STRIKE_INSERT_FINDING_RULE_ID,
                    "strike-and-insert replaces a named structural sub-unit with new "
                    "sub-unit(s) ('striking <unit> and inserting the following … <unit>') "
                    "but carries no plain-text payload block; held out as a residual",
                )
        elif (
            _TAIL_STRIKE_RE.search(raw_text) is not None
            or inverted_tail_match is not None
        ):
            # "striking 'X' and all that follows ... [through 'Y'] and inserting 'Z'":
            # the quoted anchor is only the start of the deletion; the materializer
            # must remove from the anchor EITHER to the end of the target node
            # (open-ended tail) OR THROUGH the second quoted anchor (bounded).
            # FUTURE-EFFECTIVE tail/strike language (effective on a later date,
            # sunset, etc.) is owned by the temporal layer — never lower as an
            # immediate state-changing op (would delete an in-force node and
            # corrupt the in-window after edition). The bounded and open-ended
            # tail-strike-insert forms share this guard (the same one
            # ``_strike_structural_unit`` applies to structural strikes).
            if _FUTURE_EFFECTIVE_RE.search(raw_text) is not None:
                finding = _finding(
                    DEFERRED_AMEND_TO_READ_FINDING_RULE_ID,
                    "tail/strike-through-tail instruction carries future-effective "
                    "language; owned by the temporal layer, not lowered as immediate",
                )
            else:
                structural_end = _parse_structural_end_tail_strike_insert(
                    raw_text,
                    address,
                    quoted,
                    payload_node,
                )
                terminal_end = _parse_terminal_punctuation_tail_strike_insert(
                    raw_text,
                    address,
                    quoted,
                    payload_node,
                )
                subsection_end_payload = _parse_subsection_end_tail_strike_insert(
                    raw_text,
                    address,
                    quoted,
                    payload_node,
                    actions,
                )
                subsection_end_quoted = _parse_subsection_end_tail_strike_insert_quoted(
                    raw_text,
                    address,
                    quoted,
                    payload_node,
                    actions,
                )
                tail_punctuation = _parse_tail_punctuation_word_strike_insert(
                    raw_text,
                    address,
                    quoted,
                    payload_node,
                )
                through_match = _THROUGH_TAIL_STRIKE_RE.search(raw_text)
                if (
                    subsection_end_payload is None
                    and subsection_end_quoted is None
                    and _SUBSECTION_END_TAIL_STRIKE_RE.search(raw_text) is not None
                ):
                    # The endpoint is source-bounded to a subsection, but the
                    # typed proof above failed (wrong granularity, missing
                    # payload, or a compound action tail).  Do not let the
                    # generic through/open-ended branches reinterpret another
                    # quote as the endpoint or silently widen a child target.
                    finding = _finding(
                        TAIL_STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID,
                        "subsection-end tail strike matched the source spelling but "
                        "its exact subsection scope, single action pair, or typed "
                        "quotedContent replacement was not proven; held out",
                    )
                elif tail_punctuation is not None:
                    # Open-ended tail with a prose punctuation-word replacement:
                    # the typed quoted OLD anchor owns the cut point, while the
                    # punctuation parser owns the replacement character.  Keep
                    # this separate from the generic quoted-replacement tail so
                    # a malformed/compound punctuation clause cannot silently
                    # fall through to a two-quote phrase swap.
                    old = quoted[0]
                    op = _make_op(
                        StructuralAction.TEXT_PATCH,
                        rule_id=RULE_STRIKE_INSERT_TAIL_PUNCT_WORD,
                        text_patch=TextPatchSpec(
                            kind=TextPatchKindEnum.REPLACE,
                            selector=_text_selector(old),
                            replacement=tail_punctuation.punctuation,
                        ),
                        target=_text_strike_target,
                        extra_provenance_tags=_selector_provenance(
                            (RULE_STRIKE_INSERT_TAIL_PUNCT_WORD,)
                        ),
                    )
                    witness_rule_id = RULE_STRIKE_INSERT_TAIL_PUNCT_WORD
                elif (
                    _TAIL_PUNCT_WORD_STRIKE_RE.search(raw_text) is not None
                ):
                    finding = _finding(
                        TAIL_STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID,
                        "tail punctuation-word strike matched the surface form but "
                        "its quoted anchor, payload, or target scope was not typed; "
                        "held out rather than widening to a generic phrase swap",
                    )
                elif terminal_end is not None:
                    # The source names the right edge as the terminal punctuation
                    # of the resolved sub-unit.  Keep that endpoint typed; an
                    # open-ended tail selector would over-delete sibling text.
                    old = quoted[0]
                    op = _make_op(
                        StructuralAction.TEXT_PATCH,
                        rule_id=RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT,
                        text_patch=TextPatchSpec(
                            kind=TextPatchKindEnum.REPLACE,
                            selector=_text_selector(
                                old,
                                end_match_text=terminal_end.punctuation,
                                each_place=False,
                                occurrence=0,
                            ),
                            replacement=terminal_end.payload.text,
                        ),
                        target=_text_strike_target,
                        extra_provenance_tags=_selector_provenance(
                            (RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT,)
                        ),
                    )
                    witness_rule_id = RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT
                elif subsection_end_payload is not None:
                    # The source names the exact target subsection's endpoint,
                    # so the existing typed tail materializer can safely cut
                    # from the OLD anchor through that node's end.  Carry the
                    # ordinary tail provenance for dispatch while retaining a
                    # dedicated witness for this bounded source spelling.
                    old = quoted[0]
                    op = _make_op(
                        StructuralAction.TEXT_PATCH,
                        rule_id=RULE_STRIKE_INSERT_TAIL_SUBSECTION_END_PAYLOAD,
                        text_patch=TextPatchSpec(
                            kind=TextPatchKindEnum.REPLACE,
                            selector=_text_selector(old),
                            replacement=subsection_end_payload.text,
                        ),
                        target=_text_strike_target,
                        extra_provenance_tags=(
                            RULE_STRIKE_INSERT_TAIL,
                            RULE_STRIKE_INSERT_TAIL_SUBSECTION_END_PAYLOAD,
                        ),
                    )
                    witness_rule_id = RULE_STRIKE_INSERT_TAIL_SUBSECTION_END_PAYLOAD
                elif subsection_end_quoted is not None:
                    # The source names the exact target subsection's endpoint
                    # and carries a plain quoted NEW operand.  Keep this
                    # witness separate from the quotedContent payload lane so
                    # malformed channel mixing cannot be admitted accidentally.
                    old = quoted[0]
                    op = _make_op(
                        StructuralAction.TEXT_PATCH,
                        rule_id=RULE_STRIKE_INSERT_TAIL_SUBSECTION_END_QUOTED,
                        text_patch=TextPatchSpec(
                            kind=TextPatchKindEnum.REPLACE,
                            selector=_text_selector(old),
                            replacement=subsection_end_quoted,
                        ),
                        target=_text_strike_target,
                        extra_provenance_tags=(
                            RULE_STRIKE_INSERT_TAIL,
                            RULE_STRIKE_INSERT_TAIL_SUBSECTION_END_QUOTED,
                        ),
                    )
                    witness_rule_id = RULE_STRIKE_INSERT_TAIL_SUBSECTION_END_QUOTED
                elif structural_end is not None:
                    op = _make_op(
                        StructuralAction.REPLACE,
                        rule_id=RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END,
                        payload=structural_end.payload,
                        target=structural_end.target,
                        extra_provenance_tags=(
                            RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END,
                            *(
                                (RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END_MULTI_CHILD,)
                                if structural_end.multi_child_payload
                                else ()
                            ),
                            *(
                                (RULE_NORMALIZE_STRUCTURAL_QUOTE_MARKERS,)
                                if structural_end.normalized_quote_markers
                                else ()
                            ),
                        ),
                    )
                    address = structural_end.target
                    witness_rule_id = RULE_STRIKE_INSERT_THROUGH_STRUCTURAL_END
                elif through_match is not None and len(quoted) >= 3:
                    # BOUNDED through-tail strike-insert: "striking OLD and all that
                    # follows through END and inserting NEW". Delete [OLD..END]
                    # inclusive, then insert NEW. The right-side text after END
                    # survives (the op is a bounded deletion, not a to-end cut).
                    old, raw_end, new = quoted[0], quoted[1], quoted[2]
                    end, duplicate_for_the = _normalize_through_tail_duplicate_for_the(
                        raw_end
                    )
                    tail_rule_id = (
                        RULE_STRIKE_INSERT_THROUGH_TAIL_DUPLICATE_FOR_THE
                        if duplicate_for_the
                        else RULE_STRIKE_INSERT_THROUGH_TAIL
                    )
                    tail_provenance = (
                        RULE_STRIKE_INSERT_THROUGH_TAIL,
                        *(
                            (RULE_STRIKE_INSERT_THROUGH_TAIL_DUPLICATE_FOR_THE,)
                            if duplicate_for_the
                            else ()
                        ),
                    )
                    op = _make_op(
                        StructuralAction.TEXT_PATCH,
                        rule_id=tail_rule_id,
                        text_patch=TextPatchSpec(
                            kind=TextPatchKindEnum.REPLACE,
                            selector=_text_selector(old, end_match_text=end),
                            replacement=new,
                        ),
                        target=_text_strike_target,
                        extra_provenance_tags=_selector_provenance(tail_provenance),
                    )
                    witness_rule_id = tail_rule_id
                    if duplicate_for_the and finding is None:
                        finding = _finding(
                            RULE_STRIKE_INSERT_THROUGH_TAIL_DUPLICATE_FOR_THE,
                            "the published through-tail endpoint repeats the fixed "
                            "phrase 'for the'; normalized one adjacent duplicate "
                            "in the typed endpoint and retained this finding as a "
                            "strict-rejectable source tolerance",
                        )
                elif (
                    through_match is not None
                    and len(quoted) == 2
                    and payload_node is not None
                    and payload_node.text
                ):
                    # Bounded through-tail with a typed replacement block:
                    # ``striking OLD ... through END and inserting the
                    # following: <quotedContent>NEW</quotedContent>``. The
                    # two quoted operands remain the deletion bounds; only the
                    # replacement channel differs from the three-quoted form.
                    old, raw_end = quoted
                    end, duplicate_for_the = _normalize_through_tail_duplicate_for_the(
                        raw_end
                    )
                    tail_provenance = (
                        RULE_STRIKE_INSERT_THROUGH_TAIL_PAYLOAD,
                        *(
                            (RULE_STRIKE_INSERT_THROUGH_TAIL_DUPLICATE_FOR_THE,)
                            if duplicate_for_the
                            else ()
                        ),
                    )
                    op = _make_op(
                        StructuralAction.TEXT_PATCH,
                        rule_id=(
                            RULE_STRIKE_INSERT_THROUGH_TAIL_DUPLICATE_FOR_THE
                            if duplicate_for_the
                            else RULE_STRIKE_INSERT_THROUGH_TAIL_PAYLOAD
                        ),
                        text_patch=TextPatchSpec(
                            kind=TextPatchKindEnum.REPLACE,
                            selector=_text_selector(old, end_match_text=end),
                            replacement=payload_node.text,
                        ),
                        target=_text_strike_target,
                        extra_provenance_tags=_selector_provenance(tail_provenance),
                    )
                    witness_rule_id = (
                        RULE_STRIKE_INSERT_THROUGH_TAIL_DUPLICATE_FOR_THE
                        if duplicate_for_the
                        else RULE_STRIKE_INSERT_THROUGH_TAIL_PAYLOAD
                    )
                    if duplicate_for_the and finding is None:
                        finding = _finding(
                            RULE_STRIKE_INSERT_THROUGH_TAIL_DUPLICATE_FOR_THE,
                            "the published through-tail endpoint repeats the fixed "
                            "phrase 'for the'; normalized one adjacent duplicate "
                            "in the typed endpoint and retained this finding as a "
                            "strict-rejectable source tolerance",
                        )
                elif through_match is None and inverted_tail is not None:
                    old, new = inverted_tail.old, inverted_tail.new
                    op = _make_op(
                        StructuralAction.TEXT_PATCH,
                        rule_id=RULE_STRIKE_INSERT_TAIL,
                        text_patch=TextPatchSpec(
                            kind=TextPatchKindEnum.REPLACE,
                            selector=_text_selector(old),
                            # In the inverted source order, ``all that
                            # follows OLD`` excludes OLD itself.  The tail
                            # materializer consumes the selector through the
                            # node end, so carry OLD into the typed replacement
                            # to preserve the source-owned anchor.
                            replacement=_join_insert_after(old, new),
                        ),
                        target=_text_strike_target,
                        extra_provenance_tags=_selector_provenance(
                            (RULE_STRIKE_INSERT_TAIL,)
                        ),
                    )
                    witness_rule_id = RULE_STRIKE_INSERT_TAIL
                elif through_match is None and inverted_tail_match is not None:
                    finding = _finding(
                        TAIL_STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID,
                        "inverted open-ended tail strike-insert matched the surface "
                        "grammar but its captures did not match the extracted "
                        "<quotedText> operands; held out rather than applying a "
                        "generic phrase swap",
                    )
                elif through_match is None and len(quoted) >= 2:
                    old, new = quoted[0], quoted[1]
                    op = _make_op(
                        StructuralAction.TEXT_PATCH,
                        rule_id=RULE_STRIKE_INSERT_TAIL,
                        text_patch=TextPatchSpec(
                            kind=TextPatchKindEnum.REPLACE,
                            selector=_text_selector(old),
                            replacement=new,
                        ),
                        target=_text_strike_target,
                        extra_provenance_tags=_selector_provenance(
                            (RULE_STRIKE_INSERT_TAIL,)
                        ),
                    )
                    witness_rule_id = RULE_STRIKE_INSERT_TAIL
                elif (
                    through_match is None
                    and len(quoted) == 1
                    and payload_node is not None
                    and _THROUGH_TAIL_POSITIONAL_END_RE.search(raw_text) is None
                ):
                    # Open-ended tail strike-insert with ONE quoted OLD anchor
                    # and a <quotedContent> NEW block: "striking 'X' and all
                    # that follows and inserting the following: '<block>'".
                    # This is the same RULE_STRIKE_INSERT_TAIL shape as the
                    # 2-quoted-operand form, but the NEW operand lives in the
                    # enacted <quotedContent> payload rather than a second
                    # <quotedText> (govinfo USLM splits the two operands across
                    # child element kinds, especially when the NEW block
                    # contains structural sub-units like <clause> /
                    # <subparagraph>). The OLD anchor is the only <quotedText>
                    # child; the right operand comes from the quotedContent
                    # payload. Source witness: PL 108-136 §572#instr213 ("by
                    # striking 'shall commence' and all that follows and
                    # inserting '<quotedContent>shall commence—(i)...'").
                    #
                    # Other positional END descriptions remain excluded by the
                    # ``_THROUGH_TAIL_POSITIONAL_END_RE`` guard. The exact
                    # terminal punctuation form is handled above only after its
                    # typed punctuation/payload proof succeeds; an unrecognized
                    # endpoint still falls through to the residual below.
                    old = quoted[0]
                    new = payload_node.text or ""
                    op = _make_op(
                        StructuralAction.TEXT_PATCH,
                        rule_id=RULE_STRIKE_INSERT_TAIL,
                        text_patch=TextPatchSpec(
                            kind=TextPatchKindEnum.REPLACE,
                            selector=_text_selector(old),
                            replacement=new,
                        ),
                        target=_text_strike_target,
                        extra_provenance_tags=_selector_provenance(
                            (RULE_STRIKE_INSERT_TAIL,)
                        ),
                    )
                    witness_rule_id = RULE_STRIKE_INSERT_TAIL
                else:
                    finding = _finding(
                        TAIL_STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID,
                        "open-ended tail strike-insert not lowerable without matched "
                        "old/new quotes (the 'striking X and all that follows and "
                        "inserting Y' form needs two quoted operands)",
                    )
        elif len(quoted) >= 2:
            old, new = quoted[0], quoted[1]
            explicit_target_list = (
                _parse_explicit_subunit_target_list(raw_text)
                or _parse_embedded_strike_target_list(raw_text)
            )
            if explicit_target_list is not None:
                # ``in paragraphs (1) and (4), by striking OLD and inserting
                # NEW`` owns two distinct child scopes. A single subsection-
                # scoped selector would replace only the first occurrence and
                # silently leave the other named paragraph unchanged. Fan the
                # same typed phrase patch onto each enumerated address; the
                # source list, not occurrence order, supplies mutation scope.
                for idx, chain in enumerate(explicit_target_list.chains):
                    member = _make_op(
                        StructuralAction.TEXT_PATCH,
                        rule_id=RULE_STRIKE_INSERT,
                        operation_id=f"{instruction_id}#t{idx}",
                        text_patch=TextPatchSpec(
                            kind=TextPatchKindEnum.REPLACE,
                            selector=_text_selector(old, each_place=False),
                            replacement=new,
                        ),
                        target=LegalAddress(path=(*address.path, *chain)),
                        extra_provenance_tags=(RULE_EXPLICIT_SUBUNIT_TARGET_LIST,),
                    )
                    if op is None:
                        op = member
                    else:
                        extra_ops.append(member)
                address = LegalAddress(
                    path=(*address.path, *explicit_target_list.chains[0])
                )
                witness_rule_id = RULE_STRIKE_INSERT
            else:
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_STRIKE_INSERT,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(old),
                        replacement=new,
                    ),
                    target=_text_strike_target,
                    extra_provenance_tags=_selector_provenance(),
                )
                witness_rule_id = RULE_STRIKE_INSERT
        elif (
            payload_node is not None
            and _SENTENCE_STRIKE_RE.search(raw_text) is not None
        ):
            # A sentence-position strike remains non-enactable even when USLM
            # carries the replacement in a typed ``<quotedContent>`` block
            # (rather than a second ``<quotedText>`` operand).  Keep this guard
            # before every payload-to-node replacement branch: admitting the
            # block as a whole subsection REPLACE would erase the unmentioned
            # sentences that follow the struck first/last sentence.
            finding = _finding(
                SENTENCE_STRIKE_FINDING_RULE_ID,
                "strike-and-insert whose strike half names a positionally-"
                "located sentence ('striking the first/second/last sentence "
                "and inserting the following: <X>') — a sentence's offset is "
                "editorial, not enactable text. Held out as a typed residual",
            )
        elif payload_node is not None and quoted and structural_target is None:
            # A quoted OLD phrase plus a <quotedContent> NEW block is still a
            # phrase swap when the prose did not name a struck structural unit.
            # The block may open with a legal label (PL 117-58 §11310 inserts
            # "(b) Savings Provision..." after striking "Nothing in this
            # subsection"), but the quoted OLD text is the authorization
            # boundary. Replacing the enclosing subsection would silently delete
            # text outside the quoted match.
            old = quoted[0]
            heading_body_duplicate = _is_heading_body_duplicate_anchor_payload(
                target=address,
                match_text=old,
                payload_text=payload_node.text or "",
            )
            op = _make_op(
                StructuralAction.TEXT_PATCH,
                rule_id=RULE_STRIKE_INSERT,
                text_patch=TextPatchSpec(
                    kind=TextPatchKindEnum.REPLACE,
                    selector=_text_selector(
                        old,
                        occurrence=1 if heading_body_duplicate else None,
                    ),
                    replacement=payload_node.text or "",
                ),
                target=_text_strike_target,
                extra_provenance_tags=_selector_provenance(
                    (HEADING_BODY_DUPLICATE_ANCHOR_OCCURRENCE_PROVENANCE,)
                    if heading_body_duplicate
                    else ()
                ),
            )
            witness_rule_id = RULE_STRIKE_INSERT
        elif payload_node is not None and quoted:
            # strike <label> and insert <block> -> whole-node REPLACE of the struck unit.
            assert structural_target is not None
            replace_target = structural_target
            normalized_payload_text, reconstituted = _reconstitute_target_label(
                payload_node.text, replace_target
            )
            if reconstituted:
                payload_node = IRNode(kind=payload_node.kind, text=normalized_payload_text)
                finding = _finding(
                    RULE_RECONSTITUTED_TARGET_LABEL,
                    f"payload for {replace_target} omitted its leading label; "
                    f"reconstituted ({_target_unit_label(replace_target)}) from the source target",
                )
            op = _make_op(
                StructuralAction.REPLACE,
                rule_id=RULE_STRIKE_INSERT,
                payload=payload_node,
                target=replace_target,
                extra_provenance_tags=(RULE_RECONSTITUTED_TARGET_LABEL,) if reconstituted else (),
            )
            witness_rule_id = RULE_STRIKE_INSERT
        elif payload_node is not None:
            # Whole-node REPLACE of the struck unit (no separate quoted old text).
            replace_target = structural_target if structural_target is not None else address
            normalized_payload_text, reconstituted = _reconstitute_target_label(
                payload_node.text, replace_target
            )
            if reconstituted:
                payload_node = IRNode(kind=payload_node.kind, text=normalized_payload_text)
                finding = _finding(
                    RULE_RECONSTITUTED_TARGET_LABEL,
                    f"payload for {replace_target} omitted its leading label; "
                    f"reconstituted ({_target_unit_label(replace_target)}) from the source target",
                )
            op = _make_op(
                StructuralAction.REPLACE,
                rule_id=RULE_STRIKE_INSERT,
                payload=payload_node,
                target=replace_target,
                extra_provenance_tags=(RULE_RECONSTITUTED_TARGET_LABEL,) if reconstituted else (),
            )
            witness_rule_id = RULE_STRIKE_INSERT
        else:
            # Recognize the sentence-strike + insert form BEFORE absorbing it
            # into the generic STRIKE_INSERT_MISSING_OPERANDS fallback (which
            # would lose the structural reason: the strike's anchor is the
            # 'first/second/third sentence' offset, an editorial position LawVM
            # cannot deterministic locate from prose alone — same family as
            # SENTENCE_STRIKE_FINDING_RULE_ID in the pure-strike path). The
            # common shape: "by striking the first sentence and inserting the
            # following: '<X>'" — only the INSERT operand is captured (the
            # STRIKE half names a positional sentence offset, not a quoted
            # literal). Source witness: PL 113-188 §902(b)(1) ("by striking the
            # first sentence and inserting the following: 'The Comptroller
            # General shall...'"); PL 108-375 §1074 ("striking the second and
            # third sentences and inserting '<X>'").
            if _STRIKE_AFTER_PUNCTUATION_TAIL_RE.search(raw_text) is not None:
                finding = _finding(
                    STRIKE_AFTER_PUNCTUATION_TAIL_FINDING_RULE_ID,
                    "strike-and-insert whose strike half removes everything after "
                    "a named punctuation mark; this punctuation-bounded tail is "
                    "not the ordinary quoted two-operand text patch and remains "
                    "held out until a typed boundary operation proves the span",
                )
            elif _SENTENCE_STRIKE_RE.search(raw_text) is not None:
                finding = _finding(
                    SENTENCE_STRIKE_FINDING_RULE_ID,
                    "strike-and-insert whose strike half names a positionally-"
                    "located sentence ('striking the first/second/last sentence "
                    "and inserting the following: <X>') — a sentence's offset is "
                    "editorial, not enactable text. Held out as a typed residual",
                )
            else:
                finding = _finding(
                    STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID,
                    "strike-and-insert without two quoted strings or a quoted block payload "
                    "(the form 'striking X and inserting Y' needs the X and Y operands)",
                )
    elif family == "strike_insert_end_punct":
        # Terminal punctuation edit: "striking the period at the end and inserting
        # '; and'" / "striking '; and' at the end ... and inserting ';'".  Anchor on
        # the terminal punctuation of the target node, not the first occurrence.
        m = _END_PUNCT_STRIKE_INSERT_RE.search(raw_text)
        structured_replacement = (
            _parse_structured_end_punct_strike_insert(raw_text, address, payload_node)
            if m is None
            else None
        )
        if structured_replacement is not None:
            # Nested quotedContent (for example PL 114-22 §111(a)(3)) is the
            # typed insertion operand.  Do not promote its CONTENT node to a
            # whole-subsection REPLACE: the source only replaces the terminal
            # period, and all existing text before that boundary is owned state.
            op = _make_op(
                StructuralAction.TEXT_PATCH,
                rule_id=RULE_STRIKE_INSERT_END_PUNCT,
                text_patch=TextPatchSpec(
                    kind=TextPatchKindEnum.REPLACE,
                    selector=TextSelector(
                        match_text=".",
                        occurrence=-1,
                        occurrence_mode="Last",
                    ),
                    replacement=structured_replacement,
                ),
                target=_text_strike_target,
            )
            witness_rule_id = RULE_STRIKE_INSERT_END_PUNCT
        elif m is not None:
            list_kind = m.group("punct_list_kind")
            list_labels_text = m.group("punct_list_labels")
            if list_kind is not None and list_labels_text is not None:
                # Variant C names several sibling units. Lower one terminal patch
                # per member; a section-wide last-occurrence patch would be
                # unauthorized because it could hit an unrelated sibling.
                labels = _SEGMENT_RE.findall(list_labels_text)
                old = _end_punctuation_char(m.group("struck_punct_list")) or ""
                replacement = _punctuation_word_to_char(
                    (m.group("word_ins_list") or "").lstrip("a").strip()
                ) or ""
                if (
                    len(labels) < 2
                    or not old
                    or not replacement
                    or (address.path and address.path[-1][0] == list_kind.lower())
                ):
                    finding = _finding(
                        STRIKE_INSERT_MISSING_OPERANDS_FINDING_RULE_ID,
                        "terminal punctuation list names no safe sibling scope; "
                        "held out instead of descending from a same-level target",
                    )
                else:
                    list_targets = tuple(
                        LegalAddress(
                            path=(*address.path, (list_kind.lower(), label))
                        )
                        for label in labels
                    )
                    for idx, list_target in enumerate(list_targets):
                        list_op = _make_op(
                            StructuralAction.TEXT_PATCH,
                            rule_id=RULE_STRIKE_INSERT_END_PUNCT,
                            operation_id=f"{instruction_id}#p{idx}",
                            text_patch=TextPatchSpec(
                                kind=TextPatchKindEnum.REPLACE,
                                selector=TextSelector(
                                    match_text=old,
                                    occurrence=-1,
                                    occurrence_mode="Last",
                                ),
                                replacement=replacement,
                            ),
                            target=list_target,
                            extra_provenance_tags=(RULE_COMPOUND_GROUP_ATOMIC,),
                        )
                        if op is None:
                            op = list_op
                        else:
                            extra_ops.append(list_op)
                    address = list_targets[0]
                    witness_rule_id = RULE_STRIKE_INSERT_END_PUNCT
            else:
                old = m.group("quoted_old_end") or m.group("quoted_old_post_end")
                replacement = (
                    m.group("quoted_new_end")
                    or m.group("quoted_ins")
                    or m.group("quoted_new_terminal_post")
                )
                if replacement is None:
                    # ``word_ins`` covers Pattern A (named-punct strike + word insert);
                    # ``word_ins_end`` covers Pattern B (quoted-literal strike at the
                    # end + word insert), and ``word_ins_post_end`` covers Pattern B2
                    # (quoted-literal strike followed by an insert described as
                    # terminal). All yield a punctuation-character insert.
                    word_ins = (
                        m.group("word_ins")
                        or m.group("word_ins_end")
                        or m.group("word_ins_post_end")
                        or m.group("word_ins_terminal_post")
                        or ""
                    ).lstrip("a").strip()
                    replacement = _punctuation_word_to_char(word_ins) or ""
                if old is None:
                    old = (
                        _end_punctuation_char(m.group("struck_punct"))
                        or _end_punctuation_char(m.group("struck_punct_terminal_post"))
                        or "."
                    )
            # The optional "of (paragraph|subparagraph|...)(label)" clause names
            # the sub-unit whose terminal punctuation is edited. When the resolved
            # `address` is shallower than the named sub-unit (typical: prose names
            # `of paragraph (2)` while the resolved target is `subsection (b)` —
            # the parent of paragraph (2)), drilling the target one level deeper
            # to the named child anchors the op on the child's terminal period
            # rather than the parent's. Skip drilling when the resolved target's
            # last segment is already at the SAME kind (e.g. prose header resolved
            # to paragraph:2 and prose body says `of paragraph (2)` — drilling
            # would duplicate the unit at a deeper level). Holding out the
            # nested-chain form (`(1)(A)`, `(3)(B)(ii)`) — multi-level drilling
            # from prose alone is ambiguous and risks the wrong-node invariant
            # (§1.3).
            if op is None and not (
                list_kind is not None and list_labels_text is not None
            ):
                strike_target = _text_strike_target
                sub_kind = (
                    m.group("punct_subunit_kind")
                    or m.group("punct_subunit_kind_b")
                    or m.group("punct_subunit_kind_terminal_post")
                )
                sub_label = (
                    m.group("punct_subunit_label")
                    or m.group("punct_subunit_label_b")
                    or m.group("punct_subunit_label_terminal_post")
                )
                sub_extra = (
                    m.group("punct_subunit_extra")
                    or m.group("punct_subunit_extra_b")
                    or m.group("punct_subunit_extra_terminal_post")
                )
                if (
                    sub_kind is not None
                    and sub_label is not None
                    and (sub_extra is None or not sub_extra)
                    and _text_strike_target is None
                    and address.path
                    and address.path[-1][0] != sub_kind.lower()
                ):
                    strike_target = LegalAddress(
                        path=(*address.path, (sub_kind.lower(), sub_label))
                    )
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_STRIKE_INSERT_END_PUNCT,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=TextSelector(
                            match_text=old,
                            occurrence=-1,
                            occurrence_mode="Last",
                        ),
                        replacement=replacement or "",
                    ),
                    target=strike_target,
                )
                witness_rule_id = RULE_STRIKE_INSERT_END_PUNCT
        else:
            finding = _finding(
                END_PUNCT_STRIKE_INSERT_REGEX_MISS_FINDING_RULE_ID,
                "end-punctuation strike-insert matched classify but not regex",
            )
    elif family == "strike_insert_punct_word":
        # "striking '<old>' and inserting a semicolon/comma/period" — map the word to
        # the punctuation character.
        m = _PUNCT_WORD_RE.search(raw_text)
        if m is not None:
            old = m.group("old")
            new_char = _punctuation_word_to_char(m.group("ins_word"))
            if new_char is not None:
                apply_each_place = _is_each_place_instruction(raw_text)
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_STRIKE_INSERT_PUNCT_WORD,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=(
                            _text_selector(old, each_place=apply_each_place)
                            if explicit_text_occurrence is not None
                            else _text_selector(
                                old,
                                each_place=apply_each_place,
                                occurrence=-1,
                            )
                        ),
                        replacement=new_char,
                    ),
                    target=_text_strike_target,
                    extra_provenance_tags=_selector_provenance(),
                )
                witness_rule_id = RULE_STRIKE_INSERT_PUNCT_WORD
            else:
                finding = _finding(
                    PUNCT_WORD_UNRECOGNIZED_FINDING_RULE_ID,
                    f"unrecognized punctuation word: {m.group('ins_word')!r}",
                )
        else:
            finding = _finding(
                PUNCT_WORD_UNRECOGNIZED_FINDING_RULE_ID,
                "punctuation-word strike-insert matched classify but not regex",
            )
    elif family == "insert_end_punct":
        # "inserting '<X>' before/after the period [at the end]" — the anchor is the
        # described terminal punctuation of the target node. Two drafting word orders
        # are recognized by _END_PUNCT_INSERT_RE: Form A (quote before the connector)
        # captures ``ins_pre``; Form B/C (quote after the connector, possibly with
        # "the following:" prefix) captures ``ins_post``. Either may be present; if
        # both are (only possible in pathological synthetic input), prefer the
        # post-connector quote (the canonical "the following: '<X>'" Form B shape).
        action_prefix = re.split(r'["“]', raw_text, maxsplit=1)[0]
        structural_match = _INSERT_END_PUNCT_STRUCTURAL_RE.search(action_prefix)
        prefix_match = _INSERT_END_PUNCT_PREFIX_RE.search(action_prefix)
        # The source-order words also occur with one ordinary quotedText
        # operand.  That is the existing inline terminal family, not this
        # structural lane; let its typed regex consume the quote.  A structural
        # candidate remains only when the source carries quotedContent (or a
        # malformed/missing operand that must stay a residual).
        if structural_match is not None and len(quoted) == 1 and payload_node is None:
            structural_match = None
        m: re.Match[str] | None = None
        if structural_match is not None:
            structural_insert = _parse_structured_end_punct_insert(
                raw_text,
                address,
                payload_node,
            )
            if quoted or structural_insert is None:
                finding = _finding(
                    END_PUNCT_INSERT_NO_QUOTED_CAPTURE_FINDING_RULE_ID,
                    "source-order structural terminal insert requires a typed "
                    "quotedContent payload with labelled structural children; "
                    "held out rather than treating nested markers as phrase text",
                )
            else:
                punct = _end_punctuation_char(structural_match.group("punct")) or "."
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_INSERT_END_PUNCT_STRUCTURAL,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=TextSelector(
                            match_text=punct,
                            occurrence=-1,
                            occurrence_mode="Last",
                        ),
                        replacement=structural_insert.replacement + punct,
                    ),
                    target=_text_strike_target,
                    extra_provenance_tags=(
                        RULE_INSERT_END_PUNCT_STRUCTURAL,
                        *(
                            (RULE_NORMALIZE_STRUCTURAL_QUOTE_MARKERS,)
                            if structural_insert.normalized_quote_markers
                            else ()
                        ),
                    ),
                )
                witness_rule_id = RULE_INSERT_END_PUNCT_STRUCTURAL
                if structural_insert.normalized_quote_markers:
                    finding = _finding(
                        STRUCTURAL_QUOTE_MARKER_NORMALIZATION_FINDING_RULE_ID,
                        "nested quotedContent structural markers carried repeated "
                        "USLM wrapper quotes; normalized them before the terminal "
                        "text patch",
                    )
        elif prefix_match is not None:
            if len(quoted) != 1 or payload_node is not None:
                finding = _finding(
                    END_PUNCT_INSERT_NO_QUOTED_CAPTURE_FINDING_RULE_ID,
                    "source-order terminal insert requires exactly one typed "
                    "quotedText operand and no structural payload; held out "
                    "rather than treating a nested block as phrase text",
                )
            else:
                punct = _end_punctuation_char(prefix_match.group("punct")) or "."
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_INSERT_END_PUNCT_PREFIX,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=TextSelector(
                            match_text=punct,
                            occurrence=-1,
                            occurrence_mode="Last",
                        ),
                        replacement=quoted[0] + punct,
                    ),
                    target=_text_strike_target,
                    extra_provenance_tags=(RULE_INSERT_END_PUNCT_PREFIX,),
                )
                witness_rule_id = RULE_INSERT_END_PUNCT_PREFIX
        else:
            m = _END_PUNCT_INSERT_RE.search(raw_text)
        if structural_match is None and prefix_match is None and m is not None:
            ins_pre = m.group("ins_pre")
            ins_post = m.group("ins_post")
            ins_quoted = ins_post or ins_pre
            if ins_quoted is None:
                finding = _finding(
                    END_PUNCT_INSERT_NO_QUOTED_CAPTURE_FINDING_RULE_ID,
                    "end-punctuation insert matched classify but no quoted insertion captured",
                )
            else:
                ins = ins_quoted[1:-1] if len(ins_quoted) >= 2 else ins_quoted
                punct = _end_punctuation_char(m.group("punct")) or "."
                where = m.group("where")
                # ``after`` edits splice a new token onto the terminal
                # punctuation; use the same typed boundary join as the
                # ordinary insert-after family so a word operand does not
                # collapse into the punctuation (PL 117-103 §1202(b)(2):
                # ``;`` + ``or`` -> ``; or``).  Punctuation-led operands and
                # operands carrying their own edge whitespace remain byte
                # stable under ``_join_insert_after``.  The ``before`` form
                # keeps the terminal punctuation attached to the inserted
                # phrase (``or`` + ``.`` -> ``or.``).
                replacement = (
                    ins + punct
                    if where == "before"
                    else _join_insert_after(punct, ins)
                )
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_INSERT_END_PUNCT,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=TextSelector(
                            match_text=punct,
                            occurrence=-1,
                            occurrence_mode="Last",
                        ),
                        replacement=replacement,
                    ),
                    target=_text_strike_target,
                )
                witness_rule_id = RULE_INSERT_END_PUNCT
        elif structural_match is None and prefix_match is None:
            finding = _finding(
                END_PUNCT_INSERT_NO_QUOTED_CAPTURE_FINDING_RULE_ID,
                "end-punctuation insert matched classify but not regex",
            )
    elif family == "strike_second_period_at_end":
        terminal_duplicate = _strike_second_period_at_end_match(raw_text)
        if terminal_duplicate is None:
            finding = _finding(
                STRIKE_SECOND_PERIOD_AT_END_UNRECOGNIZED_FINDING_RULE_ID,
                "terminal second-period strike classifier matched but its typed "
                "recognizer did not capture a complete source clause",
            )
        else:
            punctuation = terminal_duplicate.punctuation
            op = _make_op(
                StructuralAction.TEXT_PATCH,
                rule_id=RULE_STRIKE_SECOND_PERIOD_AT_END,
                text_patch=TextPatchSpec(
                    kind=TextPatchKindEnum.REPLACE,
                    selector=TextSelector(
                        match_text=punctuation + punctuation,
                        occurrence=-1,
                        occurrence_mode="Last",
                    ),
                    replacement=punctuation,
                ),
                target=_text_strike_target,
            )
            witness_rule_id = RULE_STRIKE_SECOND_PERIOD_AT_END
    elif family == "strike_duplicate_punct":
        match = _strike_duplicate_punct_match(raw_text)
        if match is None:
            finding = _finding(
                STRIKE_DUPLICATE_PUNCT_UNRECOGNIZED_FINDING_RULE_ID,
                "duplicate-punctuation strike classifier matched but its typed "
                "recognizer did not capture equal punctuation operands",
            )
        else:
            old_char = _punctuation_word_to_char(match.group("old_punct"))
            prior_char = _punctuation_word_to_char(match.group("prior_punct"))
            if old_char is None or old_char != prior_char:
                finding = _finding(
                    STRIKE_DUPLICATE_PUNCT_UNRECOGNIZED_FINDING_RULE_ID,
                    "duplicate-punctuation strike carried an unmapped or unequal "
                    "punctuation operand",
                )
            else:
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_STRIKE_DUPLICATE_PUNCT,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(old_char + old_char),
                        replacement=old_char,
                    ),
                    target=_text_strike_target,
                )
                witness_rule_id = RULE_STRIKE_DUPLICATE_PUNCT
    elif family == "strike_punct_after_dash":
        match = _strike_punct_after_dash_match(raw_text)
        if match is None:
            finding = _finding(
                STRIKE_PUNCT_AFTER_DASH_UNRECOGNIZED_FINDING_RULE_ID,
                "period-after-dash strike classifier matched but its typed "
                "recognizer did not capture a complete source clause",
            )
        else:
            # The source-language phrase names the semantic punctuation relation;
            # the enacted target carries the exact U.S. Code em-dash glyph. Keep
            # the pair in the selector so replay cannot delete an unrelated period.
            op = _make_op(
                StructuralAction.TEXT_PATCH,
                rule_id=RULE_STRIKE_PUNCT_AFTER_DASH,
                text_patch=TextPatchSpec(
                    kind=TextPatchKindEnum.REPLACE,
                    selector=_text_selector("—."),
                    replacement="—",
                ),
                target=_text_strike_target,
            )
            witness_rule_id = RULE_STRIKE_PUNCT_AFTER_DASH
    elif family == "strike_punct_after_quoted":
        match = _strike_punct_after_quoted_match(raw_text)
        if match is None:
            finding = _finding(
                STRIKE_PUNCT_AFTER_QUOTED_UNRECOGNIZED_FINDING_RULE_ID,
                "punctuation-after-quoted strike classifier matched but its typed "
                "recognizer did not capture a complete anchor and punctuation "
                "operand",
            )
        else:
            old_char = _punctuation_word_to_char(match.group("old_punct"))
            anchor = match.group("anchor")
            if old_char is None or not anchor:
                finding = _finding(
                    STRIKE_PUNCT_AFTER_QUOTED_UNRECOGNIZED_FINDING_RULE_ID,
                    "punctuation-after-quoted strike carried an unmapped punctuation "
                    "operand or empty quoted anchor",
                )
            else:
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_STRIKE_PUNCT_AFTER_QUOTED,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(anchor + old_char),
                        replacement=anchor,
                    ),
                    target=_text_strike_target,
                )
                witness_rule_id = RULE_STRIKE_PUNCT_AFTER_QUOTED
    elif (
        family == "strike"
        and _flush_sentence_match(raw_text) is not None
        and _FUTURE_EFFECTIVE_RE.search(raw_text) is None
    ):
        finding = _finding(
            FLUSH_SENTENCE_FINDING_RULE_ID,
            "strike names a flush sentence, an unlabeled source-tree continuation "
            "whose exact child boundary is not proven; held out rather than "
            "deleting a sibling",
        )
    elif (
        family == "strike"
        and _positional_word_strike_match(raw_text) is not None
        and _FUTURE_EFFECTIVE_RE.search(raw_text) is None
    ):
        finding = _finding(
            POSITIONAL_WORD_STRIKE_FINDING_RULE_ID,
            "strike names a positional word span without a typed old literal; "
            "held out rather than guessing a rendered-text selector",
        )
    elif (
        family == "strike"
        and _STRIKE_UNQUOTED_ITEM_RE.search(
            re.split(r'["“‘]', raw_text, maxsplit=1)[0]
        )
        is not None
        and _CHAPTER_ANALYSIS_STRIKE_RE.search(raw_text) is None
        and _CHAPTER_ANALYSIS_ORDINAL_STRIKE_RE.search(raw_text) is None
        and _FUTURE_EFFECTIVE_RE.search(raw_text) is None
    ):
        unquoted_item_strike = _parse_strike_unquoted_item(
            raw_text,
            address,
            quoted,
            payload_node,
        )
        if unquoted_item_strike is None:
            finding = _finding(
                STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID,
                "unquoted statutory-list item strike matched the bounded source "
                "form but its typed target, terminal boundary, or operand channel "
                "was not proven; held out rather than granting raw-text authority",
            )
        else:
            anchor = unquoted_item_strike.anchor + unquoted_item_strike.terminal
            op = _make_op(
                StructuralAction.TEXT_PATCH,
                rule_id=RULE_STRIKE_UNQUOTED_ITEM_ANCHOR,
                text_patch=TextPatchSpec(
                    kind=TextPatchKindEnum.DELETE,
                    selector=_text_selector(anchor),
                ),
                target=_text_strike_target,
                extra_provenance_tags=_selector_provenance(
                    (
                        RULE_STRIKE_UNQUOTED_ITEM_ANCHOR,
                        *(
                            (unquoted_item_strike.normalization_rule_id,)
                            if unquoted_item_strike.normalization_rule_id
                            else ()
                        ),
                    )
                ),
            )
            witness_rule_id = RULE_STRIKE_UNQUOTED_ITEM_ANCHOR
    elif family == "strike":
        # Tail / through-tail strikes name a quoted anchor but DELETE MORE than that
        # exact literal (everything after, or a bounded span). The BOUNDED "through"
        # form ("striking OLD and all that follows through END") lowers to a
        # bounded deletion [OLD..END] with empty replacement; the open-ended
        # tail form ("... and all that follows") — which would delete to the END
        # of the host node — is still held out as not section-representable.
        # FUTURE-EFFECTIVE language (effective on a later date, sunset, etc.) is
        # owned by the temporal layer and never lowered as an immediate state
        # deletion — guarding BEFORE the through-tail branches (mirror of
        # ``_strike_structural_unit`` / ``_strike_insert_unit_target``).
        if _FUTURE_EFFECTIVE_RE.search(raw_text) is not None:
            finding = _finding(
                DEFERRED_AMEND_TO_READ_FINDING_RULE_ID,
                "through-tail / tail strike carries future-effective language; "
                "owned by the temporal layer, not lowered as immediate",
            )
        elif (contextual_match := _CONTEXTUAL_STRIKE_RE.search(raw_text)) is not None:
            contextual = _parse_contextual_strike(contextual_match, quoted)
            if contextual is None:
                finding = _finding(
                    CONTEXTUAL_STRIKE_UNPARSED_FINDING_RULE_ID,
                    "contextual strike matched the bounded surface grammar but its "
                    "two quoted operands did not match the extracted <quotedText> "
                    "sequence; held out instead of applying a generic token strike",
                )
            else:
                if contextual.direction == "after":
                    selector_text = _join_insert_after(
                        contextual.context, contextual.struck
                    )
                else:
                    selector_text = _join_insert_before(
                        contextual.context, contextual.struck
                    )
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_STRIKE_CONTEXTUAL,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(selector_text),
                        replacement=contextual.context,
                    ),
                    target=_text_strike_target,
                    extra_provenance_tags=_selector_provenance(
                        (RULE_STRIKE_CONTEXTUAL,)
                    ),
                )
                witness_rule_id = RULE_STRIKE_CONTEXTUAL
        elif (
            terminal_subunit_match := _QUOTED_STRIKE_AT_END_SUBUNIT_RE.search(raw_text)
        ) is not None:
            terminal_subunit = _parse_quoted_strike_at_end_subunit(
                terminal_subunit_match, quoted, address
            )
            if terminal_subunit is None:
                finding = _finding(
                    STRIKE_QUOTED_AT_END_SUBUNIT_UNPARSED_FINDING_RULE_ID,
                    "quoted terminal strike named a structural child but its "
                    "extracted operand or parent scope did not prove that child; "
                    "held out instead of deleting on the enclosing node",
                )
            else:
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_STRIKE_QUOTED_AT_END_SUBUNIT,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.DELETE,
                        selector=TextSelector(
                            match_text=terminal_subunit.match_text,
                            occurrence=-1,
                            occurrence_mode="Last",
                        ),
                    ),
                    target=terminal_subunit.target,
                    extra_provenance_tags=_selector_provenance(
                        (RULE_STRIKE_QUOTED_AT_END_SUBUNIT,)
                    ),
                )
                witness_rule_id = RULE_STRIKE_QUOTED_AT_END_SUBUNIT
        elif _THROUGH_TAIL_STRIKE_RE.search(raw_text) and len(quoted) >= 2:
            old, end = quoted[0], quoted[1]
            op = _make_op(
                StructuralAction.TEXT_PATCH,
                rule_id=RULE_STRIKE_INSERT_THROUGH_TAIL,
                text_patch=TextPatchSpec(
                    kind=TextPatchKindEnum.DELETE,
                    selector=_text_selector(old, end_match_text=end),
                ),
                target=_text_strike_target,
                extra_provenance_tags=_selector_provenance(
                    (RULE_STRIKE_INSERT_THROUGH_TAIL,)
                ),
            )
            witness_rule_id = RULE_STRIKE_INSERT_THROUGH_TAIL
        elif (
            _TAIL_STRIKE_RE.search(raw_text)
            or inverted_tail_anchor_match is not None
        ):
            finding = _finding(
                TAIL_STRIKE_FINDING_RULE_ID,
                "open-ended tail strike ('... and all that follows') not section-representable",
            )
        elif quoted:
            rule_id = (
                RULE_STRIKE_QUOTED_AT_END
                if _QUOTED_STRIKE_AT_END_RE.search(raw_text) is not None
                else RULE_STRIKE
            )
            selector = (
                TextSelector(
                    match_text=quoted[0],
                    occurrence=-1,
                    occurrence_mode="Last",
                )
                if rule_id == RULE_STRIKE_QUOTED_AT_END
                else _text_selector(quoted[0])
            )
            op = _make_op(
                StructuralAction.TEXT_PATCH,
                rule_id=rule_id,
                text_patch=TextPatchSpec(
                    kind=TextPatchKindEnum.DELETE,
                    selector=selector,
                ),
                target=_text_strike_target,
                extra_provenance_tags=_selector_provenance(),
            )
            witness_rule_id = rule_id
        else:
            # Named non-materializable structural strikes are classified before the
            # bare structural-unit path so they produce typed findings, not generic
            # unlowered records.
            if (
                _CHAPTER_ANALYSIS_STRIKE_RE.search(raw_text) is not None
                or _CHAPTER_ANALYSIS_ORDINAL_STRIKE_RE.search(raw_text) is not None
            ):
                # Chapter-analysis / table-of-sections strike family. LawVM's IR
                # has no chapter-analysis node (§2.3: don't promote a
                # jurisdiction-local aggregate to a core node before the shape
                # is shared), so the operation is correctly held out as a typed
                # residual rather than mis-routed into the generic
                # STRIKE_NO_QUOTED_ANCHOR fallback (which would erase the
                # structural reason: there is no section body whose text to
                # delete — the amendment is against the TABLE OF SECTIONS).
                finding = _finding(
                    CHAPTER_ANALYSIS_STRIKE_FINDING_RULE_ID,
                    "table-of-sections / chapter-analysis strike (the amendment is "
                    "against the chapter's TABLE OF SECTIONS, an editorial aggregate, "
                    "not a section body; LawVM has no chapter-analysis node) — held "
                    "out as a typed residual",
                )
            elif (
                section_number_match := _SECTION_NUMBER_STRIKE_RE.search(raw_text)
            ) is not None:
                # A whole-section repeal is executable only when the typed target
                # is exactly the named section under one proven title.  The
                # semicolon-terminated bare-number form otherwise stays a typed
                # residual: chapter/subchapter strikes, descendant targets, and
                # mismatched labels must never widen into a sibling or container.
                exact_section_target = (
                    section_number_match.group("kind").casefold() == "section"
                    and len(address.path) == 2
                    and address.path[0][0] == "title"
                    and address.path[1][0] == "section"
                    and address.path[1][1].casefold()
                    == section_number_match.group("label").casefold()
                )
                if exact_section_target:
                    op = _make_op(
                        StructuralAction.REPEAL,
                        rule_id=RULE_REPEAL_SECTION_NUMBER,
                    )
                    witness_rule_id = RULE_REPEAL_SECTION_NUMBER
                else:
                    finding = _finding(
                        SECTION_NUMBER_STRIKE_FINDING_RULE_ID,
                        "whole-section / chapter strike by bare USC number ('striking "
                        "section N') — recognized but held out as a typed residual "
                        "unless the proven target is exactly the named section",
                    )
            elif (
                _HEADING_STRIKE_RE.search(raw_text) is not None
                or _IN_HEADING_STRIKE_RE.search(
                    re.split(r'["“]', raw_text, maxsplit=1)[0]
                )
                is not None
            ):
                finding = _finding(
                    HEADING_STRIKE_FINDING_RULE_ID,
                    "heading strike not section-representable",
                )
            elif _DESIGNATION_STRIKE_RE.search(raw_text):
                finding = _finding(
                    DESIGNATION_STRIKE_FINDING_RULE_ID,
                    "designation strike not section-representable",
                )
            elif _SENTENCE_STRIKE_RE.search(raw_text):
                finding = _finding(
                    SENTENCE_STRIKE_FINDING_RULE_ID,
                    "sentence strike not section-representable",
                )
            elif (
                payload_node is not None
                and not quoted
                and _STRIKE_FOLLOWING_RE.search(raw_text) is not None
            ):
                # "striking the following: '<X>'" where X lives in a
                # <quotedContent> payload rather than a <quotedText>. The
                # strike's match text is the payload's text (the struck
                # literal). The govinfo USLM converter sometimes packages a
                # multi-line struck block (often a chapter/section heading or
                # a multi-sentence intro) inside <quotedContent> rather than
                # <quotedText> even when no insertion follows. Without this
                # path, the strike falls into STRIKE_NO_QUOTED_ANCHOR, hiding
                # the structural reason behind a generic message and losing the
                # struck text. Lowered as TEXT_REPEAL with the payload's text
                # as the match_text (first occurrence unless 'each place').
                # Source witness: PL 113-188 §301(b)(1) ("by striking the
                # following: '(a) Design of Programs.—'"); PL 110-254
                # ("by striking the following: 'CHAPTER 1201—[RESERVED]'").
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_STRIKE,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.DELETE,
                        selector=_text_selector(payload_node.text or ""),
                    ),
                    target=_text_strike_target,
                    extra_provenance_tags=_selector_provenance(),
                )
                witness_rule_id = RULE_STRIKE
            else:
                # "is amended by striking subsection (X)" — a structural-unit strike (a
                # sub-section REPEAL), no quoted phrase. Lower to a REPEAL of the named
                # node so the dry-run can remove it at sub-section granularity.
                #
                # Compound ``striking X AND redesignating/inserting/... Y`` clauses
                # are common. The leading ``striking <unit>`` lowers to one or more
                # REPEALs; a secondary redesignation is admitted only when the
                # canonical typed redesignate recognizers prove every pair. Other
                # secondary action families remain on the named held-out lane (§1.8).
                # The cut only fires for genuinely different action families — a
                # list strike (``striking (a) and (b)``) is NOT cut.
                strike_text, compound_cut = _extract_strike_prefix(raw_text)
                strike_text, ordinal_present = _strip_strike_ordinal_tiebreaker(
                    strike_text
                )
                compound_redesignate = _parse_strike_redesignate_tail(
                    raw_text, address
                )
                # Pre-computed provenance tag appended to ALL strike ops when the
                # source carried a compound tail (§0 — monotone evidence trail).
                # A proven redesignation is not a held-out tail: its typed witness
                # travels on the ordered RENUMBER members below.
                strike_provenance = (
                    (RULE_STRIKE_REDESIGNATE_COMPOUND,)
                    if compound_redesignate is not None
                    else (RULE_STRIKE_COMPOUND_HELD_OUT,) if compound_cut else ()
                ) + (
                    (RULE_STRIKE_UNIT_ORDINAL_DROPPED,)
                    if ordinal_present
                    else ()
                )
                if compound_cut and compound_redesignate is None:
                    # Emit the typed finding on the held-out tail up-front so it
                    # stays in the accounting even when the strike recognizers
                    # succeed (the strike REPEAL + the held-out finding both land).
                    compound_finding = _finding(
                        STRIKE_COMPOUND_OTHER_ACTION_HELD_OUT_RULE_ID,
                        "strike prefix lowered to a REPEAL; the trailing "
                        "'and <other-action>...' clause is held out as a typed "
                        "residual (a separate op family that cannot be carried on "
                        "the same strike op — §1.8)",
                    )
                    if finding is None:
                        finding = compound_finding
                struck = _strike_structural_unit(strike_text, address)
                struck_explicit_parent = (
                    None
                    if struck is not None
                    else _strike_structural_unit_list_with_explicit_parent(
                        strike_text, address
                    )
                )
                struck_list = (
                    None
                    if struck is not None or struck_explicit_parent is not None
                    else _strike_structural_unit_list(strike_text, address)
                )
                struck_range = (
                    None
                    if (
                        struck is not None
                        or struck_explicit_parent is not None
                        or struck_list is not None
                    )
                    else _strike_unit_range(strike_text, address)
                )
                struck_mixed = (
                    None
                    if (
                        struck is not None
                        or struck_explicit_parent is not None
                        or struck_list is not None
                        or struck_range is not None
                    )
                    else _strike_unit_mixed_range_list(strike_text, address)
                )
                if struck is not None:
                    op = LegalOperation(
                        op_id=instruction_id,
                        sequence=sequence,
                        action=StructuralAction.REPEAL,
                        target=struck,
                        source=source,
                        witness_rule_id=RULE_STRIKE_UNIT,
                        provenance_tags=("us_amendatory", f"target_resolution:{resolution_status}", *_metadata_provenance, *strike_provenance),
                    )
                    address = struck
                    witness_rule_id = RULE_STRIKE_UNIT
                elif struck_explicit_parent is not None:
                    # ``by striking clauses (i) and (ii) of paragraph (1)(B)``
                    # carries a singular explicit parent chain. Emit one typed
                    # REPEAL per child and preserve the parent-context witness
                    # on every operation.
                    for idx, struck_addr in enumerate(struck_explicit_parent):
                        node_op = LegalOperation(
                            op_id=f"{instruction_id}#sp{idx}",
                            sequence=sequence,
                            action=StructuralAction.REPEAL,
                            target=struck_addr,
                            source=source,
                            witness_rule_id=RULE_STRIKE_UNIT_EXPLICIT_PARENT_CONTEXT,
                            provenance_tags=(
                                "us_amendatory",
                                f"target_resolution:{resolution_status}",
                                *_metadata_provenance,
                                RULE_STRIKE_UNIT_EXPLICIT_PARENT_CONTEXT,
                                *strike_provenance,
                            ),
                        )
                        if op is None:
                            op = node_op
                        else:
                            extra_ops.append(node_op)
                    address = struck_explicit_parent[0]
                    witness_rule_id = RULE_STRIKE_UNIT_EXPLICIT_PARENT_CONTEXT
                elif struck_list is not None:
                    # "by striking subsections (a), (c), and (g)" — one REPEAL per named
                    # member. The struck spans are distinct sibling nodes, so the order
                    # is immaterial at the section-text surface (each removes its own
                    # located span); emit in source order.
                    for idx, struck_addr in enumerate(struck_list):
                        node_op = LegalOperation(
                            op_id=f"{instruction_id}#s{idx}",
                            sequence=sequence,
                            action=StructuralAction.REPEAL,
                            target=struck_addr,
                            source=source,
                            witness_rule_id=RULE_STRIKE_UNIT_LIST,
                            provenance_tags=("us_amendatory", f"target_resolution:{resolution_status}", *_metadata_provenance, *strike_provenance),
                        )
                        if op is None:
                            op = node_op
                        else:
                            extra_ops.append(node_op)
                    address = struck_list[0]
                    witness_rule_id = RULE_STRIKE_UNIT_LIST
                elif struck_range is not None:
                    # "by striking paragraphs (1) through (6)" — one REPEAL per member
                    # of the contiguous range, same accounting shape as the list form.
                    range_typo = _STRIKE_UNIT_RANGE_THOUGH_RE.search(strike_text) is not None
                    range_rule = (
                        RULE_STRIKE_UNIT_RANGE_THOUGH
                        if range_typo
                        else RULE_STRIKE_UNIT_RANGE
                    )
                    for idx, struck_addr in enumerate(struck_range):
                        node_op = LegalOperation(
                            op_id=f"{instruction_id}#s{idx}",
                            sequence=sequence,
                            action=StructuralAction.REPEAL,
                            target=struck_addr,
                            source=source,
                            witness_rule_id=range_rule,
                            provenance_tags=(
                                "us_amendatory",
                                f"target_resolution:{resolution_status}",
                                *_metadata_provenance,
                                range_rule,
                                *strike_provenance,
                            ),
                        )
                        if op is None:
                            op = node_op
                        else:
                            extra_ops.append(node_op)
                    address = struck_range[0]
                    witness_rule_id = range_rule
                    if range_typo and finding is None:
                        finding = _finding(
                            RULE_STRIKE_UNIT_RANGE_THOUGH,
                            "range connector used the source typo 'though' "
                            "for 'through'; lowerable only through the named "
                            "historical-tolerance rule and strict-rejectable",
                        )
                elif struck_mixed is not None:
                    # ``subsections (d) through (h) and subsection (j)`` — the
                    # typed mixed-list parser has already expanded the explicit
                    # range and repeated-noun separator without widening the
                    # target beyond the named sibling kind.
                    for idx, struck_addr in enumerate(struck_mixed):
                        node_op = LegalOperation(
                            op_id=f"{instruction_id}#m{idx}",
                            sequence=sequence,
                            action=StructuralAction.REPEAL,
                            target=struck_addr,
                            source=source,
                            witness_rule_id=RULE_STRIKE_UNIT_MIXED_RANGE_LIST,
                            provenance_tags=(
                                "us_amendatory",
                                f"target_resolution:{resolution_status}",
                                *_metadata_provenance,
                                RULE_STRIKE_UNIT_MIXED_RANGE_LIST,
                                *strike_provenance,
                            ),
                        )
                        if op is None:
                            op = node_op
                        else:
                            extra_ops.append(node_op)
                    address = struck_mixed[0]
                    witness_rule_id = RULE_STRIKE_UNIT_MIXED_RANGE_LIST
                else:
                    finding = _finding(
                        (
                            STRIKE_UNIT_ORDINAL_DROPPED_FINDING_RULE_ID
                            if ordinal_present
                            else STRIKE_NO_QUOTED_ANCHOR_FINDING_RULE_ID
                        ),
                        (
                            "structural strike carried an ordinal qualifier, but "
                            "the labelled unit could not be recognized after the "
                            "qualifier was removed; held out as a typed residual"
                            if ordinal_present
                            else "strike with no quoted string and no recognizable structural "
                            "unit (the form 'strike X' needs a quoted X or a named "
                            "sub-unit like 'subsection (a)')"
                        ),
                    )
                if op is not None and ordinal_present and finding is None:
                    finding = _finding(
                        STRIKE_UNIT_ORDINAL_DROPPED_FINDING_RULE_ID,
                        "structural strike names an ordinal occurrence (the first/second "
                        "paragraph (X)); LegalAddress retains the label but cannot "
                        "encode duplicate-label position. The ordinal was dropped "
                        "for matching, so strict consumers may reject this candidate "
                        "when duplicate labels are present (§1.1).",
                    )
                if compound_redesignate is not None and op is not None:
                    # Preserve the enacted order: strike members are emitted first,
                    # then the explicitly proven redesignation pairs. The final
                    # compound-group seam stamps all members with one atomic
                    # ``group_id`` so a failed member cannot half-apply the act.
                    for idx, (from_addr, to_addr) in enumerate(
                        compound_redesignate.pairs
                    ):
                        extra_ops.append(
                            LegalOperation(
                                op_id=f"{instruction_id}#rd{idx}",
                                sequence=sequence,
                                action=StructuralAction.RENUMBER,
                                target=from_addr,
                                destination=to_addr,
                                source=source,
                                witness_rule_id=compound_redesignate.witness_rule_id,
                                provenance_tags=(
                                    "us_amendatory",
                                    f"target_resolution:{resolution_status}",
                                    *_metadata_provenance,
                                    RULE_STRIKE_REDESIGNATE_COMPOUND,
                                    compound_redesignate.witness_rule_id,
                                ),
                            )
                        )
    elif (
        family == "insert_after"
        and _flush_sentence_match(raw_text) is not None
        and _FUTURE_EFFECTIVE_RE.search(raw_text) is None
    ):
        finding = _finding(
            FLUSH_SENTENCE_FINDING_RULE_ID,
            "insert-after names a flush sentence, an unlabeled source-tree "
            "continuation whose exact child boundary is not proven; held out "
            "rather than inventing a sibling identity",
        )
    elif family == "insert_after":
        section_heading_anchor = _INSERT_AFTER_SECTION_HEADING_RE.search(raw_text)
        container_heading_anchor = _INSERT_AFTER_CONTAINER_HEADING_RE.search(raw_text)
        nested_anchor = _NESTED_SECTION_INSERT_RE.search(raw_text)
        consisting_head = _INSERT_NODE_AFTER_CONSISTING_HEAD_RE.search(raw_text)
        consisting_tail = _INSERT_NODE_AFTER_CONSISTING_TAIL_RE.search(raw_text)
        node_anchor = _INSERT_NODE_AFTER_RE.search(raw_text)
        such_node_anchor = _INSERT_NODE_AFTER_SUCH_RE.search(raw_text)
        node_before_prefix = _insert_node_before_prefix_match(
            re.split(r'["“]', raw_text, maxsplit=1)[0]
        )
        insert_at_end_anchor = _INSERT_AT_END_SUBUNIT_RE.search(raw_text)
        insert_at_end_new_subunit = _INSERT_AT_END_NEW_SUBUNIT_RE.search(
            re.split(r'["“]', raw_text, maxsplit=1)[0]
        )
        explicit_target_list = _parse_explicit_subunit_target_list(raw_text)
        quoted_anchor_match = _INSERT_AFTER_QUOTED_ANCHOR_RE.search(raw_text)
        quoted_anchor_typed_pair = (
            quoted_anchor_match is not None
            and len(quoted) == 2
            and payload_node is None
            and _collapse_inner_ws(quoted[1])
            == _collapse_inner_ws(quoted_anchor_match.group("anchor") or "")
        )
        consisting_span_ok = (
            consisting_head is not None
            and consisting_tail is not None
            and consisting_head.start() < consisting_tail.start()
            and consisting_tail.start() - consisting_head.end() <= 600
            and _INSERT_NODE_AFTER_CONSISTING_SEPARATOR_RE.fullmatch(
                raw_text[consisting_head.end() : consisting_tail.start()]
            )
            is not None
        )
        if consisting_span_ok:
            # ``inserting after section N a new section M consisting of`` names
            # both sides of a section sibling splice in the source chapeau.  The
            # host must already be a typed chapter/subchapter/part target, and
            # the payload must expose exactly one matching section child; do not
            # derive a host from a live tree or from the payload catchline alone.
            assert consisting_head is not None
            assert consisting_tail is not None
            anchor_label = consisting_head.group("anchor") or ""
            new_label = consisting_tail.group("new") or ""
            payload_child = (
                payload_node.children[0]
                if payload_node is not None and len(payload_node.children) == 1
                else None
            )
            payload_number = (
                _new_section_number_from_payload(payload_node.text or "")
                if payload_node is not None
                else None
            )
            proof_ok = (
                (consisting_head.group("where") or "").casefold() == "after"
                and address.leaf_kind() in {"chapter", "subchapter", "part"}
                and payload_node is not None
                and payload_node.kind is IRNodeKind.CONTENT
                and bool(payload_node.text)
                and payload_child is not None
                and payload_child.kind is IRNodeKind.SECTION
                and payload_child.label is not None
                and payload_child.label.casefold() == new_label.casefold()
                and payload_number is not None
                and payload_number.casefold() == new_label.casefold()
                and anchor_label.casefold() != new_label.casefold()
            )
            if not proof_ok:
                finding = _finding(
                    INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID,
                    "section-consisting insert requires an after-direction chapter, "
                    "subchapter, or part host plus one typed section payload whose "
                    "catchline matches the source-created label; held out",
                )
            else:
                assert payload_node is not None
                op = _make_op(
                    StructuralAction.INSERT,
                    rule_id=RULE_INSERT_NODE_AFTER_CONSISTING,
                    payload=payload_node,
                    anchor=LegalAddress(
                        path=(*address.path, ("section", anchor_label))
                    ),
                    target=LegalAddress(
                        path=(*address.path, ("section", new_label))
                    ),
                    extra_provenance_tags=(RULE_INSERT_NODE_AFTER_CONSISTING,),
                )
                witness_rule_id = RULE_INSERT_NODE_AFTER_CONSISTING
        elif insert_at_end_new_subunit is not None:
            # ``inserting at the end the following new subparagraph`` names the
            # host but not an existing child anchor.  Admit only one typed
            # quotedContent child whose source kind is exactly the noun in the
            # chapeau and whose parent kind is the resolved host.  The operation
            # intentionally keeps ``anchor == target == host``: the core/dry-run
            # append seam indexes the payload child beneath that typed host.
            new_kind = (insert_at_end_new_subunit.group("kind") or "").lower()
            parent_kind = {
                "subsection": "section",
                "paragraph": "subsection",
                "subparagraph": "paragraph",
                "clause": "subparagraph",
                "subclause": "clause",
            }.get(new_kind, "")
            payload_child = (
                payload_node.children[0]
                if payload_node is not None and len(payload_node.children) == 1
                else None
            )
            payload_child_kind = (
                payload_child.attrs.get("source_kind", payload_child.kind.value)
                if payload_child is not None
                else ""
            )
            payload_child_label = (
                payload_child.label if payload_child is not None else None
            )
            payload_leading_label = (
                _leading_payload_label(payload_node.text or "")
                if payload_node is not None
                else None
            )
            proof_ok = (
                payload_node is not None
                and payload_node.kind is IRNodeKind.CONTENT
                and bool(payload_node.text)
                and payload_child is not None
                and bool(payload_child_label)
                and payload_child_kind == new_kind
                and payload_leading_label is not None
                and payload_leading_label.casefold() == payload_child_label.casefold()
                and address.leaf_kind() == parent_kind
            )
            if not proof_ok:
                finding = _finding(
                    INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID,
                    "host-only insert-at-end requires exactly one typed quotedContent "
                    "child matching the new sub-unit noun and the resolved parent; "
                    "held out rather than inventing a child address",
                )
            else:
                assert payload_node is not None
                op = _make_op(
                    StructuralAction.INSERT,
                    rule_id=RULE_INSERT_AT_END_NEW_SUBUNIT,
                    payload=payload_node,
                    anchor=address,
                    target=address,
                    extra_provenance_tags=(RULE_INSERT_AT_END_NEW_SUBUNIT,),
                )
                witness_rule_id = RULE_INSERT_AT_END_NEW_SUBUNIT
        elif insert_at_end_anchor is not None:
            # The source names the exact child node and supplies either one
            # inline quotedText sentence or one typed quotedContent block.
            # Refine the already-resolved target only by that typed anchor; do
            # not infer a sibling or scan the payload for a structural
            # destination.
            anchor_segment = (
                (insert_at_end_anchor.group("kind") or "").lower(),
                insert_at_end_anchor.group("label") or "",
            )
            child_address = (
                address
                if address.path and address.path[-1] == anchor_segment
                else LegalAddress(path=(*address.path, anchor_segment))
            )
            inline_payload_text = quoted[0] if len(quoted) == 1 else ""
            structured_payload = payload_node if not quoted else None
            payload_text = (
                inline_payload_text
                if payload_node is None
                else payload_node.text or ""
            )
            proof_ok = (
                child_address.leaf_kind()
                == (insert_at_end_anchor.group("kind") or "").lower()
                and child_address.leaf_label()
                == insert_at_end_anchor.group("label")
                and bool(payload_text)
                and (
                    (payload_node is None and len(quoted) == 1)
                    or structured_payload is not None
                )
            )
            if not proof_ok:
                finding = _finding(
                    INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID,
                    "typed insert-at-end child anchor requires one inline quotedText "
                    "or one typed quotedContent payload and an exact resolved child "
                    "path; held out rather than widening the append target",
                )
            else:
                op = _make_op(
                    StructuralAction.INSERT,
                    rule_id=RULE_INSERT_AT_END_SUBUNIT,
                    payload=(
                        structured_payload
                        if structured_payload is not None
                        else IRNode(kind=IRNodeKind.CONTENT, text=payload_text)
                    ),
                    anchor=child_address,
                    target=child_address,
                    extra_provenance_tags=(RULE_INSERT_AT_END_SUBUNIT,),
                )
                address = child_address
                witness_rule_id = RULE_INSERT_AT_END_SUBUNIT
        elif (
            explicit_target_list is not None
            and len(quoted) >= 2
            and node_anchor is None
            and section_heading_anchor is None
            and container_heading_anchor is None
            and nested_anchor is None
        ):
            # The chapeau names multiple concrete sub-units, so fan the same
            # phrase patch out over those typed nodes.  A section-wide first
            # occurrence would otherwise edit only (a)(2) and silently miss
            # (c), violating the source mutation boundary.
            anchor_text = quoted[1]
            replacement = _join_insert_after(anchor_text, quoted[0])
            for idx, chain in enumerate(explicit_target_list.chains):
                target = LegalAddress(path=(*address.path, *chain))
                member = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_INSERT_AFTER,
                    operation_id=f"{instruction_id}#t{idx}",
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(anchor_text, each_place=False),
                        replacement=replacement,
                    ),
                    target=target,
                    extra_provenance_tags=(RULE_EXPLICIT_SUBUNIT_TARGET_LIST,),
                )
                if op is None:
                    op = member
                else:
                    extra_ops.append(member)
            address = LegalAddress(path=(*address.path, *explicit_target_list.chains[0]))
            witness_rule_id = RULE_INSERT_AFTER
        elif node_before_prefix is not None:
            # ``before subsection (b), as redesignated by paragraph (2), by
            # inserting the following`` puts the placement anchor before the
            # action verb.  Admit only the same typed sibling proof as the
            # ordinary ``inserting before ... the following`` lane: one
            # quotedContent child, matching source kind, an exact parent host,
            # and a distinct payload label.  The source-order normalization is
            # recorded separately so strict consumers can reject it without
            # losing the original INSERT intent.
            anchor_kind = (node_before_prefix.group("kind") or "").lower()
            anchor_label = (
                node_before_prefix.group("label_p")
                or node_before_prefix.group("label_s")
                or ""
            )
            parent_kind = (
                _USC_LEVELS[_USC_LEVELS.index(anchor_kind) - 1]
                if anchor_kind in _USC_LEVELS and _USC_LEVELS.index(anchor_kind) > 0
                else "section"
                if anchor_kind == _USC_LEVELS[0]
                else ""
            )
            payload_child = (
                payload_node.children[0]
                if payload_node is not None and len(payload_node.children) == 1
                else None
            )
            payload_child_kind = (
                payload_child.attrs.get("source_kind", payload_child.kind.value)
                if payload_child is not None
                else ""
            )
            payload_label = payload_child.label if payload_child is not None else None
            payload_leading_label = (
                _leading_payload_label(payload_node.text or "")
                if payload_node is not None
                else None
            )
            host_address: LegalAddress | None
            if (
                address.path
                and address.path[-1] == (anchor_kind, anchor_label)
            ):
                host_address = address.parent()
            elif address.leaf_kind() == parent_kind:
                host_address = address
            else:
                host_address = None
            proof_ok = (
                payload_node is not None
                and payload_node.kind is IRNodeKind.CONTENT
                and bool(payload_node.text)
                and payload_child is not None
                and bool(payload_label)
                and payload_child_kind == anchor_kind
                and payload_leading_label is not None
                and payload_leading_label.casefold() == payload_label.casefold()
                and payload_label.casefold() != anchor_label.casefold()
                and bool(parent_kind)
                and host_address is not None
            )
            if not proof_ok:
                finding = _finding(
                    INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID,
                    "source-order before-insert requires one typed quotedContent "
                    "child matching the named anchor kind, a distinct child label, "
                    "and an exact parent host; held out rather than inventing a "
                    "sibling address",
                )
            else:
                assert payload_node is not None
                assert payload_label is not None
                assert host_address is not None
                anchor_address = LegalAddress(
                    path=(*host_address.path, (anchor_kind, anchor_label))
                )
                target_address = LegalAddress(
                    path=(*host_address.path, (anchor_kind, payload_label))
                )
                op = _make_op(
                    StructuralAction.INSERT,
                    rule_id=RULE_INSERT_NODE_BEFORE_PREFIX,
                    payload=payload_node,
                    anchor=anchor_address,
                    target=target_address,
                    extra_provenance_tags=(
                        RULE_INSERT_NODE_BEFORE_PREFIX,
                        RULE_INSERT_NODE_EXPLICIT_SUBUNIT_SCOPE,
                    ),
                )
                witness_rule_id = RULE_INSERT_NODE_BEFORE_PREFIX
        elif such_node_anchor is not None:
            # ``inserting after such subparagraph (X) the following new
            # subparagraph`` names an inherited predecessor explicitly. Admit
            # only one typed quotedContent child of the same kind, under the
            # exact parent already resolved for the instruction. The operation
            # keeps the predecessor as anchor and the payload label as target;
            # no live-tree scan or raw payload marker may widen the host.
            anchor_kind = (such_node_anchor.group("kind") or "").lower()
            anchor_label = such_node_anchor.group("label") or ""
            parent_kind = (
                _USC_LEVELS[_USC_LEVELS.index(anchor_kind) - 1]
                if anchor_kind in _USC_LEVELS and _USC_LEVELS.index(anchor_kind) > 0
                else "section"
                if anchor_kind == _USC_LEVELS[0]
                else ""
            )
            payload_child = (
                payload_node.children[0]
                if payload_node is not None and len(payload_node.children) == 1
                else None
            )
            payload_child_kind = (
                payload_child.attrs.get("source_kind", payload_child.kind.value)
                if payload_child is not None
                else ""
            )
            payload_label = payload_child.label if payload_child is not None else None
            payload_leading_label = (
                _leading_payload_label(payload_node.text or "")
                if payload_node is not None
                else None
            )
            host_address: LegalAddress | None
            if address.path and address.path[-1] == (anchor_kind, anchor_label):
                host_address = address.parent()
            elif address.leaf_kind() == parent_kind:
                host_address = address
            else:
                host_address = None
            proof_ok = (
                payload_node is not None
                and payload_node.kind is IRNodeKind.CONTENT
                and bool(payload_node.text)
                and payload_child is not None
                and bool(payload_label)
                and payload_child_kind == anchor_kind
                and payload_leading_label is not None
                and payload_leading_label.casefold() == payload_label.casefold()
                and payload_label.casefold() != anchor_label.casefold()
                and bool(parent_kind)
                and host_address is not None
            )
            if not proof_ok:
                finding = _finding(
                    INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID,
                    "inherited such-anchor insert requires one typed quotedContent "
                    "child matching the anchor kind, a distinct child label, and "
                    "an exact parent host; held out rather than inventing a sibling",
                )
            else:
                assert payload_node is not None
                assert payload_label is not None
                assert host_address is not None
                anchor_address = LegalAddress(
                    path=(*host_address.path, (anchor_kind, anchor_label))
                )
                target_address = LegalAddress(
                    path=(*host_address.path, (anchor_kind, payload_label))
                )
                op = _make_op(
                    StructuralAction.INSERT,
                    rule_id=RULE_INSERT_NODE_AFTER_SUCH,
                    payload=payload_node,
                    anchor=anchor_address,
                    target=target_address,
                    extra_provenance_tags=(
                        RULE_INSERT_NODE_AFTER_SUCH,
                        RULE_INSERT_NODE_EXPLICIT_SUBUNIT_SCOPE,
                    ),
                )
                witness_rule_id = RULE_INSERT_NODE_AFTER_SUCH
        elif _INSERT_AFTER_QUOTED_ITEM_RE.search(raw_text) is not None:
            # ``inserting after the item relating to “OLD” the following new
            # item: <quotedContent>NEW</quotedContent>`` carries a typed quoted
            # anchor and a childless phrase payload.  Require both channels to
            # agree before minting the text patch; editorial table forms and
            # payload mismatches stay visible as residuals.
            quoted_item_insert = _parse_insert_after_quoted_item(
                raw_text,
                address,
                quoted,
                payload_node,
            )
            if quoted_item_insert is None:
                if _CHAPTER_ANALYSIS_INSERT_RE.search(raw_text) is not None:
                    finding = _finding(
                        CHAPTER_ANALYSIS_INSERT_FINDING_RULE_ID,
                        "table-of-sections / chapter-analysis insert (LawVM has no "
                        "chapter-analysis node); held out as a typed residual",
                    )
                elif _CHAPTER_TABLE_INSERT_RE.search(raw_text) is not None:
                    finding = _finding(
                        CHAPTER_TABLE_INSERT_FINDING_RULE_ID,
                        "table-of-chapters insert targets the USC editorial chapter-list "
                        "apparatus, not a statutory node; LawVM has no table node and "
                        "holds it out as a typed residual",
                    )
                else:
                    finding = _finding(
                        INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID,
                        "quoted item insert-after matched the surface form but its "
                        "typed anchor, replacement, target scope, or suffix was not "
                        "proven; held out rather than granting raw-text authority",
                    )
            else:
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_INSERT_AFTER_QUOTED_ITEM_ANCHOR,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(quoted_item_insert.anchor),
                        replacement=_join_insert_after(
                            quoted_item_insert.anchor,
                            quoted_item_insert.replacement,
                        ),
                    ),
                    extra_provenance_tags=(RULE_INSERT_AFTER_QUOTED_ITEM_ANCHOR,),
                )
                witness_rule_id = RULE_INSERT_AFTER_QUOTED_ITEM_ANCHOR
        elif _INSERT_AFTER_UNQUOTED_ITEM_RE.search(raw_text) is not None:
            # ``inserting after the item relating to <description> the
            # following: <quotedContent>...</quotedContent>`` carries one
            # unquoted statutory-list anchor and one typed phrase payload.
            # Require exact source/payload equality and a resolved USC
            # section/sub-unit target before emitting a text patch.
            unquoted_item_insert = _parse_insert_after_unquoted_item(
                raw_text,
                address,
                payload_node,
            )
            if unquoted_item_insert is None:
                if _CHAPTER_ANALYSIS_INSERT_RE.search(raw_text) is not None:
                    finding = _finding(
                        CHAPTER_ANALYSIS_INSERT_FINDING_RULE_ID,
                        "table-of-sections / chapter-analysis insert (LawVM has no "
                        "chapter-analysis node); held out as a typed residual",
                    )
                elif (
                    _CHAPTER_TABLE_INSERT_RE.search(raw_text) is not None
                    and (
                        "item relating to chapter" in raw_text.lower()
                        or "items relating to chapter" in raw_text.lower()
                    )
                ):
                    finding = _finding(
                        CHAPTER_TABLE_INSERT_FINDING_RULE_ID,
                        "table-of-chapters insert targets the USC editorial chapter-list "
                        "apparatus, not a statutory node; LawVM has no table node and "
                        "holds it out as a typed residual",
                    )
                else:
                    finding = _finding(
                        INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID,
                        "unquoted item insert-after matched the surface form but its "
                        "typed replacement, target scope, or compound suffix was not "
                        "proven; held out rather than granting raw-text authority",
                    )
            else:
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_INSERT_AFTER_UNQUOTED_ITEM_ANCHOR,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(unquoted_item_insert.anchor),
                        replacement=_join_insert_after(
                            unquoted_item_insert.anchor,
                            unquoted_item_insert.replacement,
                        ),
                    ),
                    extra_provenance_tags=tuple(
                        tag
                        for tag in (
                            RULE_INSERT_AFTER_UNQUOTED_ITEM_ANCHOR,
                            unquoted_item_insert.normalization_rule_id,
                        )
                        if tag
                    ),
                )
                witness_rule_id = RULE_INSERT_AFTER_UNQUOTED_ITEM_ANCHOR
        elif (
            quoted_anchor_match is not None
            and not quoted_anchor_typed_pair
        ):
            # ``inserting “NEW” after “OLD”`` carries only NEW in typed
            # quotedText; the OLD span is a bounded quoted source anchor. Both
            # channels must agree before the phrase patch is authorized.
            quoted_anchor_insert = _parse_insert_after_quoted_anchor(
                raw_text,
                address,
                quoted,
                payload_node,
            )
            if quoted_anchor_insert is None:
                finding = _finding(
                    INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID,
                    "quoted-anchor insert matched the surface form but its typed "
                    "replacement, target scope, or compound suffix was not proven; "
                    "held out rather than granting raw-text authority",
                )
            else:
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_INSERT_AFTER_QUOTED_ANCHOR,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(quoted_anchor_insert.anchor),
                        replacement=_join_insert_after(
                            quoted_anchor_insert.anchor,
                            quoted_anchor_insert.replacement,
                        ),
                    ),
                    extra_provenance_tags=(RULE_INSERT_AFTER_QUOTED_ANCHOR,),
                )
                witness_rule_id = RULE_INSERT_AFTER_QUOTED_ANCHOR
        elif _INSERT_BEFORE_UNQUOTED_ITEM_RE.search(raw_text) is not None:
            # ``inserting before the item relating to <description> the
            # following new item: “...”`` carries one unquoted statutory-list
            # anchor and one typed quoted replacement. Require both channels to
            # agree before emitting the phrase patch; a compound suffix or
            # payload channel remains the ordinary typed residual.
            unquoted_item_insert = _parse_insert_before_unquoted_item(
                raw_text,
                address,
                quoted,
                payload_node,
            )
            if unquoted_item_insert is None:
                if _CHAPTER_ANALYSIS_INSERT_RE.search(raw_text) is not None:
                    finding = _finding(
                        CHAPTER_ANALYSIS_INSERT_FINDING_RULE_ID,
                        "table-of-sections / chapter-analysis insert (LawVM has no "
                        "chapter-analysis node); held out as a typed residual",
                    )
                elif (
                    _CHAPTER_TABLE_INSERT_RE.search(raw_text) is not None
                    and (
                        "item relating to chapter" in raw_text.lower()
                        or "items relating to chapter" in raw_text.lower()
                    )
                ):
                    finding = _finding(
                        CHAPTER_TABLE_INSERT_FINDING_RULE_ID,
                        "table-of-chapters insert targets the USC editorial chapter-list "
                        "apparatus, not a statutory node; LawVM has no table node and "
                        "holds it out as a typed residual",
                    )
                else:
                    finding = _finding(
                        INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID,
                        "unquoted item insert-before matched the surface form but its "
                        "typed replacement, target scope, or compound suffix was not "
                        "proven; held out rather than granting raw-text authority",
                    )
            else:
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_INSERT_BEFORE_UNQUOTED_ITEM_ANCHOR,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(unquoted_item_insert.anchor),
                        replacement=_join_insert_before_list_item(
                            unquoted_item_insert.anchor,
                            unquoted_item_insert.replacement,
                        ),
                    ),
                    extra_provenance_tags=tuple(
                        tag
                        for tag in (
                            RULE_INSERT_BEFORE_UNQUOTED_ITEM_ANCHOR,
                            unquoted_item_insert.normalization_rule_id,
                        )
                        if tag
                    ),
                )
                witness_rule_id = RULE_INSERT_BEFORE_UNQUOTED_ITEM_ANCHOR
        elif _INSERT_AFTER_UNQUOTED_ANCHOR_RE.search(raw_text) is not None:
            # ``inserting after review the following “...”`` carries one
            # unquoted lexical anchor and one typed quotedText replacement.
            # Require the complete source-owned pair before emitting a phrase
            # patch; a trailing compound clause or capture mismatch stays on
            # the existing insert residual rather than dropping the tail.
            unquoted_insert = _parse_insert_after_unquoted_anchor(
                raw_text,
                address,
                quoted,
                payload_node,
            )
            if unquoted_insert is None:
                finding = _finding(
                    INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID,
                    "unquoted-anchor insert matched the surface form but its "
                    "typed replacement, target scope, or compound suffix was not "
                    "proven; held out rather than granting raw-text authority",
                )
            else:
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_INSERT_AFTER_UNQUOTED_ANCHOR,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(unquoted_insert.anchor),
                        replacement=_join_insert_after(
                            unquoted_insert.anchor,
                            unquoted_insert.replacement,
                        ),
                    ),
                    extra_provenance_tags=(RULE_INSERT_AFTER_UNQUOTED_ANCHOR,),
                )
                witness_rule_id = RULE_INSERT_AFTER_UNQUOTED_ANCHOR
        elif section_heading_anchor is not None:
            # The section heading is not part of the statutory-text node.  A
            # source-owned ``after the heading`` instruction therefore means the
            # new subsection is the first child of the named section.  Admit it
            # only when the target is exactly a bare section and the typed payload
            # opens with a subsection marker; never broaden a scoped child target
            # or infer a sibling from a later marker in the payload.
            payload_text = payload_node.text if payload_node is not None else ""
            normalized_structural_quotes = False
            if payload_node is not None:
                normalized_payload_text, normalized_structural_quotes = (
                    _normalize_structural_quote_markers(payload_text)
                )
                if normalized_structural_quotes:
                    payload_node = IRNode(
                        kind=payload_node.kind,
                        label=payload_node.label,
                        text=normalized_payload_text,
                        attrs=payload_node.attrs,
                        children=payload_node.children,
                    )
                    payload_text = normalized_payload_text
            payload_label = _leading_payload_label(payload_text)
            proof_ok = (
                payload_node is not None
                and bool(payload_text)
                and address.leaf_kind() == "section"
                and payload_label is not None
                and _label_level(payload_label, 0) == "subsection"
            )
            if not proof_ok:
                finding = _finding(
                    INSERT_AFTER_HEADING_MISSING_PROOF_FINDING_RULE_ID,
                    "section-heading insert requires a bare section target and a "
                    "typed quotedContent payload opening with a subsection marker; "
                    "held out rather than widening the mutation boundary",
                )
            else:
                assert payload_node is not None
                op = _make_op(
                    StructuralAction.INSERT,
                    rule_id=RULE_INSERT_AFTER_SECTION_HEADING,
                    payload=payload_node,
                    anchor=address,
                    target=address,
                    extra_provenance_tags=(
                        RULE_INSERT_AFTER_SECTION_HEADING,
                        *(
                            (RULE_NORMALIZE_STRUCTURAL_QUOTE_MARKERS,)
                            if normalized_structural_quotes
                            else ()
                        ),
                    ),
                )
                witness_rule_id = RULE_INSERT_AFTER_SECTION_HEADING
                if normalized_structural_quotes:
                    finding = _finding(
                        STRUCTURAL_QUOTE_MARKER_NORMALIZATION_FINDING_RULE_ID,
                        "nested quotedContent structural markers carried repeated "
                        "USLM wrapper quotes; normalized them to the typed marker "
                        "spacing before replay",
                    )
        elif container_heading_anchor is not None:
            # The container heading is a legal placement anchor, while the
            # payload's single explicit section catchline owns the created node.
            # This is the same typed identity proof used for table-anchored section
            # inserts, but deliberately distinct from the editorial table family.
            payload_text = payload_node.text if payload_node is not None else ""
            section_slices = _split_new_section_payload(payload_text)
            container_kind = (container_heading_anchor.group("kind") or "").lower()
            container_label = container_heading_anchor.group("label") or ""
            target_container = address.leaf_kind()
            new_section_number = _new_section_number_from_payload(payload_text)
            insert_title = _address_title(address)
            proof_ok = (
                payload_node is not None
                and bool(payload_text)
                and target_container == container_kind
                and address.leaf_label().casefold() == container_label.casefold()
                and bool(insert_title)
                and len(section_slices) == 1
                and new_section_number is not None
            )
            if not proof_ok:
                finding = _finding(
                    INSERT_AFTER_HEADING_MISSING_PROOF_FINDING_RULE_ID,
                    "container-heading insert requires a matching typed container "
                    "target and exactly one section catchline in quotedContent; "
                    "held out rather than inventing a destination section",
                )
            else:
                assert payload_node is not None
                assert new_section_number is not None
                op = _make_op(
                    StructuralAction.INSERT,
                    rule_id=RULE_INSERT_AFTER_CONTAINER_HEADING,
                    payload=payload_node,
                    anchor=address,
                    target=LegalAddress(
                        path=(
                            ("title", insert_title),
                            ("section", new_section_number),
                        )
                    ),
                    extra_provenance_tags=(RULE_INSERT_AFTER_CONTAINER_HEADING,),
                )
                witness_rule_id = RULE_INSERT_AFTER_CONTAINER_HEADING
        elif nested_anchor is not None:
            # The source wording places the new section after a paragraph inside
            # the existing host section.  That nested location cannot itself be a
            # section sibling, so admit the operation only when several typed
            # witnesses prove the intended section-level mutation:
            #   * the resolved target is exactly the bare host section;
            #   * the nested prose names that same host section;
            #   * the payload contains one, and only one, explicit section catchline;
            #   * the created label is distinct from the occupied host label; and
            #   * the enacted direction is AFTER (the witnessed PL family).
            #
            # This is structural elaboration, not a raw-text fallback: the source
            # target and typed payload own both sides of the mutation boundary.
            payload_text = payload_node.text if payload_node is not None else ""
            section_slices = _split_new_section_payload(payload_text)
            host_section = _section_scoped(address)
            nested_section = nested_anchor.group("section") or ""
            new_section_number = _new_section_number_from_payload(payload_text)
            insert_title = _address_title(host_section)
            proof_ok = (
                (nested_anchor.group("where") or "").lower() == "after"
                and payload_node is not None
                and bool(payload_text)
                and len(section_slices) == 1
                and new_section_number is not None
                and host_section.path == address.path
                and host_section.leaf_kind() == "section"
                and host_section.leaf_label() == nested_section
                and bool(insert_title)
                and new_section_number != host_section.leaf_label()
            )
            if not proof_ok:
                finding = _finding(
                    NESTED_SECTION_INSERT_FINDING_RULE_ID,
                    "nested paragraph/subsection placement could not be proven as "
                    "a section-level insert: the source host, direction, and a "
                    "single distinct payload catchline must agree; held out rather "
                    "than widening or hijacking the target",
                )
            else:
                assert payload_node is not None
                assert new_section_number is not None
                op = _make_op(
                    StructuralAction.INSERT,
                    rule_id=RULE_INSERT_NESTED_SECTION_AFTER_HOST,
                    payload=payload_node,
                    anchor=host_section,
                    target=LegalAddress(
                        path=(
                            ("title", insert_title),
                            ("section", new_section_number),
                        )
                    ),
                    extra_provenance_tags=(RULE_INSERT_NESTED_SECTION_AFTER_HOST,),
                )
                # Keep the source-shape recovery visible even though the candidate
                # is accepted on the proof title.  Strict consumers can reject the
                # finding while permissive dry-runs can exercise the typed INSERT.
                finding = _finding(
                    RULE_INSERT_NESTED_SECTION_AFTER_HOST,
                    "nested paragraph/subsection anchor normalized to its explicitly "
                    "named host section because the typed payload carries one "
                    "distinct section catchline; strict consumers may reject this "
                    "source-shape recovery",
                )
                witness_rule_id = RULE_INSERT_NESTED_SECTION_AFTER_HOST
        elif len(quoted) >= 2 and node_anchor is None:
            following_match = _INSERT_RELATIVE_QUOTED_CONTENT_RE.search(raw_text)
            if following_match is not None:
                # The relative-anchor following drafting order carries the
                # anchor first, unlike the ordinary two-quote insert order.
                # Require the typed anchor capture to equal the first quoted
                # operand before constructing the patch.
                anchor_text = _collapse_inner_ws(
                    following_match.group("anchor") or ""
                )
                qualified_label = following_match.group("new_label")
                if qualified_label is not None:
                    # A structural qualifier belongs to a typed quotedContent
                    # block, not to a second inline quotedText operand. Keep the
                    # source shape residual rather than letting a phrase swap
                    # smuggle a new node through the qualifier.
                    finding = _finding(
                        INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID,
                        "qualified following-insert requires a typed quotedContent "
                        "payload; held out rather than treating the qualifier as "
                        "an untyped phrase operand",
                    )
                elif anchor_text != _collapse_inner_ws(quoted[0]):
                    finding = _finding(
                        INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID,
                        "following-insert anchor did not match the first typed "
                        "quoted operand; held out rather than swapping operands",
                    )
                else:
                    new_text = quoted[1]
                    where = (following_match.group("where") or "after").lower()
                    if where == "before":
                        replacement = _join_insert_before(anchor_text, new_text)
                        rule_id = RULE_INSERT_BEFORE
                    else:
                        replacement = _join_insert_after(anchor_text, new_text)
                        rule_id = RULE_INSERT_AFTER
                    body_anchor_occurrence = (
                        where == "after"
                        and paragraph_heading_body_source_witness
                        and _is_unqualified_paragraph_body_anchor_insert(
                            target=address,
                            raw_text=raw_text,
                        )
                    )
                    op = _make_op(
                        StructuralAction.TEXT_PATCH,
                        rule_id=rule_id,
                        text_patch=TextPatchSpec(
                            kind=TextPatchKindEnum.REPLACE,
                            selector=_text_selector(
                                anchor_text,
                                occurrence=1 if body_anchor_occurrence else None,
                            ),
                            replacement=replacement,
                        ),
                        extra_provenance_tags=_selector_provenance(
                            (RULE_PARAGRAPH_BODY_ANCHOR_OCCURRENCE,)
                            if body_anchor_occurrence
                            else ()
                        ),
                    )
                    witness_rule_id = rule_id
            else:
                new_text, anchor_text = quoted[0], quoted[1]
                if _insert_word_anchor_direction(raw_text) == "before":
                    replacement = _join_insert_before(anchor_text, new_text)
                    rule_id = RULE_INSERT_BEFORE
                else:
                    replacement = _join_insert_after(anchor_text, new_text)
                    rule_id = RULE_INSERT_AFTER
                body_anchor_occurrence = (
                    _insert_word_anchor_direction(raw_text) != "before"
                    and paragraph_heading_body_source_witness
                    and _is_unqualified_paragraph_body_anchor_insert(
                        target=address,
                        raw_text=raw_text,
                    )
                )
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=rule_id,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(
                            anchor_text,
                            occurrence=1 if body_anchor_occurrence else None,
                        ),
                        replacement=replacement,
                    ),
                    extra_provenance_tags=_selector_provenance(
                        (RULE_PARAGRAPH_BODY_ANCHOR_OCCURRENCE,)
                        if body_anchor_occurrence
                        else ()
                    ),
                )
                witness_rule_id = rule_id
        elif (
            node_anchor is not None
            and payload_node is not None
            and (
                node_anchor.group("kind").lower() == "section"
                or _leading_payload_label(payload_node.text or "") is not None
            )
        ):
            # "inserting [after|before] section/paragraph/subsection (N) the
            # following: <block>" — splice the quoted block as a NEW node positioned
            # relative to the named anchor unit. Both drafting directions are
            # recognized; ``where`` records which. The dry-run owns both directions
            # at sub-section granularity: BEFORE prepends the payload to the located
            # anchor span, while AFTER appends it after the full anchor subtree.
            anchor_label = node_anchor.group("label_p") or node_anchor.group("label_s")
            anchor_kind = node_anchor.group("kind").lower()
            where = (node_anchor.group("where") or "after").lower()
            if anchor_kind == "section":
                # Section labels ("7300") are not on the subsection ladder; the
                # prose verb itself names the anchor level. When the resolved
                # target is itself a SECTION (e.g. "Section 5 is amended by
                # inserting before section 5 the following new section: ..."),
                # the anchor section IS the resolved target — do NOT append
                # another section rung to it. Otherwise (target is a chapter /
                # subchapter / part container), append a ``section`` rung as
                # before.
                if address.path and address.path[-1][0] == "section":
                    anchor_addr = address
                else:
                    anchor_addr = LegalAddress(path=(*address.path, ("section", anchor_label)))
            elif anchor_kind in _USC_LEVELS:
                # The enacted prose explicitly names the anchor level ("paragraph",
                # "subparagraph", ...). Trust it rather than re-typing by ladder
                # position, which can over-descend a digit label under an already-deep
                # target (e.g. "inserting after paragraph (10)" under §541(b) must
                # anchor on paragraph:10, not subparagraph:10).
                anchor_addr = LegalAddress(path=(*address.path, (anchor_kind, anchor_label)))
            else:
                typed_kind = _label_level(anchor_label, max(address.depth() - 1, 0))
                anchor_addr = LegalAddress(path=(*address.path, (typed_kind, anchor_label)))
            rule_id = (
                RULE_INSERT_NODE_BEFORE
                if where == "before"
                else RULE_INSERT_NODE_AFTER
            )
            target_address: LegalAddress | None = None
            target_provenance: tuple[str, ...] = ()
            if anchor_kind in _USC_LEVELS and payload_node is not None:
                # The typed payload's leading enumerator identifies the NEW
                # sibling. Keep the predecessor as the placement anchor, but
                # carry the created node's address separately so a later insert
                # in the same host section cannot collapse both operations onto
                # the section root (AGENTS.md §1.0 / §1.3).
                payload_label = _leading_payload_label(payload_node.text or "")
                if payload_label is not None:
                    target_address = LegalAddress(
                        path=(*anchor_addr.path[:-1], (anchor_kind, payload_label))
                    )
                    target_provenance = (RULE_INSERT_NODE_EXPLICIT_SUBUNIT_SCOPE,)
            op = _make_op(
                StructuralAction.INSERT,
                rule_id=rule_id,
                payload=payload_node,
                anchor=anchor_addr,
                target=target_address,
                extra_provenance_tags=target_provenance,
            )
            # A section-level insert creates a new section node. Address the
            # operation by the enacted section number in the payload so
            # downstream phases (including the dry-run oracle comparison) can
            # compare the new section directly against its after-edition
            # witness.
            if anchor_kind == "section":
                new_section_number = _new_section_number_from_payload(payload_node.text or "")
                if new_section_number is not None:
                    insert_title = _address_title(address) or _address_title(anchor_addr)
                    op = _make_op(
                        StructuralAction.INSERT,
                        rule_id=rule_id,
                        payload=payload_node,
                        anchor=anchor_addr,
                        target=LegalAddress(path=(("title", insert_title), ("section", new_section_number))),
                    )
            witness_rule_id = rule_id
        elif node_anchor is not None and payload_node is not None:
            # A child-level node anchor must carry a typed leading label in the
            # quoted payload.  Without that identity witness, the direct-quote
            # ``... paragraph (8)—“text”`` shape cannot prove a new sibling and
            # remains a visible missing-operands residual.
            finding = _finding(
                INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID,
                "structural insert payload omitted its typed leading label; held "
                "out rather than inventing a sibling identity",
            )
        elif _sentence_anchor_insert_match(raw_text) is not None:
            finding = _finding(
                SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID,
                "insert scoped to a SENTENCE ordinal (the "
                "first/second/.../last sentence); a sentence's offset is "
                "editorial, not enacted (AGENTS.md §2.1); held out as a typed "
                "residual rather than guessed into a section-level phrase swap",
            )
        elif (m := _INSERT_PUNCT_WORD_ANCHOR_RE.search(raw_text)) is not None:
            # "inserting a comma/semicolon/period/em dash/closing parenthesis
            # after/before '<X>'" — a phrase-swap whose INSERTED operand is a
            # punctuation WORD (not a quoted literal). Map the word to its char,
            # then join it to the anchor text after (anchor + punct) or before
            # (punct + anchor). The anchor is the first occurrence unless the
            # instruction says "each place". Source witness: PL 108-173 §1813
            # ("by inserting a comma after '1813'") and PL 108-193 §1 ("by
            # inserting a comma after 'fraud'").
            punct_word = m.group("punct_word").lower().strip()
            punct_char = _punct_word_to_operand_char(punct_word)
            where = m.group("where").lower()
            anchor_text = m.group("anchor")
            if punct_char is None:
                finding = _finding(
                    PUNCT_WORD_UNRECOGNIZED_FINDING_RULE_ID,
                    f"insert punct-word anchor matched classify but punct word "
                    f"{punct_word!r} unmapped",
                )
            else:
                if where == "before":
                    # Punctuation-char BEFORE an anchor binds directly to the
                    # anchor (no separating space): ")2008" not ") 2008", ",X"
                    # not ", X". The ``_join_insert_before`` helper would add a
                    # space (it assumes a word-level join). Source witness: PL
                    # 109-444 §4 ("closing parenthesis before the period at the
                    # end" — analogous punct-before-word form).
                    replacement = punct_char + anchor_text
                    rule_id = RULE_INSERT_BEFORE
                else:
                    replacement = _join_insert_after(anchor_text, punct_char)
                    rule_id = RULE_INSERT_AFTER
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=RULE_INSERT_PUNCT_WORD_ANCHOR,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(anchor_text),
                        replacement=replacement,
                    ),
                    extra_provenance_tags=_selector_provenance(),
                )
                # Use the punct-word rule id so the audit trail identifies the
                # construction family (a punct-word anchor differs from a quoted
                # two-operand swap).
                witness_rule_id = RULE_INSERT_PUNCT_WORD_ANCHOR
        elif (term_m := _INSERT_TERM_ANCHOR_RE.search(raw_text)) is not None:
            # "inserting '<X>' after the term '<Y>' [each place such term
            # appears]" — the SECOND operand is a <term> element (NOT a
            # <quotedText>), so the two-quoted-operand swap above misses it and
            # the instruction would silently fall to missing-operands. Extract
            # the inserted text and the term anchor from raw_text via the typed
            # recognizer; lower as a phrase swap with occurrence mode =
            # each-place when the enacted text directs all-occurrence
            # application. Source witness: PL 111-31 §107 ("by inserting
            # 'tobacco products,' after the term 'devices,' each place such term
            # appears").
            ins_text = term_m.group("ins")
            anchor_text = term_m.group("anchor")
            # The recognizer hardcodes the ``after the term`` connector (no
            # ``before the term`` drafting form exists in the corpus), so the
            # direction is always AFTER.
            replacement = _join_insert_after(anchor_text, ins_text)
            rule_id = RULE_INSERT_AFTER
            op = _make_op(
                StructuralAction.TEXT_PATCH,
                rule_id=rule_id,
                text_patch=TextPatchSpec(
                    kind=TextPatchKindEnum.REPLACE,
                    selector=_text_selector(anchor_text),
                    replacement=replacement,
                ),
                extra_provenance_tags=_selector_provenance(),
            )
            witness_rule_id = rule_id
        elif (
            payload_node is not None
            and payload_node.text
            and len(quoted) == 1
            and (quoted_content_match := _INSERT_RELATIVE_QUOTED_CONTENT_RE.search(raw_text))
            is not None
        ):
            # Phrase-level insertion with a typed replacement block. The
            # surface recognizer only routes the shape; the extracted
            # quotedText operand must exactly match its anchor capture, so a
            # payload cannot smuggle a different target into replay.
            anchor_text = _collapse_inner_ws(quoted_content_match.group("anchor") or "")
            qualified_label = quoted_content_match.group("new_label")
            payload_label = _leading_payload_label(payload_node.text or "")
            if anchor_text != _collapse_inner_ws(quoted[0]):
                finding = _finding(
                    INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID,
                    "quoted-content insert anchor did not match the extracted "
                    "quotedText operand; held out rather than using raw-text "
                    "captures as replay authority",
                )
            elif qualified_label is not None and payload_label != qualified_label:
                finding = _finding(
                    INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID,
                    "qualified following-insert payload label did not match its "
                    "typed quotedContent leading label; held out rather than "
                    "inventing a sibling identity",
                )
            else:
                where = (quoted_content_match.group("where") or "after").lower()
                if where == "before":
                    rule_id = RULE_INSERT_BEFORE_QUOTED_CONTENT
                    replacement = _join_insert_before(quoted[0], payload_node.text)
                else:
                    rule_id = RULE_INSERT_AFTER_QUOTED_CONTENT
                    replacement = _join_insert_after(quoted[0], payload_node.text)
                op = _make_op(
                    StructuralAction.TEXT_PATCH,
                    rule_id=rule_id,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=_text_selector(quoted[0]),
                        replacement=replacement,
                    ),
                    extra_provenance_tags=_selector_provenance(
                        (rule_id,)
                    ),
                )
                witness_rule_id = rule_id
        elif (
            payload_node is not None
            and _INSERT_AFTER_TABLE_OF_SECTIONS_RE.search(raw_text) is not None
        ):
            # "inserting after the table of sections the following new section:
            # <quotedContent>§ N. ...</quotedContent>" names an editorial table as
            # the placement anchor, but the payload itself carries a statutory
            # section identity. Keep the resolved chapter/title address as the
            # anchor evidence and target the newly created section by its typed
            # catchline. Do not append the block to the chapter text or guess a
            # section number when the payload is not a single explicit section.
            payload_text = payload_node.text or ""
            section_slices = _split_new_section_payload(payload_text)
            container_kind = address.path[-1][0] if address.path else ""
            insert_title = _address_title(address) or _address_title(inherited_address)
            new_section_number = _new_section_number_from_payload(payload_text)
            if (
                not insert_title
                or container_kind not in {"title", "chapter", "subchapter", "part"}
                or new_section_number is None
                or len(section_slices) != 1
            ):
                finding = _finding(
                    INSERT_AFTER_TABLE_OF_SECTIONS_MISSING_CATCHLINE_FINDING_RULE_ID,
                    "table-of-sections insert requires one explicit section catchline "
                    "in a title/chapter/subchapter/part-scoped payload; held out "
                    "rather than inventing a statutory destination",
                )
            else:
                op = _make_op(
                    StructuralAction.INSERT,
                    rule_id=RULE_INSERT_AFTER_TABLE_OF_SECTIONS,
                    payload=payload_node,
                    anchor=address,
                    target=LegalAddress(
                        path=(("title", insert_title), ("section", new_section_number))
                    ),
                )
                witness_rule_id = RULE_INSERT_AFTER_TABLE_OF_SECTIONS
        else:
            # The branch is the missing-operands fallback. Before absorbing into
            # the generic ``insert_after_missing_operands`` bucket (erasing the
            # structural reason), classify a recognized shape into its own typed-
            # finding family — LawVM cannot faithfully lower it, so the
            # instruction is held out explicitly rather than mis-routed as a
            # section-body op.
            if (
                _INSERT_AFTER_SECTION_HEADING_RE.search(raw_text) is not None
                or _INSERT_AFTER_CONTAINER_HEADING_RE.search(raw_text) is not None
            ):
                finding = _finding(
                    INSERT_AFTER_HEADING_MISSING_PROOF_FINDING_RULE_ID,
                    "heading-anchored insert was recognized but its typed target "
                    "and quotedContent proof did not hold; held out rather than "
                    "widening or inventing a destination",
                )
            elif _CHAPTER_ANALYSIS_INSERT_RE.search(raw_text) is not None:
                finding = _finding(
                    CHAPTER_ANALYSIS_INSERT_FINDING_RULE_ID,
                    "table-of-sections / chapter-analysis insert (LawVM has no "
                    "chapter-analysis node); held out as a typed residual",
                )
            elif (
                _CHAPTER_TABLE_INSERT_RE.search(raw_text) is not None
                and (
                    "item relating to chapter" in raw_text.lower()
                    or "items relating to chapter" in raw_text.lower()
                )
            ):
                finding = _finding(
                    CHAPTER_TABLE_INSERT_FINDING_RULE_ID,
                    "table-of-chapters insert targets the USC editorial chapter-list "
                    "apparatus, not a statutory node; LawVM has no table node and "
                    "holds it out as a typed residual",
                )
            elif (
                structural_container_match := _STRUCTURAL_CONTAINER_INSERT_RE.search(
                    raw_text
                )
            ) is not None:
                container_kind = structural_container_match.group("kind").lower()
                finding = _finding(
                    (
                        SUBCHAPTER_INSERT_FINDING_RULE_ID
                        if container_kind == "subchapter"
                        else SUBPART_INSERT_FINDING_RULE_ID
                    ),
                    f"{container_kind} insertion is a whole-container placement "
                    "outside the US section/sub-unit splice model; held out as a "
                    "typed residual rather than widening the enclosing target",
                )
            elif _NESTED_SECTION_INSERT_RE.search(raw_text) is not None:
                finding = _finding(
                    NESTED_SECTION_INSERT_FINDING_RULE_ID,
                    "nested paragraph/subsection placement did not pass the typed "
                    "host-section/catchline proof; held out rather than "
                    "mis-anchoring the insert",
                )
            elif _DASHED_SECTION_INSERT_RE.search(raw_text) is not None:
                finding = _finding(
                    DASHED_SECTION_INSERT_FINDING_RULE_ID,
                    "dashed section anchor insert was recognized, but the host "
                    "address and new SEC. catchline do not yet provide a typed "
                    "placement proof; held out rather than widening the node "
                    "splice or hijacking the inherited target",
                )
            elif _sentence_anchor_insert_match(raw_text) is not None:
                finding = _finding(
                    SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID,
                    "insert relative to a SENTENCE anchor (the "
                    "first/second/.../last sentence); a sentence's offset is "
                    "editorial, not enacted (AGENTS.md §2.1); held out as a "
                    "typed residual",
                )
            elif _DESIGNATION_ANCHOR_INSERT_RE.search(raw_text) is not None:
                finding = _finding(
                    DESIGNATION_ANCHOR_INSERT_FINDING_RULE_ID,
                    "insert relative to a structural sub-unit's DESIGNATION "
                    "(the '(a)' / '(1)' label outside the running prose); "
                    "LawVM's TEXT_REPLACE matches against body text only — "
                    "held out as a typed residual",
                )
            else:
                finding = _finding(
                    INSERT_AFTER_MISSING_OPERANDS_FINDING_RULE_ID,
                    "insert-after without both inserted text and anchor text",
                )
    elif family == "add_at_end":
        # lawvm-regex: prefilter typed sentence-anchor holdout recognizer; never authorizes replay
        if _sentence_anchor_insert_match(raw_text) is not None:
            finding = _finding(
                SENTENCE_ANCHOR_INSERT_FINDING_RULE_ID,
                "insert relative to a SENTENCE anchor/interval (the "
                "first/second/.../last sentence, or between two sentence "
                "ordinals); a sentence's offset is editorial, not enacted "
                "(AGENTS.md §2.1); held out as a typed residual",
            )
        elif _UNANCHORED_SUBSECTION_RANGE_INSERT_RE.search(raw_text) is not None:
            finding = _finding(
                SUBSECTION_RANGE_INSERT_FINDING_RULE_ID,
                "unanchored insertion of a subsection range cannot be represented "
                "as a safe section append; held out rather than escalating the "
                "child payload to its host section",
            )
        else:
            if payload_node is not None:
                payload_node, payload_structural_quote_normalized = (
                    _normalize_structural_quote_markers_in_payload(payload_node)
                )
            # A punctuation word at the terminal boundary is a text append, not
            # an absent quoted payload.  Fence the recognizer at the source
            # action prefix so a quoted payload that merely mentions "adding a
            # period at the end" cannot manufacture replay authority.
            add_action_prefix = re.split(r'["“]', raw_text, maxsplit=1)[0]
            punctuation_endpoint_match = _ADD_AT_END_PUNCT_SUBUNIT_RE.search(
                add_action_prefix
            )
            punctuation_scope_match = (
                _ADD_AT_END_PUNCT_SUBUNIT_SCOPE_RE.search(add_action_prefix)
                if punctuation_endpoint_match is not None
                else None
            )
            punctuation_match = (
                punctuation_endpoint_match
                or _ADD_AT_END_PUNCT_RE.search(add_action_prefix)
            )
            if punctuation_endpoint_match is not None:
                # The endpoint phrase is a typed child scope, not a reason to
                # append at the inherited section root.  The resolver normally
                # has already refined this address; applying the same witness a
                # second time is idempotent because _apply_subunit_anchor_match
                # recognizes an identical nested suffix.  If a different child
                # was already resolved, refuse the punctuation candidate rather
                # than appending a same-level sibling path.
                scoped_address = (
                    _apply_subunit_anchor_match(address, punctuation_scope_match)
                    if punctuation_scope_match is not None
                    else address
                )
                if punctuation_scope_match is not None and (
                    address.leaf_kind() == "section" or scoped_address == address
                ):
                    address = scoped_address
                else:
                    punctuation_match = None
            if punctuation_match is not None:
                # The terminal punctuation phrase owns one append only.  A
                # lexical tail such as ``and inserting ...`` is a separate
                # action and must keep the instruction on the residual lane;
                # otherwise accepting the punctuation prefix would silently
                # drop that tail (§1.8 / §1.11).  Final sentence punctuation is
                # presentation, not a second operation, so it is the only
                # suffix admitted here.
                punctuation_tail_start = (
                    punctuation_scope_match.end()
                    if punctuation_endpoint_match is not None
                    and punctuation_scope_match is not None
                    else punctuation_match.end()
                )
                punctuation_tail = add_action_prefix[punctuation_tail_start:].strip()
                if punctuation_tail not in {"", ".", ",", ";"}:
                    punctuation_match = None
            if punctuation_match is not None:
                punctuation = _end_punctuation_char(
                    punctuation_match.group("punct")
                )
                if punctuation is None:
                    finding = _finding(
                        ADD_AT_END_MISSING_PAYLOAD_FINDING_RULE_ID,
                        "add-at-end punctuation word has no typed character mapping",
                    )
                else:
                    op = _make_op(
                        StructuralAction.TEXT_PATCH,
                        rule_id=RULE_ADD_AT_END_PUNCT,
                        target=address,
                        text_patch=TextPatchSpec(
                            kind=TextPatchKindEnum.APPEND,
                            selector=TextSelector(
                                match_text="TEXT_END",
                                occurrence=0,
                            ),
                            replacement=punctuation,
                        ),
                    )
                    witness_rule_id = RULE_ADD_AT_END_PUNCT
            add_payload_text = (
                payload_node.text if payload_node is not None else (quoted[0] if quoted else "")
            )
            if op is not None:
                pass
            elif _payload_opens_new_section(add_payload_text):
                # "by adding at the end the following: '§ 1181. ... § 1182. ...'" — a
                # container-level (usually chapter) insertion of one or more new sections.
                # A single typed section child owns its catchline/body boundary.  It
                # must win over the flattened splitter: the latter is deliberately a
                # text-only fallback and would discard the child tree even when the
                # source has already proved it (AGENTS.md §1.12).  That loss is
                # material for same-wave edits which target descendants of the newly
                # created section (PL 114-22 §101(a), then §905(1)-(3)).
                typed_section = _single_typed_new_section_payload(payload_node)
                if typed_section is not None:
                    section_number, typed_payload = typed_section
                    insert_title = _address_title(address)
                    if not insert_title:
                        insert_title = _address_title(inherited_address)
                    if insert_title:
                        op = _make_op(
                            StructuralAction.INSERT,
                            rule_id=RULE_ADD_AT_END_NEW_SECTIONS,
                            payload=typed_payload,
                            target=LegalAddress(
                                path=(
                                    ("title", insert_title),
                                    ("section", section_number),
                                )
                            ),
                        )
                        witness_rule_id = RULE_ADD_AT_END_NEW_SECTIONS
                    else:
                        finding = _finding(
                            NEW_SECTION_INSERT_FINDING_RULE_ID,
                            "typed new-section payload has no resolved title scope",
                        )
                else:
                    # The flattened path remains available for a genuinely
                    # multi-section payload.  Each slice is intentionally a
                    # text-only carrier because no unique typed section child can
                    # own the cross-section boundary in that shape.
                    section_slices = _split_new_section_payload(add_payload_text or "")
                    if section_slices:
                        insert_title = _address_title(address)
                        if not insert_title:
                            insert_title = _address_title(inherited_address)
                        for idx, (section_number, section_payload) in enumerate(
                            section_slices
                        ):
                            section_node = IRNode(
                                kind=IRNodeKind.CONTENT, text=section_payload
                            )
                            insert_op = _make_op(
                                StructuralAction.INSERT,
                                rule_id=RULE_ADD_AT_END_NEW_SECTIONS,
                                payload=section_node,
                                target=LegalAddress(
                                    path=(
                                        (
                                            ("title", insert_title),
                                            ("section", section_number),
                                        )
                                        if insert_title
                                        else (("section", section_number),)
                                    )
                                ),
                            )
                            if idx == 0:
                                op = insert_op
                                witness_rule_id = RULE_ADD_AT_END_NEW_SECTIONS
                            else:
                                # Each additional section is emitted as part of the same
                                # source instruction but as its own LegalOperation.
                                extra_ops.append(insert_op)
                    else:
                        finding = _finding(
                            NEW_SECTION_INSERT_FINDING_RULE_ID,
                            "add-at-end payload opens with a new section/chapter head "
                            "but the block could not be split into per-section slices",
                        )
            elif payload_node is not None:
                op = _make_op(
                    StructuralAction.INSERT,
                    rule_id=RULE_ADD_AT_END,
                    payload=payload_node,
                    anchor=address,
                )
                witness_rule_id = RULE_ADD_AT_END
            elif quoted:
                op = _make_op(
                    StructuralAction.INSERT,
                    rule_id=RULE_ADD_AT_END,
                    payload=IRNode(kind=IRNodeKind.CONTENT, text=quoted[0]),
                    anchor=address,
                )
                witness_rule_id = RULE_ADD_AT_END
            else:
                finding = _finding(
                    ADD_AT_END_MISSING_PAYLOAD_FINDING_RULE_ID,
                    "add-at-end without a quoted payload",
                )
    elif family in {"amend_to_read", "amend_as_follows"}:
        replacement_rule_id = (
            RULE_AMEND_AS_FOLLOWS
            if family == "amend_as_follows"
            else (
                RULE_FLAT_SECTION_PARAGRAPH_AMEND_TO_READ
                if flat_section_paragraph_scope is not None
                else RULE_AMEND_TO_READ
            )
        )
        # Future-effective amend-to-read: prefer the TYPED temporal path (the op
        # lowers normally; ``source.effective`` / PENDING_CONDITION make the
        # dry-run temporal guard defer it) over a lowering-time finding. The
        # finding remains only where the typed path cannot own the semantics:
        # sunset/expiry language (reversion is not an op the section-text model
        # represents), or instruction-LOCAL future language with no recognized
        # scope and no parseable date (nothing typed would defer it).
        _temporal_text = effective_text or raw_text
        if _FUTURE_EFFECTIVE_RE.search(_temporal_text) and (
            _is_sunset_language(_temporal_text)
            or (
                not effective_text
                and not _parse_effective_date(
                    _temporal_text,
                    enacted,
                    cross_act_effective_dates,
                )
            )
        ):
            finding = _finding(
                DEFERRED_AMEND_TO_READ_FINDING_RULE_ID,
                "future-effective / sunset amend-to-read not lowered as immediate amendment",
            )
        elif _HEADING_AMEND_TO_READ_RE.search(target_scope_text) is not None:
            finding = _finding(
                HEADING_REPLACE_FINDING_RULE_ID,
                "heading-only amend-to-read is not section-body representable; "
                "held out rather than replacing the enclosing section",
            )
        elif payload_node is not None:
            payload_node, projected_source_catchline = (
                _project_statutes_at_large_amend_to_read_payload(
                    payload_node,
                    source_unit=source_unit,
                )
            )
            payload_node, normalized_structural_quotes = (
                _normalize_structural_quote_markers_in_payload(payload_node)
            )
            payload_structural_quote_normalized = normalized_structural_quotes
            if projected_source_catchline and finding is None:
                finding = _finding(
                    RULE_AMEND_TO_READ_SOURCE_CATCHLINE,
                    "projected the matching Statutes-at-Large SEC. catchline "
                    "off the amend-to-read payload; the source chapeau and "
                    "typed payload both identify the same Section N",
                )
            normalized_payload_text, reconstituted = _reconstitute_target_label(
                payload_node.text, address
            )
            if reconstituted:
                payload_node = IRNode(kind=payload_node.kind, text=normalized_payload_text)
                finding = _finding(
                    RULE_RECONSTITUTED_TARGET_LABEL,
                    f"payload for {address} omitted its leading label; "
                    f"reconstituted ({_target_unit_label(address)}) from the source target",
                )
            extra_provenance = (
                *amend_to_read_classifier_provenance,
                *(
                    (RULE_AMEND_TO_READ_TYPED_CHILD_SCOPE,)
                    if amend_to_read_typed_child_scope is not None
                    else ()
                ),
                *(
                    (RULE_AMEND_TO_READ_SOURCE_CATCHLINE,)
                    if projected_source_catchline
                    else ()
                ),
                *(
                    (RULE_RECONSTITUTED_TARGET_LABEL,)
                    if reconstituted
                    else ()
                ),
            )
            if flat_section_paragraph_scope is not None:
                # The flat section chapeau names paragraphs, not the enclosing
                # section.  Lower each source-owned typed child at its paragraph
                # address so the section's unmentioned introductory text and any
                # other siblings survive replay (§1.3).  The direct children were
                # already admitted by ``_flat_section_paragraph_amend_to_read``;
                # re-check their labels after payload projection/normalization so
                # a later transport cleanup can never widen the target.
                paragraph_members = payload_node.children
                paragraph_pairs = tuple(
                    (child, child.label)
                    for child in paragraph_members
                    if child.label is not None
                )
                if (
                    payload_node.kind is not IRNodeKind.CONTENT
                    or len(paragraph_members) != len(flat_section_paragraph_scope.labels)
                    or len(paragraph_pairs) != len(paragraph_members)
                    or any(
                        child.kind is not IRNodeKind.PARAGRAPH
                        or label.casefold() != expected.casefold()
                        for (child, label), expected in zip(
                            paragraph_pairs,
                            flat_section_paragraph_scope.labels,
                            strict=True,
                        )
                    )
                ):
                    finding = _finding(
                        RULE_FLAT_SECTION_PARAGRAPH_AMEND_TO_READ,
                        "flat plural-paragraph amend-to-read payload lost its "
                        "source-owned direct paragraph boundaries during lowering; "
                        "held out rather than replacing the enclosing section",
                    )
                else:
                    paragraph_targets = tuple(
                        LegalAddress(
                            path=(*address.path, ("paragraph", label)),
                            special=address.special,
                            ordinals=address.ordinals,
                            root=address.root,
                        )
                        for _child, label in paragraph_pairs
                    )
                    members = tuple(
                        _make_op(
                            StructuralAction.REPLACE,
                            rule_id=RULE_FLAT_SECTION_PARAGRAPH_AMEND_TO_READ,
                            operation_id=f"{instruction_id}#p{index}",
                            payload=child,
                            target=target,
                            extra_provenance_tags=extra_provenance,
                        )
                        for index, ((child, _label), target) in enumerate(
                            zip(paragraph_pairs, paragraph_targets, strict=True)
                        )
                    )
                    op = members[0]
                    extra_ops.extend(members[1:])
                    address = paragraph_targets[0]
                    witness_rule_id = RULE_FLAT_SECTION_PARAGRAPH_AMEND_TO_READ
                    if finding is None:
                        finding = _finding(
                            RULE_FLAT_SECTION_PARAGRAPH_AMEND_TO_READ,
                            "flat section chapeau and typed paragraph children proved a "
                            "plural paragraph amend-to-read replacement; emitted one "
                            "atomic replacement per named paragraph and preserved the "
                            "enclosing section text",
                        )
            else:
                op = _make_op(
                    StructuralAction.REPLACE,
                    rule_id=replacement_rule_id,
                    payload=payload_node,
                    extra_provenance_tags=extra_provenance,
                )
                witness_rule_id = replacement_rule_id
            if amend_to_read_typed_child_scope is not None and finding is None:
                finding = _finding(
                    RULE_AMEND_TO_READ_TYPED_CHILD_SCOPE,
                    "refined the enclosing subsection target to the one typed "
                    "paragraph named by the unquoted chapeau and carried by "
                    "quotedContent",
                )
            if normalized_structural_quotes and finding is None:
                finding = _finding(
                    STRUCTURAL_QUOTE_MARKER_NORMALIZATION_FINDING_RULE_ID,
                    "typed amend-to-read payload children prove repeated USLM "
                    "wrapper quotes immediately before structural markers; "
                    "normalized them before the replacement crossed the replay "
                    "waist while preserving ordinary interior quotes",
                )
        else:
            finding = _finding(
                AMEND_TO_READ_MISSING_PAYLOAD_FINDING_RULE_ID,
                "amend-to-read without a quoted replacement block",
            )
    elif family == "repeal":
        op = _make_op(StructuralAction.REPEAL, rule_id=RULE_REPEAL)
        witness_rule_id = RULE_REPEAL
    elif family == "formatting_only":
        finding = _finding(
            FORMATTING_ONLY_FINDING_RULE_ID,
            "amendment is a formatting-only directive (margin/ems move, indenting) "
            "that changes the OLRC rendering, not the statutory text; LawVM's "
            "text-level op set has no INDENT",
        )
    elif family == "sentence_redesignate":
        finding = _finding(
            SENTENCE_REDESIGNATE_FINDING_RULE_ID,
            "sentence-to-subparagraph redesignation names ordinal sentence "
            "positions rather than stable legal-address labels; LawVM has no "
            "source-span identity proof for the named sentence subjects and "
            "holds the structural conversion out as a typed residual",
        )
    elif family == "chapter_analysis_redesignate":
        finding = _finding(
            CHAPTER_ANALYSIS_REDESIGNATE_FINDING_RULE_ID,
            "table-of-sections / chapter-analysis redesignation targets the "
            "editorial contents apparatus, not a statutory node; LawVM has no "
            "chapter-analysis node and holds the source lane out as a typed "
            "residual",
        )
    elif family == "redesignate":
        # Detect two prefix性状 on the raw text BEFORE running the recognizers:
        # 1. Ordinal tiebreaker prefix ("the second paragraph (X)") — the
        #    recognizers strip it internally for matching, but the dispatch
        #    marks the lowered op with RULE_REDESIGNATE_ORDINAL_DROPPED so the
        #    dropped tiebreaker stays auditable (§1.1).
        # 2. Compound "redesignating X AND <other-action> Y" — cut at the
        #    secondary action connector and lower only the redesignate prefix.
        #    The held-out portion becomes RULE_REDESIGNATE_COMPOUND_HELD_OUT
        #    so it doesn't silently disappear (§1.8).
        ordinal_present = (
            _ORDINAL_TIEBREAKER_DETECT_RE.search(raw_text) is not None
            or _SUBUNIT_ORDINAL_SCOPE_RE.search(scope_text) is not None
        )
        ordering_suffix_present = (
            _REDESIGNATE_ORDERING_SUFFIX_RE.search(raw_text) is not None
        )
        compound_insert = _redesignate_insert_compound(
            raw_text,
            payload_node=payload_node,
            address=address,
        )
        insert_redesignate_compound = _insert_redesignate_compound(
            raw_text,
            payload_node=payload_node,
            address=address,
        )
        nested_compound_pairs = _redesignate_nested_compound(
            raw_text,
            address,
        )
        if compound_insert is not None:
            redesignate_text = compound_insert.redesignate_prefix
            compound_cut = False
        else:
            redesignate_text, compound_cut = _extract_redesignate_prefix(raw_text)
        bare_added_by_used = (
            _REDESIGNATE_BARE_ADDED_BY_RE.search(redesignate_text) is not None
        )
        if nested_compound_pairs is not None:
            # The nested recognizer owns the complete compound; do not let a
            # later generic prefix recognizer reinterpret one half of it.
            redesignate_text = raw_text
            compound_cut = False
        paired_parent_shape = _redesignate_paired_parent_shape_present(redesignate_text)
        each_parent_shape = _redesignate_each_parent_shape_present(redesignate_text)
        parent_context_shape = paired_parent_shape or each_parent_shape
        pair = (
            None
            if parent_context_shape
            else _redesignate_destination(redesignate_text, address)
        )
        section_pairs = (
            None
            if parent_context_shape or pair is not None
            else _redesignate_section_renumber(redesignate_text, address)
        )
        chapter_pair = (
            None
            if (parent_context_shape or pair is not None or section_pairs is not None)
            else _redesignate_chapter_renumber(redesignate_text, address)
        )
        subchapter_pair = (
            None
            if (
                parent_context_shape
                or pair is not None
                or section_pairs is not None
                or chapter_pair is not None
            )
            else _redesignate_subchapter_renumber(redesignate_text, address)
        )
        such_pair = (
            None
            if (
                parent_context_shape
                or pair is not None
                or section_pairs is not None
                or chapter_pair is not None
                or subchapter_pair is not None
            )
            else _redesignate_such_renumber(redesignate_text, address)
        )
        range_pairs = (
            None
            if (
                parent_context_shape
                or pair is not None
                or section_pairs is not None
                or chapter_pair is not None
                or subchapter_pair is not None
                or such_pair is not None
            )
            else _redesignate_range(redesignate_text, address)
        )
        mixed_pairs = (
            None
            if (
                parent_context_shape
                or pair is not None
                or section_pairs is not None
                or chapter_pair is not None
                or subchapter_pair is not None
                or such_pair is not None
                or range_pairs is not None
            )
            else _redesignate_mixed_list(redesignate_text, address)
        )
        pair_list = (
            None
            if (
                parent_context_shape
                or pair is not None
                or section_pairs is not None
                or chapter_pair is not None
                or subchapter_pair is not None
                or such_pair is not None
                or range_pairs is not None
                or mixed_pairs is not None
            )
            else _redesignate_pairs(redesignate_text, address)
        )
        multi_kind_pairs = (
            None
            if (
                parent_context_shape
                or pair is not None
                or section_pairs is not None
                or chapter_pair is not None
                or subchapter_pair is not None
                or such_pair is not None
                or range_pairs is not None
                or mixed_pairs is not None
                or pair_list is not None
            )
            else _redesignate_multi_kind_pairs(redesignate_text, address)
        )
        paired_parent_pairs = (
            None
            if not paired_parent_shape
            else _redesignate_paired_parent_context(redesignate_text, address)
        )
        each_parent_pairs = (
            None
            if not each_parent_shape
            else _redesignate_each_parent_context(redesignate_text, address)
        )
        compound_chain_pairs = (
            None
            if (
                pair is not None
                or section_pairs is not None
                or chapter_pair is not None
                or subchapter_pair is not None
                or such_pair is not None
                or range_pairs is not None
                or mixed_pairs is not None
                or pair_list is not None
                or multi_kind_pairs is not None
                or paired_parent_pairs is not None
                or each_parent_pairs is not None
            )
            else _redesignate_compound_chain(redesignate_text, address)
        )
        explicit_context_used = False
        descriptor_used = False
        if (
            pair is None
            and section_pairs is None
            and chapter_pair is None
            and subchapter_pair is None
            and such_pair is None
            and range_pairs is None
            and mixed_pairs is None
            and pair_list is None
            and multi_kind_pairs is None
            and paired_parent_pairs is None
            and each_parent_pairs is None
            and compound_chain_pairs is None
            and not parent_context_shape
        ):
            explicit_context = _explicit_redesignate_context(redesignate_text, address)
            if explicit_context is not None:
                contextual_range_pairs = _redesignate_range(
                    explicit_context.normalized_text,
                    explicit_context.target,
                )
                contextual_mixed_pairs = _redesignate_mixed_list(
                    explicit_context.normalized_text,
                    explicit_context.target,
                )
                contextual_pair_list = _redesignate_pairs(
                    explicit_context.normalized_text,
                    explicit_context.target,
                )
                if contextual_range_pairs is not None:
                    range_pairs = contextual_range_pairs
                    explicit_context_used = True
                elif contextual_mixed_pairs is not None:
                    mixed_pairs = contextual_mixed_pairs
                    explicit_context_used = True
                elif contextual_pair_list is not None:
                    pair_list = contextual_pair_list
                    explicit_context_used = True
            else:
                descriptor_text = _strip_redesignate_operand_descriptors(redesignate_text)
                if descriptor_text != redesignate_text:
                    descriptor_pair = _redesignate_destination(
                        descriptor_text, address
                    )
                    descriptor_range_pairs = _redesignate_range(descriptor_text, address)
                    descriptor_mixed_pairs = _redesignate_mixed_list(
                        descriptor_text, address
                    )
                    descriptor_pair_list = _redesignate_pairs(descriptor_text, address)
                    if descriptor_pair is not None:
                        pair = descriptor_pair
                        descriptor_used = True
                    elif descriptor_range_pairs is not None:
                        range_pairs = descriptor_range_pairs
                        descriptor_used = True
                    elif descriptor_mixed_pairs is not None:
                        mixed_pairs = descriptor_mixed_pairs
                        descriptor_used = True
                    elif descriptor_pair_list is not None:
                        pair_list = descriptor_pair_list
                        descriptor_used = True
        if insert_redesignate_compound is not None:
            # The source first inserts a new child and then carries a bounded
            # parenthetical sibling redesignation. Admit both typed lanes only
            # after the helper proved their shared parent and payload label.
            insert_rule = (
                RULE_INSERT_NODE_BEFORE
                if insert_redesignate_compound.where == "before"
                else RULE_INSERT_NODE_AFTER
            )
            op = _make_op(
                StructuralAction.INSERT,
                rule_id=insert_rule,
                payload=payload_node,
                anchor=insert_redesignate_compound.anchor,
                target=insert_redesignate_compound.target,
                extra_provenance_tags=(
                    RULE_INSERT_NODE_EXPLICIT_SUBUNIT_SCOPE,
                    RULE_INSERT_REDESIGNATE_COMPOUND,
                ),
            )
            # A contiguous sibling shift must be applied from the high end so
            # an intermediate destination cannot shadow its still-live source.
            for idx, (from_addr, to_addr) in enumerate(
                reversed(insert_redesignate_compound.pairs)
            ):
                extra_ops.append(
                    _make_op(
                        StructuralAction.RENUMBER,
                        rule_id=RULE_REDESIGNATE_PAIRS,
                        operation_id=f"{instruction_id}#ir{idx}",
                        target=from_addr,
                        destination=to_addr,
                        extra_provenance_tags=(RULE_INSERT_REDESIGNATE_COMPOUND,),
                    )
                )
            witness_rule_id = RULE_INSERT_REDESIGNATE_COMPOUND
            finding = _finding(
                RULE_INSERT_REDESIGNATE_COMPOUND,
                "insert-first compound was split into a typed INSERT and "
                "sibling RENUMBER group; strict consumers may reject the "
                "source-shape recovery",
            )
        elif nested_compound_pairs is not None:
            # The first RENUMBER establishes the destination parent; the
            # remaining child RENUMBERs intentionally target that new parent so
            # replay can project the nested chain in source order.
            for idx, (from_addr, to_addr) in enumerate(nested_compound_pairs):
                node_op = LegalOperation(
                    op_id=f"{instruction_id}#n{idx}",
                    sequence=sequence,
                    action=StructuralAction.RENUMBER,
                    target=from_addr,
                    destination=to_addr,
                    source=source,
                    witness_rule_id=RULE_REDESIGNATE_NESTED_COMPOUND,
                    provenance_tags=(
                        "us_amendatory",
                        f"target_resolution:{resolution_status}",
                        *_metadata_provenance,
                    ),
                )
                if op is None:
                    op = node_op
                else:
                    extra_ops.append(node_op)
            witness_rule_id = RULE_REDESIGNATE_NESTED_COMPOUND
        elif pair is not None:
            from_addr, to_addr = pair
            op = LegalOperation(
                op_id=instruction_id,
                sequence=sequence,
                action=StructuralAction.RENUMBER,
                target=from_addr,
                destination=to_addr,
                source=source,
                witness_rule_id=RULE_REDESIGNATE,
                provenance_tags=("us_amendatory", f"target_resolution:{resolution_status}", *_metadata_provenance),
            )
            witness_rule_id = RULE_REDESIGNATE
        elif section_pairs:
            # "redesignating section 311 as section 312" (single) or the
            # ``respectively`` multi-pair form. One RENUMBER per pair, at
            # title-level scope.
            for idx, (from_addr, to_addr) in enumerate(section_pairs):
                node_op = LegalOperation(
                    op_id=f"{instruction_id}#s{idx}",
                    sequence=sequence,
                    action=StructuralAction.RENUMBER,
                    target=from_addr,
                    destination=to_addr,
                    source=source,
                    witness_rule_id=RULE_REDESIGNATE_SECTION,
                    provenance_tags=("us_amendatory", f"target_resolution:{resolution_status}", *_metadata_provenance),
                )
                if op is None:
                    op = node_op
                else:
                    extra_ops.append(node_op)
            witness_rule_id = RULE_REDESIGNATE_SECTION
        elif subchapter_pair is not None:
            # "redesignating subchapter II as subchapter III" — the source
            # target is the containing chapter, so the child addresses are
            # constructed only after that chapter-scoped proof succeeds.
            from_addr, to_addr = subchapter_pair
            op = LegalOperation(
                op_id=instruction_id,
                sequence=sequence,
                action=StructuralAction.RENUMBER,
                target=from_addr,
                destination=to_addr,
                source=source,
                witness_rule_id=RULE_REDESIGNATE_SUBCHAPTER,
                provenance_tags=("us_amendatory", f"target_resolution:{resolution_status}", *_metadata_provenance),
            )
            witness_rule_id = RULE_REDESIGNATE_SUBCHAPTER
        elif chapter_pair is not None:
            # "redesignating chapter 107 as chapter 106A" (single) and the
            # bounded ``respectively`` list form both emit one title-scoped
            # RENUMBER per source-order pair.
            for idx, (from_addr, to_addr) in enumerate(chapter_pair):
                node_op = LegalOperation(
                    op_id=(
                        instruction_id
                        if len(chapter_pair) == 1
                        else f"{instruction_id}#c{idx}"
                    ),
                    sequence=sequence,
                    action=StructuralAction.RENUMBER,
                    target=from_addr,
                    destination=to_addr,
                    source=source,
                    witness_rule_id=RULE_REDESIGNATE_CHAPTER,
                    provenance_tags=("us_amendatory", f"target_resolution:{resolution_status}", *_metadata_provenance),
                )
                if op is None:
                    op = node_op
                else:
                    extra_ops.append(node_op)
            witness_rule_id = RULE_REDESIGNATE_CHAPTER
        elif such_pair is not None:
            # "redesignating such subsection as subsection (b)" — the source is
            # the resolved target itself; the destination replaces its leaf
            # kind/label.
            from_addr, to_addr = such_pair
            op = LegalOperation(
                op_id=instruction_id,
                sequence=sequence,
                action=StructuralAction.RENUMBER,
                target=from_addr,
                destination=to_addr,
                source=source,
                witness_rule_id=RULE_REDESIGNATE_SUCH,
                provenance_tags=("us_amendatory", f"target_resolution:{resolution_status}", *_metadata_provenance),
            )
            witness_rule_id = RULE_REDESIGNATE_SUCH
        elif range_pairs:
            # "redesignating paragraphs (3) through (7) as (4) through (8)" — one
            # RENUMBER per member (high-end first so relabels never collide). The
            # range handler also covers roman-numeral ranges ``(i) through (iv)``
            # via the bounded roman-numeral enumerator.
            # A range may contain one roman-ambiguous letter (for example
            # subsection ``(i)``) while the enacted kind explicitly makes the
            # whole sequence alphabetic ``(e)``–``(i)``. Classify the emitted
            # rule as roman only when EVERY source member is a canonical roman
            # numeral; one incidental ``i`` must not relabel the whole family.
            has_roman = all(
                _roman_to_int(p[0].path[-1][1]) is not None for p in range_pairs
            )
            cross_kind = any(
                fk != tk for fk, tk in (
                    (p[0].path[-1][0], p[1].path[-1][0]) for p in range_pairs
                )
            )
            range_typo = (
                _REDESIGNATE_RANGE_THOUGH_RE.search(redesignate_text) is not None
                and _redesignate_range_has_through_typo(redesignate_text)
            )
            range_comma = _redesignate_range_has_connector_comma(redesignate_text)
            if range_typo:
                rule_id = RULE_REDESIGNATE_RANGE_THOUGH
            elif range_comma:
                rule_id = RULE_REDESIGNATE_RANGE_COMMA
            elif has_roman:
                rule_id = RULE_REDESIGNATE_RANGE_ROMAN
            elif cross_kind:
                rule_id = RULE_REDESIGNATE_RANGE_CROSS_KIND
            else:
                rule_id = RULE_REDESIGNATE_RANGE
            for idx, (from_addr, to_addr) in enumerate(range_pairs):
                node_op = LegalOperation(
                    op_id=f"{instruction_id}#r{idx}",
                    sequence=sequence,
                    action=StructuralAction.RENUMBER,
                    target=from_addr,
                    destination=to_addr,
                    source=source,
                    witness_rule_id=rule_id,
                    provenance_tags=("us_amendatory", f"target_resolution:{resolution_status}", *_metadata_provenance),
                )
                if op is None:
                    op = node_op
                else:
                    extra_ops.append(node_op)
            witness_rule_id = rule_id
            if range_typo and finding is None:
                finding = _finding(
                    RULE_REDESIGNATE_RANGE_THOUGH,
                    "range connector used the published typo 'though' for 'through'; "
                    "lowerable only through the named historical-tolerance rule "
                    "and strict-rejectable",
                )
            elif range_comma and finding is None:
                finding = _finding(
                    RULE_REDESIGNATE_RANGE_COMMA,
                    "source-published comma appeared between the destination "
                    "label and the range connector; the bounded punctuation "
                    "tolerance is strict-rejectable",
                )
        elif mixed_pairs is not None:
            # Mixed range/list operands such as ``(3) through (5), (8), and
            # (9)`` are already expanded and cardinality-checked by the typed
            # parser.  Preserve the enacted source order; the timeline layer
            # owns same-wave collision handling for the resulting RENUMBER set.
            for idx, (from_addr, to_addr) in enumerate(mixed_pairs):
                node_op = LegalOperation(
                    op_id=f"{instruction_id}#x{idx}",
                    sequence=sequence,
                    action=StructuralAction.RENUMBER,
                    target=from_addr,
                    destination=to_addr,
                    source=source,
                    witness_rule_id=RULE_REDESIGNATE_MIXED_LIST,
                    provenance_tags=("us_amendatory", f"target_resolution:{resolution_status}", *_metadata_provenance),
                )
                if op is None:
                    op = node_op
                else:
                    extra_ops.append(node_op)
            witness_rule_id = RULE_REDESIGNATE_MIXED_LIST
        elif pair_list is not None:
            # "redesignating paragraphs (2) and (4) as paragraphs (4) and (5),
            # respectively" — one RENUMBER per pair in source order.
            for idx, (from_addr, to_addr) in enumerate(pair_list):
                node_op = LegalOperation(
                    op_id=f"{instruction_id}#p{idx}",
                    sequence=sequence,
                    action=StructuralAction.RENUMBER,
                    target=from_addr,
                    destination=to_addr,
                    source=source,
                    witness_rule_id=RULE_REDESIGNATE_PAIRS,
                    provenance_tags=("us_amendatory", f"target_resolution:{resolution_status}", *_metadata_provenance),
                )
                if op is None:
                    op = node_op
                else:
                    extra_ops.append(node_op)
            witness_rule_id = RULE_REDESIGNATE_PAIRS
        elif multi_kind_pairs is not None:
            # "redesignating clauses (i) and (ii) and subclauses (I) and (II) as
            # subclauses (I) and (II) and items (aa) and (bb), respectively" —
            # the kinds cycle within a single instruction; one RENUMBER per
            # zipped source-destination pair.
            for idx, (from_addr, to_addr) in enumerate(multi_kind_pairs):
                node_op = LegalOperation(
                    op_id=f"{instruction_id}#m{idx}",
                    sequence=sequence,
                    action=StructuralAction.RENUMBER,
                    target=from_addr,
                    destination=to_addr,
                    source=source,
                    witness_rule_id=RULE_REDESIGNATE_MULTI_KIND_PAIRS,
                    provenance_tags=("us_amendatory", f"target_resolution:{resolution_status}", *_metadata_provenance),
                )
                if op is None:
                    op = node_op
                else:
                    extra_ops.append(node_op)
            witness_rule_id = RULE_REDESIGNATE_MULTI_KIND_PAIRS
        elif paired_parent_pairs is not None:
            # Equal-sized child, parent, and destination lists are paired by
            # source order.  The recognizer requires the enacted ``as so
            # redesignated`` parenthetical as proof that this is not a
            # cross-product scope.
            for idx, (from_addr, to_addr) in enumerate(paired_parent_pairs):
                node_op = LegalOperation(
                    op_id=f"{instruction_id}#pp{idx}",
                    sequence=sequence,
                    action=StructuralAction.RENUMBER,
                    target=from_addr,
                    destination=to_addr,
                    source=source,
                    witness_rule_id=RULE_REDESIGNATE_PAIRED_PARENT_CONTEXT,
                    provenance_tags=("us_amendatory", f"target_resolution:{resolution_status}", *_metadata_provenance),
                )
                if op is None:
                    op = node_op
                else:
                    extra_ops.append(node_op)
            witness_rule_id = RULE_REDESIGNATE_PAIRED_PARENT_CONTEXT
        elif each_parent_pairs is not None:
            # ``each of`` explicitly expands the same child/destination pairs
            # under every named parent; no parent is selected by list order.
            for idx, (from_addr, to_addr) in enumerate(each_parent_pairs):
                node_op = LegalOperation(
                    op_id=f"{instruction_id}#ep{idx}",
                    sequence=sequence,
                    action=StructuralAction.RENUMBER,
                    target=from_addr,
                    destination=to_addr,
                    source=source,
                    witness_rule_id=RULE_REDESIGNATE_EACH_PARENT_CONTEXT,
                    provenance_tags=("us_amendatory", f"target_resolution:{resolution_status}", *_metadata_provenance),
                )
                if op is None:
                    op = node_op
                else:
                    extra_ops.append(node_op)
            witness_rule_id = RULE_REDESIGNATE_EACH_PARENT_CONTEXT
        elif compound_chain_pairs is not None:
            # A two-stage chain first relabels a pair of siblings and then
            # relabels an equal-sized pair of children under the first new
            # parent.  The chain recognizer has already validated the singular
            # ``such <kind> (label)`` context and emits all four explicit
            # RENUMBERs with their nested destinations intact.
            for idx, (from_addr, to_addr) in enumerate(compound_chain_pairs):
                node_op = LegalOperation(
                    op_id=f"{instruction_id}#c{idx}",
                    sequence=sequence,
                    action=StructuralAction.RENUMBER,
                    target=from_addr,
                    destination=to_addr,
                    source=source,
                    witness_rule_id=RULE_REDESIGNATE_COMPOUND_CHAIN,
                    provenance_tags=("us_amendatory", f"target_resolution:{resolution_status}", *_metadata_provenance),
                )
                if op is None:
                    op = node_op
                else:
                    extra_ops.append(node_op)
            witness_rule_id = RULE_REDESIGNATE_COMPOUND_CHAIN
        elif table_redesignate_pairs:
            # 'redesignating the sections as described in the table' — the
            # (before, after) section-number pairs come from a sibling
            # <xhtml:table> in the parent subsection. The pairs are inherently
            # title-level RENUMBER ops (section:X -> section:Y at the title
            # root); even if the resolved `address` is deeper than title-level
            # (e.g. when the ref pointed to a specific section for context),
            # strip the address to title-level since the table contains ALL
            # section-number changes under the title, not sub-section edits.
            title_segments = tuple(p for p in address.path if p[0] == "title")
            if len(title_segments) != 1:
                finding = _finding(
                    TABLE_REDESIGNATE_AMBIGUOUS_TITLE_FINDING_RULE_ID,
                    "table-form redesignation: resolved target has ambiguous "
                    f"title scope (path={address.path}); needs exactly one title",
                )
            else:
                title_path = title_segments[0]
                for idx, (before, after) in enumerate(table_redesignate_pairs):
                    from_addr = LegalAddress(path=(title_path, ("section", before)))
                    to_addr = LegalAddress(path=(title_path, ("section", after)))
                    node_op = LegalOperation(
                        op_id=f"{instruction_id}#t{idx}",
                        sequence=sequence,
                        action=StructuralAction.RENUMBER,
                        target=from_addr,
                        destination=to_addr,
                        source=source,
                        witness_rule_id=RULE_REDESIGNATE_TABLE,
                        provenance_tags=("us_amendatory", f"target_resolution:{resolution_status}", *_metadata_provenance),
                    )
                    if op is None:
                        op = node_op
                    else:
                        extra_ops.append(node_op)
                witness_rule_id = RULE_REDESIGNATE_TABLE
        else:
            finding = _finding(
                UNRECOGNIZED_REDESIGNATE_FINDING_RULE_ID,
                "redesignation is multi-unit, non-numeric range, or other shape "
                "the lowering cannot safely emit RENUMBER ops for (no contiguous "
                "range, no paired label list, no multi-kind paired groups, no "
                "sibling table); held out as a typed residual — typically "
                "'redesignating the second subsection (X) as subsection (X)' "
                "(ordinal-prefixed duplicate) or redesignate-with-indenting-"
                "appropriately suffix.",
            )
        if compound_insert is not None and op is not None:
            host = address.parent()
            destination_matches = (
                op.action is StructuralAction.RENUMBER
                and bool(op.target.path)
                and op.target.path[-1]
                == (compound_insert.source_kind, compound_insert.source_label)
                and op.destination is not None
                and bool(op.destination.path)
                and op.destination.path[-1]
                == (
                    compound_insert.destination_kind,
                    compound_insert.destination_label,
                )
            )
            if host is not None and destination_matches:
                anchor = LegalAddress(
                    path=(
                        *host.path,
                        (compound_insert.anchor_kind, compound_insert.anchor_label),
                    )
                )
                target = LegalAddress(
                    path=(
                        *host.path,
                        (compound_insert.source_kind, compound_insert.source_label),
                    )
                )
                insert_rule = (
                    RULE_INSERT_NODE_BEFORE
                    if compound_insert.where == "before"
                    else RULE_INSERT_NODE_AFTER
                )
                extra_ops.append(
                    _make_op(
                        StructuralAction.INSERT,
                        rule_id=insert_rule,
                        operation_id=f"{instruction_id}#insert",
                        payload=payload_node,
                        anchor=anchor,
                        target=target,
                        extra_provenance_tags=(RULE_INSERT_NODE_EXPLICIT_SUBUNIT_SCOPE,),
                    )
                )
                witness_rule_id = RULE_REDESIGNATE_INSERT_COMPOUND
                finding = _finding(
                    RULE_REDESIGNATE_INSERT_COMPOUND,
                    "source-label reinsertion was split into a typed RENUMBER "
                    "and INSERT pair and grouped atomically",
                )
            elif not destination_matches:
                finding = _finding(
                    RULE_REDESIGNATE_INSERT_COMPOUND,
                    "compound reinsertion proof disagreed with the typed "
                    "redesignation destination; INSERT held out",
                )
        # Append prefix-strip witnesses AFTER the recognizer result. The op's
        # ``provenance_tags`` carries the strip trail so the lowered RENUMBER(s)
        # remain auditable; a single finding is emitted only when a strip was
        # applied AND no other finding was already on the instruction.
        if op is not None:
            extra_prov: list[str] = []
            if explicit_context_used:
                extra_prov.append(RULE_REDESIGNATE_EXPLICIT_PARENT_CONTEXT)
            if descriptor_used:
                extra_prov.append(RULE_REDESIGNATE_OPERAND_DESCRIPTOR)
            if bare_added_by_used:
                extra_prov.append(RULE_REDESIGNATE_BARE_ADDED_BY)
            if ordinal_present:
                extra_prov.append(RULE_REDESIGNATE_ORDINAL_DROPPED)
            if compound_cut:
                extra_prov.append(RULE_REDESIGNATE_COMPOUND_HELD_OUT)
            if ordering_suffix_present:
                extra_prov.append(RULE_REDESIGNATE_ORDERING_HELD_OUT)
            if compound_insert is not None:
                extra_prov.append(RULE_REDESIGNATE_INSERT_COMPOUND)
            if insert_redesignate_compound is not None:
                extra_prov.append(RULE_INSERT_REDESIGNATE_COMPOUND)
            if extra_prov:
                # Re-issue the op(s) with the additional provenance tags so the
                # strip trail is preserved on every lowered operation (§0).
                updated_ops: list[LegalOperation] = []
                for op_obj in (op, *extra_ops):
                    updated_ops.append(
                        LegalOperation(
                            op_id=op_obj.op_id,
                            sequence=op_obj.sequence,
                            action=op_obj.action,
                            target=op_obj.target,
                            destination=op_obj.destination,
                            anchor=op_obj.anchor,
                            payload=op_obj.payload,
                            source=op_obj.source,
                            applicability=op_obj.applicability,
                            text_patch=op_obj.text_patch,
                            group_id=op_obj.group_id,
                            witness_rule_id=op_obj.witness_rule_id,
                            provenance_tags=(*op_obj.provenance_tags, *extra_prov),
                            scope_confidence=op_obj.scope_confidence,
                            move_destination=op_obj.move_destination,
                        )
                    )
                op = updated_ops[0]
                extra_ops = updated_ops[1:]
            # Emit a single finding for the dominant prefix-strip when no
            # other finding was set. Compound-held-out wins over ordinal
            # (the compound split is the larger structural transformation).
            if finding is None:
                if compound_cut:
                    finding = _finding(
                        RULE_REDESIGNATE_COMPOUND_HELD_OUT,
                        "compound instruction — the redesignate prefix was lowered; "
                        "the secondary action clause (insert/transferring/striking/"
                        "amending) is held out as a typed residual (§1.8).",
                    )
                elif ordering_suffix_present:
                    finding = _finding(
                        RULE_REDESIGNATE_ORDERING_HELD_OUT,
                        "redesignation label pairs were lowered, but the source's "
                        "explicit sibling-ordering tail ('moving those/the "
                        "redesignated units so as to appear in alphabetical order') "
                        "has no LegalOperation sibling-slot carrier and is held out "
                        "as a strict-rejectable residual",
                    )
                elif ordinal_present:
                    finding = _finding(
                        RULE_REDESIGNATE_ORDINAL_DROPPED,
                        "redesignation prefixed by an ordinal tiebreaker ('the "
                        "second/third ...') — LawVM's LegalAddress cannot encode "
                        "duplicate-label instance selection positionally; the "
                        "tiebreaker was dropped for matching and the RENUMBER "
                        "targets the labelled address. When duplicate labels exist "
                        "the live-tree pick is non-deterministic from prose alone "
                        "(§1.1).",
                    )
                elif bare_added_by_used:
                    finding = _finding(
                        RULE_REDESIGNATE_BARE_ADDED_BY,
                        "source lineage used the bounded bare 'added by Public "
                        "Law' annotation; the citation was normalized to expose "
                        "the typed redesignation and remains strict-rejectable",
                    )
        elif ordinal_present or compound_cut or ordering_suffix_present:
            # A prefix was stripped but no recognizer matched — the strip did
            # not enable lowering. Preserve the strip-aware diagnostic so the
            # family is identifiable rather than the generic UNRECOGNIZED form.
            if compound_cut:
                finding = _finding(
                    RULE_REDESIGNATE_COMPOUND_HELD_OUT,
                    "compound instruction whose redesignate prefix was not "
                    "recognized by any redesignate recognizer after the "
                    "secondary-action cut; both clauses are held out as a "
                    "typed residual (§1.8).",
                )
            elif ordinal_present:
                finding = _finding(
                    RULE_REDESIGNATE_ORDINAL_DROPPED,
                    "redesignation prefixed by an ordinal tiebreaker ('the "
                    "second/third ...') that the recognizers still could not "
                    "match after stripping; held out as a typed residual.",
                )
            else:
                finding = _finding(
                    RULE_REDESIGNATE_ORDERING_HELD_OUT,
                    "source carries an explicit sibling-ordering tail, but no "
                    "typed redesignation pair was proven; the ordering directive "
                    "remains a strict-rejectable residual",
                )
    else:
        finding = _finding(
            UNRECOGNIZED_AMENDATORY_FORM_FINDING_RULE_ID,
            f"amendatory form not recognized (actions={actions!r}); the action "
            f"verb sequence has no matching family classifier",
        )

    if op is not None and definition_body_anchor_rule_active and finding is None:
        finding = _finding(
            RULE_DEFINITION_BODY_ANCHOR_OCCURRENCE,
            "typed Definitions heading/chapeau scope selected the body occurrence "
            "of the first strike operand; the defined-term label remains intact",
        )

    if op is not None:
        if codification_rule_active and finding is None:
            assert codification_payload is not None
            finding = _finding(
                RULE_CODIFICATION_TEXT_FROM_UNDERLYING_ACT,
                "new section body is sourced from the exact cited underlying "
                "Public Law section/subsection range; typed source join retained; "
                f"underlying_witness={codification_payload.underlying_source_witness[:400]!r}",
            )
        if resolution_status in {"metadata_title", "metadata_bare_section_strike"}:
            finding = _finding(
                TARGET_TITLE_FROM_PLAW_METADATA,
                "target title supplied from PLAW short-title preamble "
                f"({plaw_title_scope}); section had no explicit 'of title N' or sidenote ref",
            )
        elif cross_act_effective_date and finding is None:
            finding = _finding(
                CROSS_ACT_EFFECTIVE_DATE_RESOLUTION_FINDING_RULE_ID,
                "resolved a cross-Act commencement condition from the cited Public "
                f"Law/title effective-date witness ({cross_act_effective_date}); "
                f"scope={effective_scope_text[:400]!r}",
            )
        elif (
            applicability_scope is not None
            and applicability_scope_applied
            and finding is None
        ):
            finding = _finding(
                APPLICABILITY_AT_ENACTMENT_RULE_ID,
                "the sibling Effective Date clause governs case applicability at "
                "enactment; it does not defer the amendatory text's in-force status; "
                f"witness={applicability_scope.source_text[:400]!r}",
            )
        elif (
            _APPLICATION_BEGINNING_SCOPE_RE.search(effective_scope_text) is not None
            and finding is None
        ):
            finding = _finding(
                RULE_APPLICATION_BEGINNING_SCOPE,
                "the typed sibling Application clause defers the amendments "
                "to its source-owned beginning-on date; the date is carried "
                "into temporal metadata rather than guessed at enactment; "
                f"witness={effective_scope_text[:400]!r}",
            )
        elif effective_as_of_after_enactment and finding is None:
            finding = _finding(
                RULE_EFFECTIVE_AS_OF_AFTER_ENACTMENT,
                "the typed effective-as-of date is resolved from the source's "
                "enactment-relative period; the operation is not applied at "
                "enactment; "
                f"witness={effective_scope_text[:400]!r}",
            )
        elif has_conditional_no_force_scope and finding is None:
            finding = _finding(
                CONDITIONAL_NO_FORCE_EFFECT_SCOPE_RULE_ID,
                "the enclosing paragraph carries a typed no-force-or-effect "
                "condition; amendatory text remains pending until the source's "
                "future confirmation condition is resolved; "
                f"witness={effective_scope_text[:400]!r}",
            )
        elif inherited_via_prior_sibling and finding is None:
            finding = _finding(
                RULE_TARGET_INHERITED_FROM_PRIOR_SIBLING,
                "target inherited from the unique prior amendatory sibling named by "
                "the source phrase 'Such section'; strict consumers may reject this "
                "recovery when the sibling witness is not accepted",
            )
        status = (
            USInstructionStatus.ACCEPTED
            if on_title_11
            else USInstructionStatus.NEEDS_REVIEW
        )
        if not on_title_11:
            non_title_finding = _finding(
                NON_TITLE_TARGET_RULE_ID,
                f"resolved target is outside Title 11 ({address.path[0] if address.path else ()}); "
                "candidate withheld from Title 11 scope",
            )
            # The metadata-title observation is a coverage explanation, not a strict
            # barrier. Keep the non-title-scope finding dominant but do not erase it.
            finding = non_title_finding

    # When a family handler produced a finding but did not update
    # witness_rule_id from the default (UNRECOGNIZED_AMENDATORY_FORM), sync
    # it to the finding's own rule_id so the surfaced witness matches the
    # typed finding — the parse_witness and the finding should agree.
    if op is None and finding is not None:
        witness_rule_id = finding.rule_id

    # Atomic-group stamp (#186 follow-up). An instruction that lowered to MORE
    # THAN ONE member op (a list/range strike lowering to one REPEAL per member,
    # or the strike-and-insert node-restructure group above) is ONE atomic legal
    # act: all members apply together or none do. Route the members through the
    # shared ``enforce_group_atomicity`` kernel transform keyed by the
    # purpose-built ``group_id`` so the compound is stamped as an atomic unit at
    # the replay/dry-run seam. All members are accepted here (they lowered), so
    # the transform is byte-identical except for the shared ``group_id`` now on
    # every member — the atomicity itself binds downstream when a member fails to
    # apply. A single-op instruction is left untouched (no group).
    if op is not None and extra_ops:
        grouped = _lower_atomic_group(
            instruction_id, accepted_members=(op, *extra_ops)
        )
        assert grouped is not None  # all members accepted ⇒ never collapses here
        op = grouped[0]
        extra_ops = list(grouped[1:])

    if explicit_scope_provenance and op is not None:
        stamped = tuple(
            _dc_replace(
                op_obj,
                provenance_tags=(*op_obj.provenance_tags, *explicit_scope_provenance),
            )
            for op_obj in (op, *extra_ops)
        )
        op = stamped[0]
        extra_ops = list(stamped[1:])

    if sentence_parent_scope_applied and op is not None:
        stamped = tuple(
            _dc_replace(
                op_obj,
                provenance_tags=(
                    *op_obj.provenance_tags,
                    RULE_SENTENCE_PARENT_SCOPE,
                ),
            )
            for op_obj in (op, *extra_ops)
        )
        op = stamped[0]
        extra_ops = list(stamped[1:])

    if has_local_effective_date_reference and op is not None:
        stamped = tuple(
            _dc_replace(
                op_obj,
                provenance_tags=(
                    *op_obj.provenance_tags,
                    LOCAL_EFFECTIVE_DATE_REFERENCE_RULE_ID,
                ),
            )
            for op_obj in (op, *extra_ops)
        )
        op = stamped[0]
        extra_ops = list(stamped[1:])

    if effective_as_of_after_enactment and op is not None:
        stamped = tuple(
            _dc_replace(
                op_obj,
                provenance_tags=(
                    *op_obj.provenance_tags,
                    RULE_EFFECTIVE_AS_OF_AFTER_ENACTMENT,
                ),
            )
            for op_obj in (op, *extra_ops)
        )
        op = stamped[0]
        extra_ops = list(stamped[1:])

    # Fan out the subsection-local effective-date witness to every member of a
    # compound instruction.  Some redesignation branches construct their
    # RENUMBER members directly rather than through ``_make_op``; stamping at
    # this seam keeps the temporal scope evidence monotone across the whole
    # source instruction (§1.8/§2.10).
    if _SUBSECTION_EFFECTIVE_SCOPE_RE.search(effective_scope_text) is not None and op is not None:
        stamped = tuple(
            _dc_replace(
                op_obj,
                provenance_tags=(
                    *op_obj.provenance_tags,
                    RULE_SIBLING_SUBSECTION_EFFECTIVE_SCOPE,
                ),
            )
            for op_obj in (op, *extra_ops)
        )
        op = stamped[0]
        extra_ops = list(stamped[1:])

    if _APPLICATION_BEGINNING_SCOPE_RE.search(effective_scope_text) is not None and op is not None:
        stamped = tuple(
            _dc_replace(
                op_obj,
                provenance_tags=(
                    *op_obj.provenance_tags,
                    RULE_APPLICATION_BEGINNING_SCOPE,
                ),
            )
            for op_obj in (op, *extra_ops)
        )
        op = stamped[0]
        extra_ops = list(stamped[1:])

    if payload_structural_quote_normalized and op is not None:
        stamped = tuple(
            _dc_replace(
                op_obj,
                provenance_tags=(
                    *op_obj.provenance_tags,
                    RULE_NORMALIZE_STRUCTURAL_QUOTE_MARKERS,
                ),
            )
            for op_obj in (op, *extra_ops)
        )
        op = stamped[0]
        extra_ops = list(stamped[1:])
        if finding is None:
            finding = _finding(
                STRUCTURAL_QUOTE_MARKER_NORMALIZATION_FINDING_RULE_ID,
                "typed structural payload children prove repeated USLM wrapper "
                "quotes immediately before unit markers; normalized them before "
                "replay while preserving ordinary interior quotes",
            )

    return USAmendmentInstruction(  # noqa: B035
        instruction_id=instruction_id,
        instruction_status=status,
        witness_rule_id=witness_rule_id,
        action=family,
        target_phrase=target_phrase,
        target_href=target_href,
        target_address=address,
        operation=op,
        extra_operations=tuple(extra_ops),
        finding=finding,
        parse_witness=ParseWitness(rule_id=witness_rule_id),
        raw_text=raw_text,
    )


# ---------------------------------------------------------------------------
# Instruction extraction from a USLM section
# ---------------------------------------------------------------------------


def _first_usc_ref(
    content: ET.Element,
    *,
    exclude: ET.Element | set[ET.Element] | frozenset[ET.Element] | None = None,
) -> tuple[str, str]:
    """Return ``(prose_phrase, href)`` for the first USC structural ref in content.

    Refs that live inside a ``<quotedText>`` / ``<quotedContent>`` operand subtree
    are SKIPPED: such a ref is part of the struck/inserted literal (a cross-citation
    being edited as text), never the instruction's own amendment target. Scanning
    them would hijack the target onto the operand's cited section instead of the
    section actually being amended (no silent target hijack, Prime Directive).

    ``exclude`` drops additional sub-trees (e.g. sibling amendatory units when
    resolving an intermediate ancestor's own target) so their refs do not leak into
    the ancestor's target scan.
    """
    cache = _US_FIRST_USC_REF_CACHE_CTX.get()
    if exclude is None:
        exclude_set: set[ET.Element] = set()
    elif isinstance(exclude, ET.Element):
        exclude_set = {exclude}
    else:
        exclude_set = set(exclude)
    cache_key = (id(content), tuple(sorted(id(excluded) for excluded in exclude_set)))
    if cache is not None:
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

    for ref, in_non_target in _iter_with_non_target_depth(content, exclude=exclude_set):
        if in_non_target or _localname(ref.tag) != "ref":
            continue
        href = ref.get("href", "")
        if "/usc/" not in href:
            continue
        phrase = "".join(ref.itertext()).strip()
        # Skip pure "note" citations (editorial cross-refs), not amendment targets.
        if phrase.lower().endswith("note"):
            continue
        result = (phrase, href)
        if cache is not None:
            cache[cache_key] = result
        return result
    result = ("", "")
    if cache is not None:
        cache[cache_key] = result
    return result


def _collect_act_section_reference_mappings(
    section: ET.Element,
    *,
    statute_id: str,
) -> tuple[USActSectionReferenceMapping, ...]:
    """Collect source-owned Act-section → USC-section mappings in one section.

    The mapping source is the *unit chapeau* and its own structural USC ref.  A
    child payload is excluded from both scans, so a citation being inserted or
    struck cannot become a mapping merely because it appears earlier in the XML
    walk.  Only an exact one-label Act-relative head and a section-level USC ref
    are admitted; all other shapes remain outside this comparison-only carrier.
    """
    if not _ACT_SECTION_REFERENCE_RE.search(_text_of(section)):
        return ()

    candidates: list[ET.Element] = [section]
    candidates.extend(
        elem
        for elem in section.iter()
        if elem is not section
        and _localname(elem.tag) in _UNIT_TAGS
        and _amending_actions(elem)
    )
    mappings: list[USActSectionReferenceMapping] = []
    seen: set[tuple[str, str, str]] = set()
    for unit in candidates:
        exclusions = _amendatory_unit_children(unit)
        source_text = _shallow_text(unit, exclude=exclusions)
        matches = tuple(
            match
            for match in _ACT_SECTION_REFERENCE_RE.finditer(source_text)
            if _act_section_reference_has_act_connector(source_text, match.end())
        )
        if len(matches) != 1:
            continue
        phrase, href = _first_usc_ref(unit, exclude=exclusions)
        if (
            not phrase
            or source_text.casefold().find(phrase.casefold(), matches[0].end()) < 0
        ):
            # A unit may mention an earlier Act section in an ``as added by``
            # parenthetical before its own target ref.  The typed ref must follow
            # the candidate Act-relative label; otherwise pairing the first ref
            # would create an invented mapping (e.g. section 531 → 10 U.S.C. 824a).
            continue
        target = parse_usc_target_href(href) if href else None
        if target is None and phrase:
            target = parse_usc_target_phrase(phrase)
        if target is None:
            continue
        if target.leaf_kind() != "section":
            # A source Act-relative head may cite a subsection/paragraph of the
            # codified destination (``103K(c)(4)`` → ``3034b(c)(4)``).  The
            # mapping owns the section identity; retain only the typed title /
            # section prefix and never infer a descendant label.
            if (
                len(target.path) < 2
                or target.path[0][0] != "title"
                or target.path[1][0] != "section"
            ):
                continue
            target = LegalAddress(path=target.path[:2])
        act_section = matches[0].group("section")
        source_instruction_id = (
            unit.get("identifier")
            or unit.get("id")
            or f"{statute_id}#act-section-reference-{len(mappings) + 1}"
        )
        key = (source_instruction_id, act_section, str(target))
        if key in seen:
            continue
        seen.add(key)
        mappings.append(
            USActSectionReferenceMapping(
                source_statute_id=statute_id,
                source_instruction_id=source_instruction_id,
                source_text=source_text,
                act_section=act_section,
                target=target,
            )
        )
    return tuple(mappings)


def _iter_with_non_target_depth(
    root: ET.Element,
    *,
    exclude: ET.Element | set[ET.Element] | frozenset[ET.Element] | None = None,
) -> Iterable[tuple[ET.Element, bool]]:
    """Pre-order walk yielding ``(element, inside_non_target_container)`` per node.

    ``inside_non_target_container`` is ``True`` once the walk has descended into (or
    onto) a quoted-operand subtree (see ``_NON_TARGET_REF_CONTAINER_TAGS``) — the
    region whose refs are struck/inserted operand literals, never the instruction's
    own amendment target.

    ``exclude`` drops additional sub-trees entirely (e.g. sibling amendatory units when
    resolving an intermediate ancestor's own target).
    """
    if exclude is None:
        exclude_set: set[ET.Element] = set()
    elif isinstance(exclude, ET.Element):
        exclude_set = {exclude}
    else:
        exclude_set = set(exclude)

    def _walk(node: ET.Element, inside: bool) -> Iterable[tuple[ET.Element, bool]]:
        if node in exclude_set:
            return
        here = inside or _localname(node.tag) in _NON_TARGET_REF_CONTAINER_TAGS
        yield node, here
        for child in node:
            yield from _walk(child, here)

    yield from _walk(root, False)


def _unit_own_target(
    unit: ET.Element,
    *,
    exclude: ET.Element | set[ET.Element] | frozenset[ET.Element] | None = None,
) -> LegalAddress | None:
    """Resolve a unit's OWN absolute USC target from its direct prose/ref, if any.

    Only the unit's own ``<content>`` text (not its nested amendatory sub-units) is
    consulted, so a parent's "Section X of title N is amended—" resolves to X
    without bleeding a child's "in section Y" into the parent's target. ``exclude``
    drops sub-trees (the descendant leaf units and/or sibling amendatory units) from
    the prose/ref scan.
    """
    # A parent instruction owns only its own head.  Every direct structural child
    # is a separate unit, whether or not it carries an ``amendingAction`` (a
    # non-amendatory sibling can still contain an editorial USC note ref).  Never
    # let that child text become the parent's target by XML order.
    if exclude is None:
        target_exclusions: set[ET.Element] = set()
    elif isinstance(exclude, ET.Element):
        target_exclusions = {exclude}
    else:
        target_exclusions = set(exclude)
    target_exclusions.update(
        child for child in unit if _localname(child.tag) in _UNIT_TAGS
    )
    phrase, href = _first_usc_ref(unit, exclude=target_exclusions)
    addr, status = _resolve_target(phrase, href)
    if addr is not None:
        return addr
    # No ref: try the unit's own direct prose head ("Section X of title N ...").
    # Scan only text outside the excluded descendant sub-units.
    own_text = _shallow_text(unit, exclude=target_exclusions)
    return parse_usc_target_phrase(own_text)


# A title-only enclosing scope: a parent chapeau that amends a WHOLE title with no
# section of its own — "Part I of title 18, United States Code, is amended—" (or the
# bare ``<ref href="/us/usc/t18">`` the converter emits for it). It names the title
# the enacted language operates under but no codified section, so it does not resolve
# to a target address. We thread the TITLE alone so a leaf that names its own section
# in relative prose ("(A) in section 1583(a), by striking …") can resolve under it —
# the title is the OLRC's own (enacted) scope, never invented. The prose form must
# carry "United States Code" so a stray "title 18 of the report" is not mistaken for
# a USC title.
#
# ``_TITLE_ONLY_PROSE_RE`` is routed through ``compile_classifier_regex`` (Wave 5
# migration, regex review M4) so the backtracking lint and required-literal
# prefilter are enforced (AGENTS.md §2.4); ``_TITLE_ONLY_HREF_RE`` is a pure-lexical
# URL-shape recognizer with a ``$``-anchored ``\d+`` title group, kept raw.
_TITLE_ONLY_HREF_RE = re.compile(r"^/us/usc/t(?P<title>\d+)/?$")
_TITLE_ONLY_PROSE_RE = compile_classifier_regex(
    r"\btitle\s+(?P<title>\d+),?\s+United\s+States\s+Code\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.title_only_prose_re",
)


def _unit_title_only_scope(
    unit: ET.Element,
    *,
    exclude: ET.Element | set[ET.Element] | frozenset[ET.Element] | None = None,
) -> str:
    """The bare USC title a unit's title-only chapeau scopes, or "".

    Returns the title number when the unit's own ref/prose names a whole USC title
    with NO section ("Part I of title 18, United States Code" / ``/us/usc/t18``).
    Returns "" when the unit names a section (that is a full target, handled by
    :func:`_unit_own_target`) or names no USC title at all. Never invents a title.
    """
    phrase, href = _first_usc_ref(unit, exclude=exclude)
    # A section-bearing href/prose is a full target, not a title-only scope.
    if href:
        m = _TITLE_ONLY_HREF_RE.match(href.strip())
        if m is not None:
            return m.group("title")
    own_text = _shallow_text(unit, exclude=exclude)
    # If the unit's own prose already names a "section X of title N", that is a full
    # target (or a relative one); do not treat it as a bare title-only scope.
    if parse_usc_target_phrase(own_text) is not None:
        return ""
    m = _TITLE_ONLY_PROSE_RE.search(own_text)
    if m is not None:
        return m.group("title")
    return ""


def _ancestor_title_only_scope(
    section: ET.Element,
    leaf: ET.Element,
    parent_of: Mapping[ET.Element, ET.Element | None],
) -> str:
    """The nearest ancestor (or section chapeau) that scopes a bare title.

    A conforming-amendment list is often headed "(a) Title 11.—" with descendant
    units that name their own section ("(2) in section 1102(g)..."). The title is
    threaded from this ancestor so the relative section reference resolves. Sibling
    amendatory units are excluded from the ancestor's scan so their refs do not leak.
    """
    ancestor = parent_of.get(leaf)
    while ancestor is not None:
        scope = _unit_title_only_scope(ancestor, exclude=_amendatory_unit_children(ancestor))
        if scope:
            return scope
        ancestor = parent_of.get(ancestor)
    # The title-only scope may live directly on the section's chapeau/content.
    for tag in ("u:chapeau", "u:content"):
        head_el = section.find(tag, _NS)
        if head_el is not None:
            scope = _unit_title_only_scope(head_el)
            if scope:
                return scope
    return ""


_UNIT_TAGS = ("subsection", "paragraph", "subparagraph", "clause", "subclause")


def _amendatory_unit_children(parent: ET.Element) -> set[ET.Element]:
    """Direct structural-unit children of ``parent`` (for target-scan exclusion).

    The historical name is retained for the cache/API seam, but non-amendatory
    siblings belong here too: a meta paragraph can carry a USC note/ref that is
    not the parent's amendment target, and XML order must never make it one.
    """
    cache = _US_AMENDATORY_UNIT_CHILDREN_CACHE_CTX.get()
    key = id(parent)
    if cache is not None:
        cached = cache.get(key)
        if cached is not None:
            return set(cached)
    out: set[ET.Element] = set()
    for child in parent:
        if _localname(child.tag) not in _UNIT_TAGS:
            continue
        out.add(child)
    if cache is not None:
        cache[key] = frozenset(out)
    return out


def _shallow_text(
    elem: ET.Element,
    *,
    exclude: ET.Element | set[ET.Element] | frozenset[ET.Element] | None = None,
) -> str:
    """Concatenated text of ``elem`` excluding the ``exclude`` sub-tree(s).

    Text inside a quoted-operand container (see ``_NON_TARGET_REF_CONTAINER_TAGS``)
    is dropped (its *tail* — the surrounding instruction prose — is kept). This
    keeps the prose head scan (``_unit_own_target``) from parsing a quoted operand
    literal such as ``"section 7222 of title 10, United States Code"`` as the
    unit's own amendment target: that string is the struck/inserted phrase, not
    the section being amended. Mirrors the same no-hijack discipline as
    :func:`_first_usc_ref`.

    ``exclude`` may be a single element, a set/frozenset of elements, or ``None``.
    Multiple exclusions are used when resolving an intermediate ancestor's own
    target, so sibling amendatory units do not leak their anchors into the
    ancestor's target scan.
    """
    if exclude is None:
        exclude_set: set[ET.Element] = set()
    elif isinstance(exclude, ET.Element):
        exclude_set = {exclude}
    else:
        exclude_set = set(exclude)
    cache = _US_SHALLOW_TEXT_CACHE_CTX.get()
    cache_key = (id(elem), tuple(sorted(id(excluded) for excluded in exclude_set)))
    if cache is not None:
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

    parts: list[str] = []

    def _is_dropped(node: ET.Element) -> bool:
        # Exclude set drops the descendant leaf / sibling sub-units; quoted operands
        # drop the struck/inserted literal. In both cases the node's OWN text is
        # suppressed but its TAIL (the surrounding instruction prose) is kept.
        return node in exclude_set or _localname(node.tag) in _NON_TARGET_REF_CONTAINER_TAGS

    def _walk(node: ET.Element) -> None:
        if _is_dropped(node):
            return
        if node.text:
            parts.append(node.text)
        for child in node:
            _walk(child)
            if child.tail:
                parts.append(child.tail)

    if elem.text:
        parts.append(elem.text)
    for child in elem:
        _walk(child)
        if child.tail:
            parts.append(child.tail)
    text = _collapse_ws_strip("".join(parts))
    if cache is not None:
        cache[cache_key] = text
    return text


def _sibling_title_scopes(section: ET.Element) -> dict[ET.Element, LegalAddress]:
    """Derive unique title-only scopes from explicit amendatory siblings.

    Some USLM lists establish a title on one sibling and refer to it from the
    next sibling as ``of such title`` (PL 116-283 §501(c)(1)/(2)). The source
    tree supplies a real scope witness, but it is not a parent target. Group
    amendatory units by their nearest amendatory parent, collect titles only from
    siblings with their own explicit target, and admit a title-only scope only
    when the group proves exactly one title. Conflicting sibling titles remain
    unresolved rather than being selected by XML order.
    """
    parent_of: dict[ET.Element, ET.Element | None] = {section: None}
    for parent in section.iter():
        for child in parent:
            parent_of[child] = parent

    units = {
        elem
        for elem in section.iter()
        if _localname(elem.tag) in _UNIT_TAGS and _amending_actions(elem)
    }
    if not units:
        return {}

    groups: dict[ET.Element, list[ET.Element]] = {}
    for elem in units:
        ancestor = parent_of.get(elem)
        while ancestor is not None and ancestor not in units and ancestor is not section:
            ancestor = parent_of.get(ancestor)
        group_parent = ancestor if ancestor in units else section
        groups.setdefault(group_parent, []).append(elem)

    scopes: dict[ET.Element, LegalAddress] = {}
    for members in groups.values():
        if len(members) < 2:
            continue
        explicit_titles: set[str] = set()
        own_targets: dict[ET.Element, LegalAddress | None] = {}
        for member in members:
            target = _unit_own_target(
                member,
                exclude=_amendatory_unit_children(member),
            )
            own_targets[member] = target
            title = _address_title(target)
            if title:
                explicit_titles.add(title)
        if len(explicit_titles) != 1:
            continue
        title = next(iter(explicit_titles))
        scope = LegalAddress(path=(("title", title),))
        for member, own_target in own_targets.items():
            if own_target is not None:
                continue
            shallow = _shallow_text(
                member,
                exclude=_amendatory_unit_children(member),
            )
            if parse_relative_usc_target(shallow, inherited_title=title) is not None:
                scopes[member] = scope
    return scopes


_SUCH_SECTION_TARGET_RE = compile_classifier_regex(
    r"\bsuch\s+section\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.such_section_target",
)
_SUCH_TITLE_TARGET_RE = compile_classifier_regex(
    r"\bsuch\s+title\b",
    re.IGNORECASE,
    classifier_id="us.amendatory.such_title_target",
)
_RELATIVE_CONTAINER_SUCH_TITLE_RE = re.compile(
    r"(?:^|\([0-9A-Za-z]+\)\s*|[—–-]\s*)"
    r"(?:chapter|subchapter|part)\s+[0-9A-Za-z]+"
    r"(?:\s+of\s+(?:chapter|subchapter|part)\s+[0-9A-Za-z]+)*"
    r"\s+of\s+such\s+title\b",
    re.IGNORECASE,
)


def _has_relative_such_title_target(text: str) -> bool:
    """Whether a unit head names a relative USC section under ``such title``.

    ``such title`` also appears in non-target prose such as ``the item at the
    beginning of chapter 2 of such title``.  That wording supplies no section
    identity and must not open the sibling-title recovery lane.  Require the
    typed relative-section recognizer to prove the section-bearing construction;
    the broad surface predicate remains only a cheap prefilter.
    """
    if _SUCH_TITLE_TARGET_RE.search(text) is None:
        return False
    match = _RELATIVE_PROSE_TARGET_RE.search(text)
    if match is None:
        return False
    return "of such title" in match.group(0).casefold()


def _has_relative_such_title_scope(text: str) -> bool:
    """Whether a source chapeau carries a section or container such-title scope.

    A chapter-level chapeau (for example, Chapter 144 of such title is
    amended) proves the title but not a section identity. It may therefore
    authorize a descendant's independently named bare section only after the
    same prior-sibling title witness used by the section-relative lane. The
    container match is a scope prefilter; it never creates a replay target.
    """
    return _has_relative_such_title_target(text) or (
        _RELATIVE_CONTAINER_SUCH_TITLE_RE.search(text) is not None
    )


@dataclass(frozen=True, slots=True)
class _PriorSiblingTargetResolution:
    """Typed result for the source ``Such section`` target-recovery lane."""

    target: LegalAddress | None = None
    candidate_targets: tuple[LegalAddress, ...] = ()
    ambiguous: bool = False


@dataclass(frozen=True, slots=True)
class _PriorSiblingTitleResolution:
    """Typed title-only scope recovered from prior amendatory siblings."""

    title: str | None = None
    candidate_titles: tuple[str, ...] = ()
    ambiguous: bool = False


def _prior_sibling_target_resolution(
    section: ET.Element,
    unit: ET.Element,
) -> _PriorSiblingTargetResolution:
    """Resolve ``Such section`` from a unique prior amendatory sibling.

    The USLM source sometimes puts an explicit USC reference on one amendatory
    sibling and then opens the next sibling with ``Such section is further
    amended``.  The latter is a legal reference to the immediately preceding
    subject, not a license to search the live USC tree.  This occurs both between
    top-level subsections and between nested paragraphs in one amendatory branch.
    Admit recovery only when the relevant prior sibling set proves exactly one
    address; conflicting prior addresses remain an ambiguity finding.
    """
    parent_of: dict[ET.Element, ET.Element | None] = {section: None}
    for parent in section.iter():
        for child in parent:
            parent_of[child] = parent

    def _outermost_branch(elem: ET.Element) -> ET.Element | None:
        branch: ET.Element | None = None
        current: ET.Element | None = elem
        while current is not None and current is not section:
            if _localname(current.tag) in _UNIT_TAGS and _amending_actions(current):
                branch = current
            current = parent_of.get(current)
        return branch

    def _resolve_candidates(
        prior_units: list[ET.Element],
        *,
        collapse_to_section: bool,
        inherited_title: str | None = None,
    ) -> _PriorSiblingTargetResolution:
        candidates: list[LegalAddress] = []
        for prior in prior_units:
            target = _unit_own_target(
                prior,
                exclude=_amendatory_unit_children(prior),
            )
            if target is None and inherited_title is not None:
                # A direct sibling may name its section as ``section N of such
                # title``.  The target recognizer can prove that relative section
                # once a unique title is supplied by the immediately preceding
                # amendatory branch; do not substitute that branch's section label.
                target = parse_relative_usc_target(
                    _shallow_text(
                        prior,
                        exclude=_amendatory_unit_children(prior),
                    ),
                    inherited_title=inherited_title,
                )
            if target is None:
                continue
            if collapse_to_section:
                # ``Such section`` names the section identity, not the child
                # unit carried by a preceding outer branch.  Two source
                # witnesses such as ``§7306(a)`` and ``§7306(b)`` therefore
                # corroborate one section; section-scoping here keeps that
                # agreement deterministic while retaining conflicting
                # title/section pairs as ambiguity.
                candidate = _section_scoped(target)
            else:
                # A direct nested sibling can use ``such section`` while the
                # preceding sibling's own target establishes a deeper parent
                # (``section 638a(b)(2)`` followed by ``Subparagraph (B)``).
                # Preserve that source-owned parent so the current typed child
                # scope is appended below it; collapsing to the bare section
                # would lose ``(b)(2)`` and mis-target the replacement.
                candidate = target
            if candidate not in candidates:
                candidates.append(candidate)
        if len(candidates) == 1:
            return _PriorSiblingTargetResolution(
                target=candidates[0],
                candidate_targets=tuple(candidates),
            )
        if len(candidates) > 1:
            return _PriorSiblingTargetResolution(
                candidate_targets=tuple(candidates),
                ambiguous=True,
            )
        return _PriorSiblingTargetResolution()

    # Nested amendatory children can carry the alias on an enclosing paragraph
    # while their outer subsection is only a presentation/container branch (the
    # §7306(c)(1)(A/B) witness). Find the nearest source unit whose own shallow
    # prose says ``such section``; quoted payloads and sibling descendants remain
    # excluded by the typed shallow-text carrier.
    scope_branch: ET.Element | None = None
    current: ET.Element | None = unit
    while current is not None and current is not section:
        if _localname(current.tag) in _UNIT_TAGS and _amending_actions(current):
            unit_head = _shallow_text(
                current,
                exclude=_amendatory_unit_children(current),
            )
            if _SUCH_SECTION_TARGET_RE.search(unit_head) is not None:
                scope_branch = current
                break
        current = parent_of.get(current)
    if scope_branch is None:
        return _PriorSiblingTargetResolution()

    branch = _outermost_branch(scope_branch)
    if branch is None:
        return _PriorSiblingTargetResolution()

    branches: list[ET.Element] = []
    for elem in section.iter():
        if _localname(elem.tag) not in _UNIT_TAGS or not _amending_actions(elem):
            continue
        if _outermost_branch(elem) is elem:
            branches.append(elem)
    try:
        branch_index = branches.index(branch)
    except ValueError:
        return _PriorSiblingTargetResolution()

    # A relative direct sibling may need only the title established by an earlier
    # branch.  Admit that context when the source proves exactly one title; a
    # cross-title set remains unresolved rather than selecting by XML order.
    prior_branch_titles: set[str] = set()
    for prior_branch in branches[:branch_index]:
        branch_targets = [
            _unit_own_target(
                prior_branch,
                exclude=_amendatory_unit_children(prior_branch),
            )
        ]
        branch_targets.extend(
            _unit_own_target(
                descendant,
                exclude=_amendatory_unit_children(descendant),
            )
            for descendant in prior_branch.iter()
            if descendant is not prior_branch
            and _localname(descendant.tag) in _UNIT_TAGS
            and _amending_actions(descendant)
        )
        prior_branch_titles.update(
            title
            for target in branch_targets
            if target is not None
            for title in (_address_title(target),)
            if title
        )
    inherited_title = (
        next(iter(prior_branch_titles)) if len(prior_branch_titles) == 1 else None
    )

    # Resolve against direct prior siblings under the same source parent first;
    # this is the narrowest source-owned scope and avoids broadening to unrelated
    # branches. If that paragraph has no prior target, the outer branch lane below
    # supplies the section established by earlier top-level siblings.
    direct_parent = parent_of.get(scope_branch)
    if direct_parent is not None:
        siblings = [
            child
            for child in direct_parent
            if _localname(child.tag) in _UNIT_TAGS
            and _amending_actions(child)
        ]
        try:
            sibling_index = siblings.index(scope_branch)
        except ValueError:
            sibling_index = -1
        if sibling_index > 0:
            direct_resolution = _resolve_candidates(
                siblings[:sibling_index],
                collapse_to_section=False,
                inherited_title=inherited_title,
            )
            if (
                direct_resolution.target is not None
                or direct_resolution.ambiguous
            ):
                return direct_resolution

    return _resolve_candidates(
        branches[:branch_index],
        collapse_to_section=True,
        inherited_title=inherited_title,
    )


def _prior_sibling_title_resolution(
    section: ET.Element,
    unit: ET.Element,
) -> _PriorSiblingTitleResolution:
    """Resolve ``such title`` from one unique prior amendatory branch title.

    This is deliberately narrower than a live-tree lookup: the current branch
    must carry the source phrase ``such title`` and the nearest prior sibling
    branches must expose exactly one explicit USC title.  Conflicting or absent
    titles remain unresolved, preserving the target ambiguity.
    """
    parent_of: dict[ET.Element, ET.Element | None] = {section: None}
    for parent in section.iter():
        for child in parent:
            parent_of[child] = parent

    def _outermost_branch(elem: ET.Element) -> ET.Element | None:
        branch: ET.Element | None = None
        current: ET.Element | None = elem
        while current is not None and current is not section:
            if _localname(current.tag) in _UNIT_TAGS and _amending_actions(current):
                branch = current
            current = parent_of.get(current)
        return branch

    # Find every enclosing source unit whose own shallow head says ``of such
    # title``.  The nearest one owns the current branch's relative section, while
    # an outer grouping unit may still be the only place where preceding title
    # evidence is visible (for example, §1611(c)(1)(A) under the c branch).
    scope_units: list[ET.Element] = []
    current: ET.Element | None = unit
    while current is not None and current is not section:
        head = _shallow_text(
            current,
            exclude=_amendatory_unit_children(current),
        )
        if _has_relative_such_title_scope(head):
            scope_units.append(current)
        current = parent_of.get(current)
    if not scope_units:
        return _PriorSiblingTitleResolution()

    def _titles_from_units(units: list[ET.Element]) -> set[str]:
        titles: set[str] = set()
        for prior in units:
            # A source branch may carry its explicit USC target on a nested child
            # rather than on the branch chapeau itself (for example, §651(a)(1)
            # establishes title 10 before top-level §651(b)/(c) say ``of such
            # title``). Descendant targets are exact source witnesses; collecting
            # all of them preserves ambiguity instead of selecting by XML order.
            candidates = [
                _unit_own_target(prior, exclude=_amendatory_unit_children(prior))
            ]
            candidates.extend(
                _unit_own_target(
                    descendant,
                    exclude=_amendatory_unit_children(descendant),
                )
                for descendant in prior.iter()
                if descendant is not prior
                and _localname(descendant.tag) in _UNIT_TAGS
                and _amending_actions(descendant)
            )
            titles.update(
                title
                for candidate in candidates
                if candidate is not None
                for title in (_address_title(candidate),)
                if title
            )
        return titles

    def _resolution_for_siblings(
        siblings: list[ET.Element],
        current_index: int,
        *,
        include_later_conflicts: bool,
    ) -> _PriorSiblingTitleResolution:
        if current_index <= 0:
            return _PriorSiblingTitleResolution()
        # Later siblings cannot authorize the current target, but their explicit
        # title witnesses still matter for conflict detection. A unique title is
        # admitted only when the preceding siblings also prove that same title;
        # two titles anywhere in the sibling set remain an ambiguity finding.
        prior_titles = _titles_from_units(siblings[:current_index])
        all_titles = (
            _titles_from_units(siblings)
            if include_later_conflicts
            else prior_titles
        )
        if len(all_titles) > 1:
            return _PriorSiblingTitleResolution(
                candidate_titles=tuple(sorted(all_titles)),
                ambiguous=True,
            )
        if len(all_titles) == 1 and prior_titles == all_titles:
            title = next(iter(all_titles))
            return _PriorSiblingTitleResolution(
                title=title,
                candidate_titles=(title,),
            )
        return _PriorSiblingTitleResolution(
            candidate_titles=tuple(sorted(all_titles)),
        )

    # First use the nearest ``such title`` unit's direct siblings. This preserves
    # the narrow source scope and avoids consulting unrelated branches.
    for scope_branch in scope_units:
        parent = parent_of.get(scope_branch)
        if parent is None:
            continue
        siblings = [
            child
            for child in parent
            if _localname(child.tag) in _UNIT_TAGS and _amending_actions(child)
        ]
        try:
            branch_index = siblings.index(scope_branch)
        except ValueError:
            continue
        direct_resolution = _resolution_for_siblings(
            siblings,
            branch_index,
            include_later_conflicts=True,
        )
        if direct_resolution.title is not None or direct_resolution.ambiguous:
            return direct_resolution

    # If the nearest scope is the first child of an amendatory grouping, the
    # preceding title witness may live on an earlier top-level branch. Fall back
    # to that exact outer branch set, retaining the same all-vs-prior conflict
    # gate above.
    branch = _outermost_branch(unit)
    if branch is None:
        return _PriorSiblingTitleResolution()
    branches: list[ET.Element] = []
    for elem in section.iter():
        if _localname(elem.tag) not in _UNIT_TAGS or not _amending_actions(elem):
            continue
        if _outermost_branch(elem) is elem:
            branches.append(elem)
    try:
        branch_index = branches.index(branch)
    except ValueError:
        return _PriorSiblingTitleResolution()
    # A top-level branch often contains several independent title families (for
    # example Title 10 sections followed by Title 5 executive-schedule sections).
    # A later branch is not evidence against an already-proven prior title across
    # those families.  Conflict detection remains active in the nearest direct
    # sibling set above, where the source actually places competing witnesses.
    outer_resolution = _resolution_for_siblings(
        branches,
        branch_index,
        include_later_conflicts=False,
    )
    if outer_resolution.title is not None or outer_resolution.ambiguous:
        return outer_resolution

    # A nested relative head may sit below an amendatory group whose earlier
    # sibling carries the only explicit title witness (for example, paragraph
    # ``(3)(A)`` saying ``of such title`` after paragraph ``(1)`` names title
    # 38).  The direct sibling set above then has no target-bearing member, and
    # the outermost-branch set can collapse the whole group into one branch.
    # Walk the exact ancestor chain and inspect each ancestor's prior unit
    # siblings.  This remains source-local and ambiguity-safe: no live-tree
    # lookup, source-order winner, or bare title is admitted without one unique
    # typed title witness.
    for scope_branch in scope_units:
        current: ET.Element | None = scope_branch
        while current is not None and current is not section:
            parent = parent_of.get(current)
            if parent is None:
                break
            siblings = [
                child
                for child in parent
                if _localname(child.tag) in _UNIT_TAGS
                and _amending_actions(child)
            ]
            try:
                branch_index = siblings.index(current)
            except ValueError:
                branch_index = -1
            if branch_index > 0:
                ancestor_resolution = _resolution_for_siblings(
                    siblings,
                    branch_index,
                    include_later_conflicts=True,
                )
                if (
                    ancestor_resolution.title is not None
                    or ancestor_resolution.ambiguous
                ):
                    return ancestor_resolution
            current = parent
    return outer_resolution


# A unit head "Section X(...) is amended" / "Section X(...) of such title is
# amended" / "Paragraph (N) of section X(...) is amended" with NO explicit
# "of title M" names its USC section in prose but inherits the title from the
# enclosing Act's context. We thread that title ONLY from the
# section's OWN govinfo classification refs (``<ref href="/us/usc/tM/sX">``, incl.
# the editorial ``note`` sidenote refs the OLRC stamps), and ONLY when those refs
# pin the SAME section number the head names to exactly ONE title. This is the
# OLRC's authoritative classification of the very section being amended — not a
# guess: if the head's section is unclassified, multi-classified, or the law spans
# several titles for that number, the unit stays unresolved (no silent hijack).
_USC_CLASSIFY_REF_RE = re.compile(r"^/us/usc/t(?P<title>\d+)/s(?P<section>\d+[A-Za-z]*)")
# The section a unit head names, with no "of title": "Section 24(d) is amended",
# "Paragraph (5) of section 48(a) is amended", "Subclause (II) of section
# 48(a)(2)(A)(i) of the Internal Revenue Code of 1986 is amended". The section
# token may be followed by its own "(...)" segments and then the amend verb
# (optionally via an intervening "...,..." clause that carries no period).
_RELATIVE_HEAD_SECTION_RE = re.compile(
    r"(?:^|\b)(?:in\s+)?[Ss]ection\s+(?P<section>\d+[A-Za-z]*)"
    r"(?:\s*\([0-9A-Za-z]+\))*"
    r"(?:\s+of\s+(?:such\s+(?:title|Code)|"
    r"the\s+(?:Code|Internal\s+Revenue\s+Code(?:\s+of\s+\d{4})?)))?"
    r"(?:,[^.]*?)?(?:\s+is\s+amended\b|\s*[—–-])",
)

# A source chapeau's Act-relative target witness. This is one fixed source
# construction, so a bounded classifier regex is the owning recognizer; the
# typed USC ``<ref>`` on the same chapeau remains the authority for the mapping.
_ACT_SECTION_REFERENCE_RE = compile_classifier_regex(
    r"\bsection\s{1,3}(?P<section>"
    r"(?:[0-9]{1,5}[A-Za-z]{0,4}|"
    r"[0-9]{1,5}[A-Za-z]{0,4}[-‐‑‒–][0-9]{1,5}[A-Za-z]{0,4})"
    r")"
    r"(?=\(|\s{1,3}of\s{1,3})",
    re.IGNORECASE,
    classifier_id="us.amendatory.act_section_reference_mapping",
)


def _act_section_reference_has_act_connector(text: str, end: int) -> bool:
    """Validate the bounded connector after an Act-relative section label.

    The classifier above deliberately stops at the base label (``103K``) so a
    typed source phrase with suffixes such as ``103K(c)(4)`` remains admissible
    without a nested-backtracking regex.  This small scanner owns the remainder
    of that one construction family: at most three alphanumeric parenthetical
    segments followed by ``of ... Act``.  It is a candidate recognizer only;
    the same unit's typed USC reference still authorizes the emitted mapping.
    """
    if end < 0 or end > len(text):
        return False
    cursor = end
    for _ in range(3):
        while cursor < len(text) and text[cursor] in " \t":
            cursor += 1
        if cursor >= len(text) or text[cursor] != "(":
            break
        close = text.find(")", cursor + 1, cursor + 11)
        if close < 0:
            return False
        segment = text[cursor + 1 : close]
        if not segment or len(segment) > 8 or not segment.isalnum():
            return False
        cursor = close + 1
    while cursor < len(text) and text[cursor] in " \t":
        cursor += 1
    if text[cursor : cursor + 2].casefold() != "of":
        return False
    if cursor + 2 < len(text) and text[cursor + 2].isalnum():
        return False
    cursor += 2
    while cursor < len(text) and text[cursor] in " \t":
        cursor += 1
    tail = text[cursor:]
    folded = tail.casefold()
    for lead in ("such", "the", "that", "this"):
        if not folded.startswith(lead):
            continue
        after_lead = len(lead)
        if after_lead >= len(tail) or not tail[after_lead].isspace():
            continue
        after_space = after_lead
        while after_space < len(tail) and tail[after_space].isspace():
            after_space += 1
        if folded[after_space : after_space + 3] != "act":
            continue
        if (
            after_space + 3 == len(tail)
            or not tail[after_space + 3].isalnum()
        ):
            return True
    if not folded.startswith("the "):
        return False
    act_start = folded.find(" act", 4, 92)
    if act_start < 0:
        return False
    name = tail[4:act_start]
    if not name or any(ch not in " -'" and not ch.isalnum() for ch in name):
        return False
    after_act = act_start + 4
    if after_act == len(tail) or tail[after_act].isspace() or tail[after_act] == "(":
        return True
    return False


def _section_classification_pairs(section: ET.Element) -> set[tuple[str, str]]:
    """All ``(title, section)`` USC pairs the section's own refs classify it under.

    Scans every ``<ref href="/us/usc/tM/sX...">`` in the section subtree (including
    the editorial ``note`` sidenote refs), keeping only the leading ``title/section``
    of each. This is the govinfo/OLRC structural classification of the provisions the
    section amends — the authoritative signal for the title a relative head omits.
    """
    pairs: set[tuple[str, str]] = set()
    for e in section.iter():
        if _localname(e.tag) != "ref":
            continue
        m = _USC_CLASSIFY_REF_RE.match((e.get("href") or "").strip())
        if m is not None:
            pairs.add((m.group("title"), m.group("section")))
    return pairs


def _inherited_title_from_section_classification(section: ET.Element, raw_text: str) -> str:
    """The title to thread onto a relative section head, or "".

    Matches both "Section X(...) is amended" and "(N) in section X(...)—" forms
    that omit the title. Returns a title ONLY when (1) the head names a bare
    ``section X`` (no "of title M"), and (2) the section's own classification
    refs pin THAT section number ``X`` to exactly one title. Otherwise "" (the
    head stays unresolved). This never invents a title: it threads the OLRC's
    own classification of the named section.
    """
    if "of title" in raw_text.lower():
        return ""
    head = _RELATIVE_HEAD_SECTION_RE.search(raw_text)
    if head is None:
        return ""
    named_section = head.group("section")
    titles = {title for (title, sec) in _section_classification_pairs(section) if sec == named_section}
    if len(titles) == 1:
        return next(iter(titles))
    return ""


def _iter_instruction_units(
    section: ET.Element,
) -> Iterable[tuple[str, ET.Element, LegalAddress | None, str, str, bool, bool, str]]:
    """Yield typed inherited scope and evidence for each amendatory unit.

    A unit is either the section's own direct ``<content>`` (flat instruction) or
    each nested ``<paragraph>/<subparagraph>`` that carries its own amendingAction
    ("(1) in subsection (b)— (A) by striking…"). ``inherited_address`` is the USC
    address resolved by the nearest ENCLOSING instruction, threaded down so a leaf
    that names no title of its own can be resolved.

    The two boolean carriers distinguish an address whose title came from the
    section classification from one recovered through a unique sibling's
    title-only scope. The latter can carry a relative section head on an ancestor
    down to nested leaves without turning sibling order into replay authority.

    ``effective_text`` is the nearest ancestor chapeau (including the section's own
    head) that carries an "Effective …" date phrase, or the leaf's own text if no
    ancestor carries one.

    ``expires_text`` is captured from a sibling "Effective Date; Sunset" paragraph
    whose named range covers the leaf's parent paragraph/subsection. This handles
    temporary amendments where one paragraph declares both the effective trigger and
    the sunset date for a group of sibling amendments.
    """
    unit_tags = ("subsection", "paragraph", "subparagraph", "clause", "subclause")
    subtrees_with_amending_action: set[ET.Element] = set()

    def _mark_amending_action_subtrees(node: ET.Element) -> bool:
        # One post-order pass replaces repeated elem.iter() descendant scans in
        # unit detection and leaf-unit selection.
        has_action = _localname(node.tag) == "amendingAction"
        for child in node:
            if _mark_amending_action_subtrees(child):
                has_action = True
        if has_action:
            subtrees_with_amending_action.add(node)
        return has_action

    _mark_amending_action_subtrees(section)

    def _is_unit(elem: ET.Element) -> bool:
        return _localname(elem.tag) in unit_tags and elem in subtrees_with_amending_action

    # Map each unit to its nearest amendatory-unit ancestor (within the section),
    # so we can thread the parent instruction's resolved target into leaf units.
    parent_of: dict[ET.Element, ET.Element | None] = {}
    # Full XML parent map, needed by sibling scope collectors to compare structural
    # position independently of amendatory-unit nesting.
    xml_parent_of: dict[ET.Element, ET.Element | None] = {section: None}
    stack: list[ET.Element] = []
    nested: list[ET.Element] = []

    def _descend(node: ET.Element) -> None:
        pushed = False
        if node is not section and _is_unit(node):
            parent_of[node] = stack[-1] if stack else None
            nested.append(node)
            stack.append(node)
            pushed = True
        for child in node:
            xml_parent_of[child] = node
            _descend(child)
        if pushed:
            stack.pop()

    _descend(section)

    parent_units = {parent for parent in parent_of.values() if parent is not None}
    leaf_units = [elem for elem in nested if elem not in parent_units]

    section_chapeau = _shallow_text(
        section, exclude=_amendatory_unit_children(section)
    )
    sibling_title_scopes = _sibling_title_scopes(section)

    if leaf_units:
        sibling_sunset_scopes = _collect_sibling_sunset_scopes(section, parent_of, xml_parent_of)
        sibling_effective_scopes = _collect_sibling_effective_scopes(section, parent_of, xml_parent_of)
        for elem in leaf_units:
            # Redesignation leaves have a separate typed parent-alignment parser
            # (pairwise/each-parent context).  Do not let a generic singular
            # chapeau scope add a ladder rung before that parser consumes the
            # operand parents; doing so changes the established source pairing.
            allow_inherited_explicit_scope = "redesignate" not in _amending_actions(elem)
            # Effective-date prefixes live on the enclosing section/subsection chapeau
            # far more often than on the leaf action text. Gather the ancestor chapeaux
            # from outermost to innermost; the first one containing a recognizable
            # "Effective …" phrase becomes the unit's effective text.
            ancestor_chain: list[ET.Element] = []
            ancestor = parent_of.get(elem)
            while ancestor is not None:
                ancestor_chain.append(ancestor)
                ancestor = parent_of.get(ancestor)
            effective_text = ""
            for ancestor in reversed(ancestor_chain):
                chapeau = _shallow_text(
                    ancestor, exclude=_amendatory_unit_children(ancestor)
                )
                if _has_effective_date_phrase(chapeau):
                    effective_text = chapeau
                    break
            if not effective_text and _has_effective_date_phrase(section_chapeau):
                effective_text = section_chapeau
            # Sibling effective-date scopes (e.g. "The amendments made by subsections
            # (a) through (e) shall take effect ...") apply when no ancestor carries a
            # concrete effective date phrase.
            if not effective_text:
                effective_text = sibling_effective_scopes.get(elem, "")

            # Sibling sunset scope: paragraphs like "(f) Effective Date; Sunset" that
            # name a range of subsections/paragraphs and an expiry date.
            expires_text = sibling_sunset_scopes.get(elem, "")

            uid = elem.get("identifier") or elem.get("id") or ""
            # Inherited target = the nearest ancestor instruction whose OWN prose/ref
            # resolves to a USC address. All direct amendatory-unit children of an
            # ancestor are excluded from that ancestor's scan so sibling anchors/refs
            # never leak into the parent's target resolution.
            inherited: LegalAddress | None = None
            ancestor = parent_of.get(elem)
            # The ancestors BETWEEN the leaf and the section-resolving ancestor each
            # carry a leading sub-unit anchor ("(A) in paragraph (1)(A)—") that scopes
            # the edit one ladder rung deeper. Collect them leaf→up; they are applied
            # top→down onto the inherited section so the leaf's own "(i) in clause
            # (ii)" lands on the FULL ladder, not a truncated section/clause path.
            intermediate_anchors: list[str] = []
            intermediate_scope_texts: list[str] = []
            inherited_via_sibling_title = False
            # Title-only chapeau ("(a) Title 11.—") gives the enacted title for any
            # nested relative "in section X" reference that appears on an ancestor.
            scope_title = _ancestor_title_only_scope(section, elem, parent_of)
            while ancestor is not None and inherited is None:
                exclusions = _amendatory_unit_children(ancestor)
                inherited = _unit_own_target(ancestor, exclude=exclusions)
                if inherited is None:
                    sibling_scope = sibling_title_scopes.get(ancestor)
                    sibling_title = _address_title(sibling_scope)
                    if sibling_title:
                        sibling_relative = parse_relative_usc_target(
                            _shallow_text(ancestor, exclude=exclusions),
                            inherited_title=sibling_title,
                        )
                        if sibling_relative is not None:
                            inherited = _refine_with_any_subunit_anchor(
                                sibling_relative,
                                _shallow_text(ancestor, exclude=exclusions),
                            )
                            inherited_via_sibling_title = True
                if inherited is None:
                    prior_title = _prior_sibling_title_resolution(section, elem)
                    if prior_title.title is not None:
                        # The title witness may be recovered while walking a
                        # nested leaf whose immediate parent is only a
                        # sub-unit anchor (``in subsection (b)—``).  Find the
                        # nearest enclosing ``such title`` chapeau and parse
                        # its relative section; otherwise the fallback bare
                        # title would lose that section identity.
                        relative_ancestor = ancestor
                        ancestor_text = ""
                        sibling_relative: LegalAddress | None = None
                        while relative_ancestor is not None:
                            relative_exclusions = _amendatory_unit_children(
                                relative_ancestor
                            )
                            candidate_text = _shallow_text(
                                relative_ancestor,
                                exclude=relative_exclusions,
                            )
                            if _has_relative_such_title_scope(candidate_text):
                                ancestor_text = candidate_text
                                sibling_relative = parse_relative_usc_target(
                                    candidate_text,
                                    inherited_title=prior_title.title,
                                )
                                break
                            relative_ancestor = parent_of.get(relative_ancestor)
                        if sibling_relative is not None:
                            # The ancestor chapeau owns the relative section
                            # (``Section 2414 of such title is amended``); carry
                            # that complete typed address into its child list.
                            # A bare title is only the fallback when the ancestor
                            # carries no relative section of its own.
                            inherited = _refine_with_any_subunit_anchor(
                                sibling_relative,
                                ancestor_text,
                            )
                        else:
                            inherited = LegalAddress(
                                path=(("title", prior_title.title),)
                            )
                        inherited_via_sibling_title = True
                if inherited is None and scope_title:
                    # Ancestor prose may itself name a target section without saying
                    # "is amended" ("(2) in section 1102(g), by redesignating ...").
                    # Thread that section down so the descendant leaf inherits it.
                    inherited = parse_relative_usc_target(
                        _shallow_text(ancestor, exclude=exclusions),
                        inherited_title=scope_title,
                    )
                if inherited is None:
                    intermediate_anchors.append(_text_of(ancestor))
                    intermediate_scope_texts.append(
                        _shallow_text(ancestor, exclude=exclusions)
                    )
                else:
                    # The ancestor that furnishes the inherited address may itself
                    # introduce a sub-unit anchor in its chapeau (e.g. "Section X ...
                    # is amended, in subsection (a)—"). Thread that anchor so the leaf
                    # lands inside the named sub-unit instead of on the inherited
                    # section.
                    ancestor_scope_text = _shallow_text(
                        ancestor, exclude=exclusions
                    )
                    refined, explicit_scope_applied = (
                        _refine_with_explicit_subunit_scope(
                            inherited, ancestor_scope_text
                        )
                    )
                    if explicit_scope_applied and allow_inherited_explicit_scope:
                        # Carry the parent chapeau as typed scope evidence into
                        # the leaf lowering seam.  Without this receipt the
                        # address is refined correctly but the emitted operation
                        # cannot prove which source scope authorized the descent.
                        inherited = refined
                        intermediate_scope_texts.append(ancestor_scope_text)
                    elif explicit_scope_applied:
                        # Redesignation parent context is consumed by the family
                        # handler below; preserve only its existing ``in X``
                        # anchor lane and do not thread the generic singular
                        # scope into the inherited address.
                        inherited = _refine_with_any_subunit_anchor(
                            inherited, ancestor_scope_text
                        )
                    else:
                        inherited = _refine_with_subunit_scope_anchor(
                            inherited, ancestor_scope_text
                        )
                    if _SUBUNIT_ORDINAL_SCOPE_RE.search(ancestor_scope_text) is not None:
                        # Carry the ordinal-bearing chapeau into the lowering waist
                        # even when the ancestor already supplied the target.  The
                        # address carries the typed label; the scope witness lets a
                        # redesignation emit the strict-rejectable ordinal-dropped
                        # finding instead of silently erasing the discriminator.
                        intermediate_scope_texts.append(ancestor_scope_text)
                ancestor = parent_of.get(ancestor)
            if inherited is None:
                # Top-level amendatory branches have no amendatory parent in the
                # nearest-ancestor map. They still may rely on a title established
                # by a nested target in an earlier sibling branch (for example,
                # §651(b)/(c) following §651(a)(1)); run the same exact-title,
                # ambiguity-safe carrier for this direct-unit lane.
                prior_title = _prior_sibling_title_resolution(section, elem)
                if prior_title.title is not None:
                    inherited = LegalAddress(path=(("title", prior_title.title),))
                    inherited_via_sibling_title = True
            if inherited is None:
                # Fall back to the section's own chapeau/content ref. Direct
                # child amendatory units are excluded so a descendant leaf cannot
                # hijack the section-level target.
                sp, sh = _first_usc_ref(
                    section,
                    exclude=_amendatory_unit_children(section),
                )
                inherited, _ = _resolve_target(sp, sh)
            if inherited is None:
                # Last resort: a parent "in section X(...)—" or "Section X(...) is
                # amended" head with no "of title" whose section the OLRC classifies
                # under exactly one title. Resolve the head FULLY here (title from
                # classification, section + segments from the head prose) so a complete
                # address is threaded — never a bare title that step-3 inheritance
                # could mis-apply.
                ancestor = parent_of.get(elem)
                while ancestor is not None and inherited is None:
                    exclusions = _amendatory_unit_children(ancestor)
                    head_text = _shallow_text(ancestor, exclude=exclusions)
                    title = _inherited_title_from_section_classification(section, head_text)
                    if title:
                        inherited = parse_relative_usc_target(head_text, inherited_title=title)
                    ancestor = parent_of.get(ancestor)
            title_only_scope = scope_title
            inherited_is_bare_title = False
            if inherited is None and scope_title:
                # Title-only enclosing scope: a parent chapeau amends a WHOLE title
                # ("(a) Title 11.—") with no section, so no inherited ADDRESS resolves.
                # Thread the bare TITLE so a leaf that names its own section in relative
                # prose ("(A) in section 1583(a), by striking …") resolves under it.
                title_only_scope = scope_title
                inherited = LegalAddress(path=(("title", title_only_scope),))
                inherited_is_bare_title = True
            inherited_via_classification = False
            if inherited is None:
                # Last resort: the leaf unit itself names the target section without a
                # title ("Section 117(c) is amended ..."), and the section's publisher
                # classification refs pin that section to exactly one title. Use the
                # leaf's own head as the relative head and the classified title as the
                # inherited title. This is recorded in operation provenance; it is not a
                # guess because the title comes from the same act's USC classification.
                leaf_head_text = _shallow_text(
                    elem, exclude=_amendatory_unit_children(elem)
                )
                title = _inherited_title_from_section_classification(
                    section, leaf_head_text
                )
                if title:
                    inherited = parse_relative_usc_target(
                        leaf_head_text, inherited_title=title
                    )
                    inherited_via_classification = True
            title_only_scope = scope_title
            inherited_is_bare_title = False
            if inherited is None and scope_title:
                # Title-only enclosing scope: a parent chapeau amends a WHOLE title
                # ("(a) Title 11.—") with no section, so no inherited ADDRESS resolves.
                # Thread the bare TITLE so a leaf that names its own section in relative
                # prose ("(A) in section 1583(a), by striking …") resolves under it.
                title_only_scope = scope_title
                inherited = LegalAddress(path=(("title", title_only_scope),))
                inherited_is_bare_title = True
            if inherited is not None and intermediate_anchors and not inherited_is_bare_title:
                # Apply outermost intermediate anchor first (it is the shallowest
                # scope); each refinement descends from the prior frontier.
                for anchor_text in reversed(intermediate_anchors):
                    inherited = _refine_with_subunit_scope_anchor(inherited, anchor_text)
            scope_text = " ".join(reversed([s for s in intermediate_scope_texts if s]))
            yield (
                uid,
                elem,
                inherited,
                effective_text,
                expires_text,
                inherited_via_classification,
                inherited_via_sibling_title,
                scope_text,
            )
        return
    # Flat instruction: the section's own content blocks. A flat head "Section X(...)
    # is amended" with no "of title" inherits the title from the section's own OLRC
    # classification of X (resolved fully here so a complete address is threaded; the
    # unit's own absolute prose/ref, when present, still takes precedence downstream).
    flat_inherited: LegalAddress | None = None
    flat_text = _shallow_text(section, exclude=None)
    flat_title = _inherited_title_from_section_classification(section, flat_text)
    if flat_title:
        flat_inherited = parse_relative_usc_target(flat_text, inherited_title=flat_title)
    flat_effective = (
        section_chapeau
        if _has_effective_date_phrase(section_chapeau)
        else ""
    )
    yield (
        section.get("identifier") or section.get("id") or "",
        section,
        flat_inherited,
        flat_effective,
        "",
        False,
        False,
        "",
    )


# ── Byte-span SourceAnchor program (task #92, US Federal arm) ───────────────
#
# Mirrors the Estonia pilot (estonia/peg.py), the Norway arm (norway/grafter.py),
# the Sweden arm (sweden/grafter.py), and the UK arm
# (uk_legislation/uk_amendment_replay.py). The shape is identical: publish the raw
# amendment artifact for the duration of one ``lower_plaw_amendatory`` compile,
# then run a uniform post-pass over the WHOLE assembled op stream that stamps a
# TRUE byte-span SourceAnchor on every op whose recorded clause text
# (``source.raw_text``) is a single verbatim, unique byte run of the raw artifact.
# When no unique byte-run body can be proven for the op, the anchor is honestly
# left absent — never fabricated.
#
# US FRONTEND: one ``lower_plaw_amendatory(data, statute_id=…)`` call has a SINGLE
# raw artifact (the Public Law's USLM ``data`` bytes), keyed by ``statute_id`` (==
# ``OperationSource.statute_id`` for every op this lowerer emits). So — unlike the
# UK arm's ``{affecting_act_id -> bytes}`` mapping — the published context is the
# EE/NO single-artifact pair ``(source_artifact_id, raw_bytes)``.
#
# FEASIBILITY VERDICT: REACHABLE (partial) via PER-ELEMENT anchoring (task #100;
# the same fix the UK arm used in 570b1089). The op's recorded clause text
# (``source.raw_text = _text_of(unit)`` — the amendatory unit's descendant text,
# itertext-collected across child nodes (sidenotes pruned) and whitespace-collapsed
# (``re.sub(r"\s+", " ", …).strip()``), exactly the EE/NO flattening shape) is
# reconstructed across the DENSELY structured govinfo PLAW USLM: a single amendatory
# clause's number lives in ``<num>``, its caption in ``<heading><inline>``, its
# lead-in prose in ``<chapeau>`` (with the USC target in a nested ``<ref>``), and its
# payload in ``<quotedText>``/``<quotedContent>``. So the FLATTENED WHOLE CLAUSE
# (e.g. ``"(b) Reserve.—Section 8908 of title 40 … the following:“(c) …”."``) is
# reconstructed ACROSS MANY element boundaries and is NEVER a contiguous verbatim
# byte run of the raw XML (anchoring it directly mints 0/43 — the prior BLOCKED arm,
# task #92). The fix (task #100) RE-SCOPES the anchored unit from the flattened whole
# clause to the operative BODY ELEMENT it came from: the post-pass re-parses the
# Public Law once, collects every descendant element whose ``_text_of`` IS a single
# verbatim, UNIQUE byte run of the raw bytes (:func:`_unique_byte_run_bodies` — the
# ``<quotedText>``/``<quotedContent>``/``<chapeau>``/``<ref>`` leaves with no
# interleaved inline markup), and anchors the op against the LONGEST such body that
# is a substring of the op's flattened clause (so the anchored span provably belongs
# to THIS op's clause). The byte-exact uniqueness proof is carried forward as a
# ``SourceAnchor`` record, so op stamping does not re-scan the raw artifact for the
# same proof. Measured on the canonical sample: a majority of ops anchor honestly.
# The remaining unanchored ops are honest
# ``None``: the operative text is reconstructed across INLINE ``<quotedText>`` markup
# (the strike-"X"-insert-"Y" forms whose two short operands plus connecting prose
# never coincide with one contiguous element body), so no descendant element's body
# is a contiguous byte run — fail-loud, never fabricated. This is the EE/NO
# "reconstructed across tag boundaries" minority case made UNIVERSAL by USLM's dense
# markup, then CRACKED per-element exactly as UK was — NOT the SE encoding-escaping
# cause. See tests/test_us_source_anchor.py.
_US_RAW_SOURCE_CTX: "contextvars.ContextVar[tuple[str, bytes] | None]" = (
    contextvars.ContextVar("us_raw_source_ctx", default=None)
)
_US_TEXT_OF_CACHE_CTX: "contextvars.ContextVar[dict[int, str] | None]" = (
    contextvars.ContextVar("lawvm_text_of_cache_ctx", default=None)
)
_US_ITER_TEXT_CACHE_CTX: "contextvars.ContextVar[dict[tuple[int, bool, bool], str] | None]" = (
    contextvars.ContextVar("lawvm_iter_text_cache_ctx", default=None)
)
_US_SHALLOW_TEXT_CACHE_CTX: "contextvars.ContextVar[dict[tuple[int, tuple[int, ...]], str] | None]" = (
    contextvars.ContextVar("lawvm_shallow_text_cache_ctx", default=None)
)
_US_FIRST_USC_REF_CACHE_CTX: "contextvars.ContextVar[dict[tuple[int, tuple[int, ...]], tuple[str, str]] | None]" = (
    contextvars.ContextVar("lawvm_first_usc_ref_cache_ctx", default=None)
)
_US_AMENDATORY_UNIT_CHILDREN_CACHE_CTX: "contextvars.ContextVar[dict[int, frozenset[ET.Element]] | None]" = (
    contextvars.ContextVar("lawvm_amendatory_unit_children_cache_ctx", default=None)
)
_US_SOURCE_ANCHOR_BODY_TAGS: frozenset[str] = frozenset(
    {
        "chapeau",
        "paragraph",
        "quotedContent",
        "quotedText",
        "ref",
        "subparagraph",
    }
)
_US_SOURCE_ANCHOR_CLAUSE_PREFIX_LEN = 24


@dataclass(frozen=True, slots=True)
class _UniqueByteRunBody:
    text: str
    source_anchor: SourceAnchor


def _candidate_clause_prefix_hits(
    clauses: Iterable[str],
    wanted_prefixes: set[str],
) -> set[str]:
    """Wanted body prefixes that occur inside at least one emitted op clause."""

    if not wanted_prefixes:
        return set()
    prefix_len = _US_SOURCE_ANCHOR_CLAUSE_PREFIX_LEN
    hits: set[str] = set()
    for clause in clauses:
        stop = len(clause) - prefix_len + 1
        if stop <= 0:
            continue
        for idx in range(stop):
            prefix = clause[idx : idx + prefix_len]
            if prefix in wanted_prefixes:
                hits.add(prefix)
                if len(hits) == len(wanted_prefixes):
                    return hits
    return hits


def set_us_raw_source_context(
    source_artifact_id: str, raw_bytes: bytes
) -> "contextvars.Token[tuple[str, bytes] | None]":
    """Publish the raw PL USLM artifact for SourceAnchor minting in this compile.

    Returns a token the caller MUST pass to :func:`reset_us_raw_source_context` in a
    ``finally`` so the context never leaks across Public Laws.
    """
    return _US_RAW_SOURCE_CTX.set((source_artifact_id, raw_bytes))


def reset_us_raw_source_context(
    token: "contextvars.Token[tuple[str, bytes] | None]",
) -> None:
    """Clear the raw-source context published by :func:`set_us_raw_source_context`."""
    _US_RAW_SOURCE_CTX.reset(token)


def _unique_byte_run_body_records(
    raw_bytes: bytes,
    *,
    source_artifact_id: str,
    candidate_clauses: Iterable[str] | None = None,
    root: ET.Element | None = None,
) -> list[_UniqueByteRunBody]:
    """Return every element body with its verified unique byte-span anchor.

    Parses the Public Law USLM once and walks every element, collecting the
    whitespace-collapsed descendant text (the EXACT :func:`_text_of` flattening the
    op's clause uses — :func:`_itertext_excluding_sidenotes` with editorial page /
    sidenote marginalia pruned, then ``re.sub(r"\\s+", " ", …).strip()``) of each
    element whose flattened text appears as a single, CONTIGUOUS, GLOBALLY UNIQUE
    verbatim byte substring of the raw artifact. These are the addressable operative
    bodies — the ``<quotedText>``/``<quotedContent>`` payloads and the ``<chapeau>``/
    ``<ref>`` leaves whose prose carries NO interleaved inline markup, so their
    flattened text is byte-identical to the raw bytes between their open/close tags.
    Returned LONGEST-first so the per-op selector prefers the most specific (largest)
    body of a clause.

    Pure read of the bytes; no fabrication — a body record is emitted only after
    the same byte-exact existence and uniqueness checks that
    :func:`compute_source_anchor` performs. The checked span is carried forward as a
    :class:`SourceAnchor`, so the later op-stamping pass does not re-scan the raw
    artifact for a fact already proven here.
    """
    bodies: list[_UniqueByteRunBody] = []
    seen: set[str] = set()
    candidate_blob = ""
    candidate_clause_tuple: tuple[str, ...] = ()
    if candidate_clauses is not None:
        # Negative prefilter only: _anchor_op can select a body only if it is a
        # substring of an emitted op clause. Separating clauses with NUL prevents
        # accidental cross-clause concatenation matches while keeping membership a
        # single C-level substring search before the expensive raw-bytes scan.
        unique_clauses = tuple({
            clause
            for clause in candidate_clauses
            if clause and "\x00" not in clause
        })
        candidate_blob = "\x00".join(unique_clauses)
        candidate_clause_tuple = unique_clauses
    if root is None:
        try:
            root = _parse_uslm_xml(raw_bytes)
        except ET.ParseError:
            return bodies
    # Collect the deduplicated, document-order flattened element bodies, then let
    # the shared indexed kernel decide global byte-run uniqueness (replaces the
    # per-candidate two-``find`` O(N^2) scan — AGENTS.md §2.7). Clause membership is
    # a negative prefilter only: _anchor_op can select a body only if it is a
    # substring of an emitted op clause. Global uniqueness is still proven against
    # the full raw bytes for every retained candidate.
    candidate_pool: list[str] = []
    for node in root.iter():
        if not isinstance(node.tag, str) or _localname(node.tag) not in _US_SOURCE_ANCHOR_BODY_TAGS:
            continue
        text = _text_of(node)
        if not text or text in seen:
            seen.add(text)
            continue
        seen.add(text)
        candidate_pool.append(text)
    candidates: list[str] = []
    if candidate_clauses is not None:
        prefix_len = _US_SOURCE_ANCHOR_CLAUSE_PREFIX_LEN
        wanted_prefixes = {
            text[:prefix_len] for text in candidate_pool if len(text) >= prefix_len
        }
        clause_prefix_hits = _candidate_clause_prefix_hits(
            candidate_clause_tuple,
            wanted_prefixes,
        )
        for text in candidate_pool:
            if (
                len(text) >= prefix_len
                and text[:prefix_len] not in clause_prefix_hits
            ):
                continue
            if text not in candidate_blob:
                continue
            candidates.append(text)
    else:
        candidates = candidate_pool
    for text, first in unique_byte_run_text_positions(raw_bytes, candidates):
        needle = text.encode("utf-8")
        bodies.append(
            _UniqueByteRunBody(
                text=text,
                source_anchor=SourceAnchor(
                    source_artifact_id=source_artifact_id,
                    byte_offset=first,
                    byte_len=len(needle),
                    quote_hash="sha256:" + hashlib.sha256(needle).hexdigest(),
                ),
            )
        )
    return bodies


def _unique_byte_run_bodies(
    raw_bytes: bytes,
    candidate_clauses: Iterable[str] | None = None,
) -> List[str]:
    """Return every element body that is a UNIQUE verbatim byte run of ``raw_bytes``."""

    return [
        record.text
        for record in _unique_byte_run_body_records(
            raw_bytes,
            source_artifact_id="lawvm.us_federal.unique_byte_run_probe",
            candidate_clauses=candidate_clauses,
        )
    ]


def _anchor_op(
    op: LegalOperation,
    bodies: list[_UniqueByteRunBody],
) -> LegalOperation:
    """Return ``op`` with a TRUE per-element byte-span anchor stamped, or unchanged.

    PER-ELEMENT ANCHORING (task #100). The op's recorded clause text
    (``source.raw_text`` — the flattened amendatory unit from :func:`_text_of`) is
    reconstructed across the Public Law's USLM ``<num>``/``<chapeau>``/``<ref>``/
    ``<quotedText>`` element boundaries, so it is almost NEVER a contiguous byte run
    of the raw XML — anchoring it directly mints 0/43 (the prior BLOCKED arm, task
    #92). Instead the anchored unit is RE-SCOPED to the operative BODY ELEMENT the
    clause came from: among the Public Law's descendant elements whose flattened text
    is a unique contiguous byte run (proved by
    :func:`_unique_byte_run_body_records`, passed in as ``bodies``), the LONGEST
    one that is a substring of THIS op's clause is selected (so the span provably
    belongs to this op). The anchored body is PROVENANCE metadata —
    ``source.raw_text`` and every apply-authoritative field are untouched. When no
    descendant body of the clause is a unique byte run (the
    operative text is reconstructed across INLINE ``<quotedText>`` markup — the
    strike-"X"-insert-"Y" forms whose two short operands and connecting prose never
    coincide with one contiguous element body), the anchor is honestly left absent
    (``None``) — never fabricated. Idempotent: an op that already carries an anchor
    is left untouched.
    """
    src = op.source
    if src is None or src.source_anchor is not None:
        return op
    clause = src.raw_text or op.raw_text or ""
    if not clause:
        return op
    # Re-scope to the operative body: the longest unique-byte-run element body of the
    # Public Law that is a substring of THIS op's clause.
    body = next((b for b in bodies if b.text and b.text in clause), None)
    if body is None:
        return op
    return _dc_replace(op, source=_dc_replace(src, source_anchor=body.source_anchor))


def _anchor_for_clause(
    clause: str,
    bodies: list[_UniqueByteRunBody],
) -> SourceAnchor | None:
    body = next((b for b in bodies if b.text and b.text in clause), None)
    return body.source_anchor if body is not None else None


def _anchor_op_with_clause_cache(
    op: LegalOperation,
    anchors_by_clause: dict[str, SourceAnchor | None],
) -> LegalOperation:
    src = op.source
    if src is None or src.source_anchor is not None:
        return op
    clause = src.raw_text or op.raw_text or ""
    if not clause:
        return op
    anchor = anchors_by_clause.get(clause)
    if anchor is None:
        return op
    return _dc_replace(op, source=_dc_replace(src, source_anchor=anchor))


def _anchor_clause_texts(ops: Iterable[LegalOperation]) -> tuple[str, ...]:
    clauses: list[str] = []
    for op in ops:
        src = op.source
        clause = (src.raw_text if src is not None else "") or op.raw_text or ""
        if clause:
            clauses.append(clause)
    return tuple(clauses)


def mint_us_source_anchors(ops: List[LegalOperation]) -> List[LegalOperation]:
    """Stamp a TRUE per-element byte-span :class:`SourceAnchor` on every anchorable op.

    Final, uniform post-pass over an emitted op stream, run by
    :func:`lower_plaw_amendatory` once the raw PL USLM artifact has been published
    in the parse context (see :func:`set_us_raw_source_context`). The unique
    byte-run body index (:func:`_unique_byte_run_bodies`) is parsed once per Public
    Law and shared across every op.

    Additive metadata only: it touches solely ``source.source_anchor`` and never an
    apply-authoritative field, so US dry-run/materialization output is byte-identical
    (AGENTS.md §0 grounding-neutral). A no-op when no raw artifact is in context.
    """
    raw_ctx = _US_RAW_SOURCE_CTX.get()
    if raw_ctx is None or not ops:
        return ops
    artifact_id, raw_bytes = raw_ctx
    bodies = _unique_byte_run_body_records(
        raw_bytes,
        source_artifact_id=artifact_id,
        candidate_clauses=_anchor_clause_texts(ops),
    )
    return [_anchor_op(op, bodies) for op in ops]


def _anchor_instructions(
    instructions: list[USAmendmentInstruction],
    *,
    root: ET.Element | None = None,
) -> list[USAmendmentInstruction]:
    """Rewrite each instruction's ops with per-element byte-span anchors (post-pass).

    Runs the per-element anchoring of :func:`mint_us_source_anchors` over the WHOLE
    assembled op stream of one Public Law (every instruction's primary ``operation``
    and its ``extra_operations``), so the anchored ops are exactly what
    :meth:`USAmendatoryReport.operations` returns. The unique byte-run body index is
    parsed once for the whole instruction stream. A no-op (returns the instructions
    unchanged) when no raw artifact is published in context.
    """
    raw_ctx = _US_RAW_SOURCE_CTX.get()
    if raw_ctx is None:
        return instructions
    artifact_id, raw_bytes = raw_ctx
    ops_for_prefilter = [
        op
        for instr in instructions
        for op in ((instr.operation,) + instr.extra_operations)
        if op is not None
    ]
    if not ops_for_prefilter:
        return instructions
    anchor_clauses = _anchor_clause_texts(ops_for_prefilter)
    bodies = _unique_byte_run_body_records(
        raw_bytes,
        source_artifact_id=artifact_id,
        candidate_clauses=anchor_clauses,
        root=root,
    )
    anchors_by_clause = {
        clause: _anchor_for_clause(clause, bodies)
        for clause in set(anchor_clauses)
    }
    rewritten: list[USAmendmentInstruction] = []
    for instr in instructions:
        primary = (
            _anchor_op_with_clause_cache(instr.operation, anchors_by_clause)
            if instr.operation is not None
            else None
        )
        extra = tuple(
            _anchor_op_with_clause_cache(op, anchors_by_clause)
            for op in instr.extra_operations
        )
        if primary is instr.operation and extra == instr.extra_operations:
            rewritten.append(instr)
            continue
        rewritten.append(_dc_replace(instr, operation=primary, extra_operations=extra))
    return rewritten


def _operation_identity_material(op: LegalOperation) -> tuple[object, ...]:
    """Return typed, source-owned fields that distinguish a reused operation id."""

    payload = op.payload
    payload_material: tuple[object, ...] | None = None
    if payload is not None:
        payload_material = (
            str(payload.kind),
            payload.label or "",
            payload.text,
            tuple(_operation_identity_material_from_node(child) for child in payload.children),
        )
    patch = op.text_patch
    patch_material: tuple[object, ...] | None = None
    if patch is not None:
        selector = patch.selector
        patch_material = (
            str(patch.kind),
            selector.match_text,
            selector.occurrence,
            selector.end_occurrence,
            selector.end_match_text or "",
            selector.occurrence_mode,
            patch.replacement or "",
        )
    source = op.source
    source_material: tuple[object, ...] | None = None
    if source is not None:
        anchor = source.source_anchor
        source_material = (
            source.statute_id,
            source.raw_text,
            (
                (anchor.source_artifact_id, anchor.byte_offset, anchor.byte_len, anchor.quote_hash)
                if anchor is not None
                else None
            ),
        )
    return (
        op.action.value,
        op.target.path,
        op.anchor.path if op.anchor is not None else None,
        op.destination.path if op.destination is not None else None,
        payload_material,
        patch_material,
        source_material,
        op.raw_text,
    )


def _operation_identity_material_from_node(node: IRNode) -> tuple[object, ...]:
    return (
        str(node.kind),
        node.label or "",
        node.text,
        tuple(_operation_identity_material_from_node(child) for child in node.children),
    )


def _operation_identity_digest(op: LegalOperation) -> str:
    material = repr(_operation_identity_material(op)).encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def _normalize_operation_id_collisions(
    instructions: list[USAmendmentInstruction],
    *,
    statute_id: str,
) -> tuple[list[USAmendmentInstruction], list[USAmendatoryFinding]]:
    """Give reused instruction paths typed content-addressed op identities.

    The operation path remains the primary identity.  When the source emits the
    same path for multiple *different* typed operations, a witness digest makes
    each operation addressable without using an ordinal or dropping a member.
    Exact duplicate typed operations remain visible under the shared path and
    receive a finding because no source discriminator proves they are distinct.
    """

    all_ops = [
        op
        for instruction in instructions
        for op in ((instruction.operation,) + instruction.extra_operations)
        if op is not None
    ]
    by_id: dict[str, list[LegalOperation]] = {}
    for op in all_ops:
        by_id.setdefault(op.op_id, []).append(op)
    collision_ids = {
        op_id
        for op_id, members in by_id.items()
        if len(members) > 1
        and len({_operation_identity_digest(member) for member in members}) > 1
    }
    if not collision_ids:
        return instructions, []

    findings = [
        USAmendatoryFinding(
            rule_id=OPERATION_ID_COLLISION_WITNESS_RULE_ID,
            message=(
                f"source operation path {op_id!r} is reused for distinct typed "
                "operations; content-addressed witness suffixes preserve each "
                "member without ordinal identity"
            ),
            statute_id=statute_id,
            instruction_id=op_id,
        )
        for op_id in sorted(collision_ids)
    ]

    def rewrite(op: LegalOperation | None) -> LegalOperation | None:
        if op is None or op.op_id not in collision_ids:
            return op
        digest = _operation_identity_digest(op)
        return _dc_replace(
            op,
            op_id=f"{op.op_id}:witness-{digest}",
            provenance_tags=(*op.provenance_tags, OPERATION_ID_COLLISION_WITNESS_RULE_ID),
        )

    return [
        _dc_replace(
            instruction,
            operation=rewrite(instruction.operation),
            extra_operations=tuple(rewrite(op) for op in instruction.extra_operations),
        )
        for instruction in instructions
    ], findings


def lower_plaw_amendatory(
    data: bytes, *, statute_id: str = "", enacted: str = "", proof_title: str = "11",
    classification_index: Any = None,
    cross_act_effective_dates: Mapping[tuple[str, str], str] | None = None,
    codification_body_payloads: Mapping[str, USCodificationBodyPayload] | None = None,
    _parsed_root: ET.Element | None = None,
) -> USAmendatoryReport:
    """Lower one Public Law's USLM amendatory text into candidate operations."""
    root = _parsed_root if _parsed_root is not None else _parse_uslm_xml(data)
    congress = (root.findtext(".//u:meta/u:congress", namespaces=_NS) or "").strip()
    docnum = (root.findtext(".//u:meta/u:docNumber", namespaces=_NS) or "").strip()
    approved = (root.findtext(".//u:meta/u:approvedDate", namespaces=_NS) or "").strip()
    if not statute_id:
        statute_id = f"PL {congress}-{docnum}" if congress and docnum else "PL ?-?"
    if not enacted:
        enacted = approved

    # §source_anchor (task #92): publish the raw PL USLM artifact so the final
    # byte-span anchor pass (:func:`_anchor_instructions`, applied to the assembled
    # instruction op stream below) can mint a TRUE SourceAnchor for every op whose
    # recorded clause text survives text-flattening as a verbatim, unique byte run
    # of these bytes. ``statute_id`` is the artifact id (== every emitted op's
    # ``OperationSource.statute_id``). The token is reset in the finally below so
    # the context never leaks across Public Laws or to other frontends. Additive
    # provenance metadata only — grounding-neutral (replay output byte-identical).
    _raw_source_token = set_us_raw_source_context(statute_id, data)
    _text_cache_token = _US_TEXT_OF_CACHE_CTX.set({})
    _iter_text_cache_token = _US_ITER_TEXT_CACHE_CTX.set({})
    _shallow_text_cache_token = _US_SHALLOW_TEXT_CACHE_CTX.set({})
    _first_usc_ref_cache_token = _US_FIRST_USC_REF_CACHE_CTX.set({})
    _unit_children_cache_token = _US_AMENDATORY_UNIT_CHILDREN_CACHE_CTX.set({})
    try:
        return _lower_plaw_amendatory_body(
            root,
            statute_id=statute_id,
            enacted=enacted,
            proof_title=proof_title,
            classification_index=classification_index,
            cross_act_effective_dates=cross_act_effective_dates,
            codification_body_payloads=codification_body_payloads,
        )
    finally:
        _US_AMENDATORY_UNIT_CHILDREN_CACHE_CTX.reset(_unit_children_cache_token)
        _US_FIRST_USC_REF_CACHE_CTX.reset(_first_usc_ref_cache_token)
        _US_SHALLOW_TEXT_CACHE_CTX.reset(_shallow_text_cache_token)
        _US_ITER_TEXT_CACHE_CTX.reset(_iter_text_cache_token)
        _US_TEXT_OF_CACHE_CTX.reset(_text_cache_token)
        reset_us_raw_source_context(_raw_source_token)


def _lower_plaw_amendatory_body(
    root: ET.Element,
    *,
    statute_id: str,
    enacted: str,
    proof_title: str,
    classification_index: Any,
    cross_act_effective_dates: Mapping[tuple[str, str], str] | None,
    codification_body_payloads: Mapping[str, USCodificationBodyPayload] | None,
) -> USAmendatoryReport:
    """Body of :func:`lower_plaw_amendatory`, run with the raw-source context set."""
    title_targets: set[str] = set()
    applicability_scopes: dict[ET.Element, _ApplicabilityAtEnactmentScope] = {}
    instructions: list[USAmendmentInstruction] = []
    findings: list[USAmendatoryFinding] = []
    reference_mappings: list[USActSectionReferenceMapping] = []
    technical_overrides: list[USAmendatoryTechnicalOverride] = []
    sequence = 0

    main = root.find(".//u:main", _NS)
    if main is None:
        return USAmendatoryReport(
            statute_id=statute_id,
            enacted=enacted,
            title_targets=(),
            instructions=(),
        )

    # Build the source-tree parent index once for this amendment body.  The
    # applicability and act-level effective-date passes both need it; rebuilding
    # the same index once per section was quadratic on large Title 42 windows.
    xml_parent_of: dict[ET.Element, ET.Element | None] = {main: None}
    for parent_elem in main.iter():
        for child_elem in parent_elem:
            xml_parent_of[child_elem] = parent_elem

    plaw_title_scope = _plaw_usc_title_scope(root)

    # First pass: collect all amendatory units and any explicit title references.
    # If the PLAW's preamble names one title but the body also contains explicit
    # references to a *different* title, the preamble is not a safe fallback for
    # bare "Section N(...)" targets — using it would silently hijack cross-title
    # instructions onto the preamble's title. In that case the metadata scope is
    # discarded for the whole PLAW and those bare targets remain unresolved
    # (typed residual) instead of guessed.
    explicit_titles: set[str] = set()
    unit_records: list[
        tuple[
            str,
            ET.Element,
            LegalAddress | None,
            str,
            str,
            bool,
            bool,
            str,
            str,
            str,
            ET.Element,
        ]
    ] = []
    sibling_title_scopes: dict[ET.Element, LegalAddress] = {}
    for section in main.iter():
        if _localname(section.tag) != "section":
            continue
        applicability_scope = _section_applicability_at_enactment_scope(
            section,
            xml_parent_of,
        )
        if applicability_scope is not None:
            applicability_scopes[section] = applicability_scope
        sibling_title_scopes.update(_sibling_title_scopes(section))
        sec_phrase, sec_href = _first_usc_ref(
            section,
            exclude=_amendatory_unit_children(section),
        )
        # Skip pure short-title / non-amendatory sections.  A flat plural
        # paragraph replacement is the one typed exception: its operative
        # chapeau and payload are owned by the section's direct content, so the
        # source has no ``amendingAction`` child to enumerate.
        has_amending_action = any(
            _localname(a.tag) == "amendingAction" for a in section.iter()
        )
        flat_section_scope = (
            _flat_section_paragraph_amend_to_read(section)
            if not has_amending_action
            else None
        )
        if not has_amending_action and flat_section_scope is None:
            continue

        reference_mappings.extend(
            _collect_act_section_reference_mappings(
                section,
                statute_id=statute_id,
            )
        )

        for (
            unit_id,
            unit,
            inherited_address,
            effective_text,
            expires_text,
            inherited_via_classification,
            inherited_via_sibling_title,
            scope_text,
        ) in _iter_instruction_units(section):
            actions = _amending_actions(unit)
            flat_unit_scope = (
                _flat_section_paragraph_amend_to_read(unit)
                if not actions and _localname(unit.tag) == "section"
                else None
            )
            if not actions and flat_unit_scope is None:
                continue
            unit_phrase, unit_href = _first_usc_ref(unit)
            # The leaf's OWN ref/prose is canonical; the section-level ref is only a
            # last resort (it would mis-target a leaf that amends a sibling section).
            # The inherited ancestor address threads the title for relative prose.
            fallback_sec_phrase = "" if inherited_address is not None else sec_phrase
            fallback_sec_href = "" if inherited_address is not None else sec_href
            target_phrase = unit_phrase or fallback_sec_phrase
            target_href = unit_href or fallback_sec_href
            explicit_title = _direct_target_title(target_phrase, target_href) or _address_title(
                inherited_address
            )
            # Plain-prose targets (converter-flattened refs) may not surface in
            # target_phrase; an explicit "Section X of title N" in the unquoted prose
            # is still an explicit title that prevents preamble fallback.
            if not explicit_title:
                raw_prefix = re.split(r'["“]', _text_of(unit), maxsplit=1)[0]
                if raw_prefix:
                    raw_addr = parse_usc_target_phrase(raw_prefix)
                    explicit_title = _address_title(raw_addr)
            if explicit_title:
                explicit_titles.add(explicit_title)
            unit_records.append(
                (
                    unit_id,
                    unit,
                    inherited_address,
                    effective_text,
                    expires_text,
                    inherited_via_classification,
                    inherited_via_sibling_title,
                    scope_text,
                    sec_phrase,
                    sec_href,
                    section,
                )
            )

    # Act-structural effective-date fallback (#220): a dedicated "EFFECTIVE DATE"
    # section scoping "the amendments made by this title/subtitle/division/Act"
    # covers every amendatory unit inside that container that carries no CLOSER
    # effective scope (ancestor chapeau / sibling / section-level all take
    # precedence — "except as otherwise provided" is honored structurally). The
    # nearest enclosing claimed container wins (subtitle over title over main).
    if any(not rec[3] for rec in unit_records):
        act_scopes = _collect_act_level_effective_scopes(main, xml_parent_of)
        if act_scopes:

            def _act_scope_for(section_elem: ET.Element) -> str:
                walk: ET.Element | None = section_elem
                while walk is not None:
                    scope = act_scopes.get(walk)
                    if scope is not None:
                        return scope
                    walk = xml_parent_of.get(walk)
                return ""

            unit_records = [
                (
                    rec
                    if rec[3]
                    else (rec[0], rec[1], rec[2], _act_scope_for(rec[10]), *rec[4:])
                )
                for rec in unit_records
            ]

    if plaw_title_scope and explicit_titles and any(
        t != plaw_title_scope for t in explicit_titles
    ):
        findings.append(
            USAmendatoryFinding(
                rule_id=PLAW_METADATA_SCOPE_CONFLICT_RULE_ID,
                message=(
                    f"PLAW preamble names title {plaw_title_scope} but explicit references "
                    f"name {sorted(explicit_titles)}; metadata title fallback withheld to avoid "
                    "cross-title target hijacking."
                ),
                statute_id=statute_id,
            )
        )
        plaw_title_scope = ""

    for (
        unit_id,
        unit,
        inherited_address,
        effective_text,
        expires_text,
        inherited_via_classification,
        inherited_via_sibling_title,
        scope_text,
        sec_phrase,
        sec_href,
        section,
    ) in unit_records:
        actions = _amending_actions(unit)
        unit_phrase, unit_href = _first_usc_ref(unit)
        # The leaf's OWN ref/prose is canonical; the section-level ref is only a
        # last resort (it would mis-target a leaf that amends a sibling section).
        # The inherited ancestor address threads the title for relative prose.
        fallback_sec_phrase = "" if inherited_address is not None else sec_phrase
        fallback_sec_href = "" if inherited_address is not None else sec_href
        target_phrase = unit_phrase or fallback_sec_phrase
        target_href = unit_href or fallback_sec_href
        sibling_title_scope = sibling_title_scopes.get(unit)
        raw_text = _text_of(unit)
        quoted = _quoted_texts(unit)
        payload_node = _quoted_content_node(unit)
        paragraph_heading_body_source_witness = (
            _has_paragraph_heading_body_source_witness(
                source_unit=unit,
                xml_parent_of=xml_parent_of,
            )
        )
        definition_body_source_target = _definition_body_anchor_source_target(
            source_unit=unit,
            xml_parent_of=xml_parent_of,
        )
        # Technical directory-language overrides are a distinct typed source
        # construction.  They replace an earlier Public Law's exact operation
        # pair "as if included"; treating the chapeau as an ordinary amendatory
        # unit would either lose the replacement or apply both waves.  Route the
        # family before generic action lowering.  The parser below owns the
        # structural proof; a classifier hit that fails it remains a conserved
        # source finding and never becomes a guessed target/op.
        technical_match = _TECHNICAL_AMENDMENT_OVERRIDE_RE.search(
            _unquoted_instruction_text(unit, raw_text)
        )
        if technical_match is not None:
            sequence += 1
            technical_instruction_id = unit_id or (
                statute_id + "#instr" + str(sequence)
            )
            technical = _technical_amendment_override(
                unit,
                source_statute_id=statute_id,
                source_instruction_id=technical_instruction_id,
                enacted=enacted,
                sequence=sequence,
                raw_text=raw_text,
            )
            if technical is None:
                finding = USAmendatoryFinding(
                    rule_id=TECHNICAL_AMENDMENT_UNRESOLVED_FINDING_RULE_ID,
                    message=(
                        "technical amendment override chapeau was recognized, "
                        "but its typed quotedContent target/action pair did not "
                        "prove the supported supersession shape; held out"
                    ),
                    statute_id=statute_id,
                    instruction_id=technical_instruction_id,
                    target_phrase=target_phrase,
                    target_href=target_href,
                    raw_text=raw_text,
                )
                instruction = USAmendmentInstruction(
                    instruction_id=technical_instruction_id,
                    instruction_status=USInstructionStatus.UNSUPPORTED,
                    witness_rule_id=TECHNICAL_AMENDMENT_UNRESOLVED_FINDING_RULE_ID,
                    action="technical_amendment_override",
                    target_phrase=target_phrase,
                    target_href=target_href,
                    finding=finding,
                    parse_witness=ParseWitness(
                        rule_id=TECHNICAL_AMENDMENT_UNRESOLVED_FINDING_RULE_ID
                    ),
                    raw_text=raw_text,
                )
                instructions.append(instruction)
                findings.append(finding)
            else:
                technical_overrides.append(technical)
                instructions.append(
                    USAmendmentInstruction(
                        instruction_id=technical_instruction_id,
                        instruction_status=USInstructionStatus.NEEDS_REVIEW,
                        witness_rule_id=RULE_TECHNICAL_AMENDMENT_OVERRIDE,
                        action="technical_amendment_override",
                        target_phrase=target_phrase,
                        target_href=target_href,
                        parse_witness=ParseWitness(
                            rule_id=RULE_TECHNICAL_AMENDMENT_OVERRIDE
                        ),
                        raw_text=raw_text,
                    )
                )
            continue
        # The 'redesignating the sections as described in the table' amendatory
        # form names no labels in its prose; the (before, after) section-number
        # pairs live in a sibling <xhtml:table> in the parent subsection. Only
        # compute when the raw_text matches the table-form shape — cheap prefilter
        # avoids walking siblings for the common redesignate instruction.
        table_redesignate_pairs: tuple[tuple[str, str], ...] = ()
        if (
            "redesignate" in actions
            and "described in the table" in raw_text.lower()
        ):
            extracted = _redesignate_table_pairs(unit, section)
            if extracted is not None:
                table_redesignate_pairs = extracted
        # Plural multi-section head ("Sections 134, 145, ... are each amended by
        # ...", #220): the enacted section LIST is the target set. Fan the ONE
        # instruction into one instruction per named section — each re-lowered
        # with an explicit single-section target phrase, so the patch/payload
        # parsing and temporal scope are identical across the set.
        multi = _multi_section_head_items(raw_text)
        fanout_rule = ""
        if multi is None:
            # Parse the enumerated target list on the surface with quoted operand
            # subtrees removed. A quoted payload can mention ``(1) Section ...``
            # as text being inserted; it is never authority for a target list.
            following = _following_section_list_items(_shallow_text(unit))
            if following is not None:
                multi = following
                fanout_rule = RULE_FOLLOWING_SECTION_LIST
        if multi is not None:
            multi_title, multi_items = multi
            for item in multi_items:
                sequence += 1
                base_id = unit_id or (statute_id + "#instr" + str(sequence))
                fanned = _lower_instruction(
                    statute_id=statute_id,
                    enacted=enacted,
                    instruction_id=f"{base_id}@{item}",
                    sequence=sequence,
                    target_phrase=f"Section {item} of title {multi_title}, United States Code",
                    target_href="",
                    raw_text=raw_text,
                    effective_text=effective_text,
                    applicability_scope=applicability_scopes.get(section),
                    expires_text=expires_text,
                    quoted=quoted,
                    actions=actions,
                    payload_node=payload_node,
                    source_unit=unit,
                    inherited_address=None,
                    sibling_title_scope=None,
                    inherited_via_classification=False,
                    paragraph_heading_body_source_witness=(
                        paragraph_heading_body_source_witness
                    ),
                    definition_body_source_target=(
                        definition_body_source_target
                    ),
                    scope_text=scope_text,
                    plaw_title_scope=plaw_title_scope,
                    proof_title=proof_title,
                    table_redesignate_pairs=table_redesignate_pairs,
                    classification_index=classification_index,
                    cross_act_effective_dates=cross_act_effective_dates,
                    codification_body_payloads=codification_body_payloads,
                )
                if fanout_rule:
                    fanned = _stamp_instruction_provenance(fanned, fanout_rule)
                instructions.append(fanned)
                if fanned.finding is not None:
                    findings.append(fanned.finding)
                if fanned.target_address is not None and fanned.target_address.path:
                    title_targets.add(f"title {fanned.target_address.path[0][1]}")
            continue
        sequence += 1
        effective_inherited_address = inherited_address
        prior_sibling_resolution = _prior_sibling_target_resolution(section, unit)
        inherited_via_prior_sibling = False
        prior_sibling_target_ambiguous = prior_sibling_resolution.ambiguous
        if effective_inherited_address is None and prior_sibling_resolution.target is not None:
            recovered_target = prior_sibling_resolution.target
            # The prior sibling supplies the section identity; a nested branch may
            # still carry its own typed ``in subsection (b)/(c)`` scope.  Apply the
            # same source-owned anchor refinement used for ordinary inherited
            # targets, never a live-tree search or raw payload scan.  Explicit
            # singular scopes are applied before the leaf's own ``in paragraph
            # (N)`` anchor: the parent scope is a shallower typed ladder level,
            # while the leaf anchor is a descendant.  Refining in the opposite
            # order would append ``subsection:b`` after ``paragraph:N`` and create
            # an impossible address (and leave the live node override under the
            # wrong path), even though both source witnesses were recognized.
            raw_scope_text = re.split(r'["“]', raw_text, maxsplit=1)[0] if raw_text else ""
            for anchor_text in (scope_text,):
                recovered_target = _refine_with_subunit_scope_anchor(
                    recovered_target,
                    anchor_text,
                )
            recovered_target = _refine_with_subunit_scope_anchor(
                recovered_target,
                raw_scope_text,
            )
            effective_inherited_address = recovered_target
            inherited_via_prior_sibling = True
        sibling_scope_for_instruction: LegalAddress | None = None
        if effective_inherited_address is None and sibling_title_scope is not None:
            sibling_scope_for_instruction = sibling_title_scope
        instr = _lower_instruction(
            statute_id=statute_id,
            enacted=enacted,
            instruction_id=unit_id or (statute_id + "#instr" + str(sequence)),
            sequence=sequence,
            target_phrase=target_phrase,
            target_href=target_href,
            raw_text=raw_text,
            effective_text=effective_text,
            applicability_scope=applicability_scopes.get(section),
            expires_text=expires_text,
            quoted=quoted,
            actions=actions,
            payload_node=payload_node,
            source_unit=unit,
            inherited_address=effective_inherited_address,
            sibling_title_scope=sibling_scope_for_instruction,
            inherited_via_classification=inherited_via_classification,
            inherited_via_sibling_title=inherited_via_sibling_title,
            inherited_via_prior_sibling=inherited_via_prior_sibling,
            prior_sibling_target_ambiguous=prior_sibling_target_ambiguous,
            paragraph_heading_body_source_witness=(
                paragraph_heading_body_source_witness
            ),
            definition_body_source_target=definition_body_source_target,
            scope_text=scope_text,
            plaw_title_scope=plaw_title_scope,
            proof_title=proof_title,
            table_redesignate_pairs=table_redesignate_pairs,
            classification_index=classification_index,
            cross_act_effective_dates=cross_act_effective_dates,
            codification_body_payloads=codification_body_payloads,
        )
        # Whole-title each-place strike re-scope (#220, AIA §20(j) family): the
        # generic resolution above may have latched onto an incidental section
        # ref; re-scope onto the enacted bare-title target + typed exceptions.
        instr = _maybe_retarget_title_scope_each_place(instr, section)
        instructions.append(instr)
        if instr.finding is not None:
            findings.append(instr.finding)
        if instr.target_address is not None and instr.target_address.path:
            title_targets.add(f"title {instr.target_address.path[0][1]}")

    # §source_anchor (task #92): final uniform byte-span anchor pass over the WHOLE
    # assembled op stream (every instruction's primary op + extra_operations), while
    # the raw artifact is still published in context. Additive provenance metadata
    # only (``source.source_anchor``); the materialized text and AGREE/RESIDUAL rows
    # the US dry-run produces are byte-identical.
    instructions = _anchor_instructions(instructions, root=root)
    instructions, operation_identity_findings = _normalize_operation_id_collisions(
        instructions,
        statute_id=statute_id,
    )
    findings.extend(operation_identity_findings)
    # Bind an Act-section mapping to the operations emitted from the exact
    # source unit when that identity is available.  This is deliberately a
    # source-tree join, not a target/title search: a mapping whose chapeau has
    # no matching instruction remains projection-only and must not smuggle its
    # Act coordinate onto a sibling operation.
    instruction_operations = {
        instruction.instruction_id: tuple(
            operation.op_id
            for operation in (
                instruction.operation,
                *instruction.extra_operations,
            )
            if operation is not None
        )
        for instruction in instructions
    }
    associated_mappings: list[USActSectionReferenceMapping] = []
    for mapping in reference_mappings:
        matching_ids: list[str] = []
        for instruction_id, operation_ids in instruction_operations.items():
            if instruction_id == mapping.source_instruction_id or instruction_id.startswith(
                mapping.source_instruction_id + "@"
            ):
                matching_ids.extend(operation_ids)
        associated_mappings.append(
            _dc_replace(
                mapping,
                operation_ids=tuple(dict.fromkeys(matching_ids)),
            )
        )
    reference_mappings = associated_mappings
    # A source instruction may already have a more specific primary finding
    # (for example the Statutes-at-Large catchline projection) while the same
    # typed payload also required structural-marker normalization.  Keep both
    # claims in the report-level evidence ledger; do not overwrite the primary
    # instruction finding or make the normalization invisible.
    existing_normalization_findings = {
        (finding.rule_id, finding.instruction_id) for finding in findings
    }
    for instruction in instructions:
        operations = (
            instruction.operation,
            *instruction.extra_operations,
        )
        if not any(
            operation is not None
            and RULE_NORMALIZE_STRUCTURAL_QUOTE_MARKERS in operation.provenance_tags
            for operation in operations
        ):
            continue
        finding_key = (
            STRUCTURAL_QUOTE_MARKER_NORMALIZATION_FINDING_RULE_ID,
            instruction.instruction_id,
        )
        if finding_key in existing_normalization_findings:
            continue
        findings.append(
            USAmendatoryFinding(
                rule_id=STRUCTURAL_QUOTE_MARKER_NORMALIZATION_FINDING_RULE_ID,
                message=(
                    "typed structural payload children prove repeated USLM "
                    "wrapper quotes immediately before unit markers; normalized "
                    "them before replay while preserving ordinary interior quotes"
                ),
                statute_id=statute_id,
                instruction_id=instruction.instruction_id,
                target_phrase=instruction.target_phrase,
                target_href=instruction.target_href,
                raw_text=instruction.raw_text,
            )
        )
        existing_normalization_findings.add(finding_key)
    return USAmendatoryReport(
        statute_id=statute_id,
        enacted=enacted,
        title_targets=tuple(sorted(title_targets)),
        instructions=tuple(instructions),
        findings=tuple(findings),
        reference_mappings=tuple(reference_mappings),
        technical_overrides=tuple(technical_overrides),
    )


# ---------------------------------------------------------------------------
# JSON projection helpers
# ---------------------------------------------------------------------------


def _operation_jsonable(op: LegalOperation | None) -> dict[str, Any] | None:
    if op is None:
        return None
    source = op.source
    patch: dict[str, Any] | None = None
    if op.text_patch is not None:
        patch = {
            "kind": op.text_patch.kind.value,
            "match_text": op.text_patch.selector.match_text,
            "occurrence": op.text_patch.selector.occurrence,
            "replacement": op.text_patch.replacement,
        }
    return {
        "op_id": op.op_id,
        "sequence": op.sequence,
        "action": str(op.action),
        "target": str(op.target),
        "destination": str(op.destination) if op.destination else "",
        "anchor": str(op.anchor) if op.anchor else "",
        # Compound US instructions are replay-atomic.  Preserve the typed
        # group carrier at the JSON waist so a projection cannot turn a
        # grouped candidate stream into apparently independent operations.
        "group_id": op.group_id or "",
        "witness_rule_id": op.witness_rule_id,
        "text_patch": patch,
        "payload_text": op.payload.text if op.payload is not None else "",
        "provenance_tags": list(op.provenance_tags),
        "statute_id": source.statute_id if source else "",
        "enacted": source.enacted if source else "",
        "effective": source.effective if source else "",
        # SourceAnchor is the byte-level proof that the candidate came from
        # this source artifact and span.  Keep it at the JSON waist instead of
        # reducing provenance to a statute/date label.
        "source_anchor": source.source_anchor.as_jsonable() if source and source.source_anchor else None,
    }
